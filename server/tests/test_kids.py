"""국립어린이청소년도서관 사서추천도서: 수집 파서 · 하이브리드 검색 · 관계 그래프 · Agent · API."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from server import kids_agent, kids_index as kx, kids_scraper as ks
from .test_librarian_agent import FakeClient, text, tool_use

HTML = (Path(__file__).parent / "fixtures" / "nlcy_list.html").read_text(encoding="utf-8")


def _book(i, title, subject="문학", ages=("유아",), author="작가", intro="", month="2026-10"):
    return {"id": str(i), "title": title, "subject": subject, "ages": list(ages), "author": author,
            "intro": intro, "rec_month": month, "cover_path": f"/afile/previewThumbnail/x{i}",
            "publisher": "p", "year": "2026", "isbn": "", "view_type": "AH1", "librarian": "사서"}


BOOKS = [
    _book(1, "숲속 식물 탐험", "자연과학", ("초등 저학년",), "박나무", "나무와 꽃을 관찰하며 식물이 자라는 원리를 배운다."),
    _book(2, "씨앗이 자라요", "자연과학", ("유아",), "박나무", "작은 씨앗이 싹을 틔워 꽃이 피기까지 식물의 한살이."),
    _book(3, "친구가 미울 때", "문학", ("초등 고학년",), "이우정", "친구와 다툰 아이가 화해하는 법을 배우는 동화."),
    _book(4, "우주로 간 고양이", "문학", ("유아",), "최별", "고양이가 로켓을 타고 별과 행성을 여행한다."),
    _book(5, "따돌림을 이겨낸 여름", "문학", ("청소년",), "이우정", "따돌림을 당한 친구를 돕는 용기에 관한 성장 소설."),
]


@pytest.fixture
def st():
    return kx.build([dict(b) for b in BOOKS], use_embeddings=False)


# ── 수집 ──
def test_parse_list_reads_all_fields():
    books = ks.parse_list(HTML)
    assert [b["title"] for b in books] == ["별의 아이", "숲속 식물 탐험"]
    b = books[0]
    assert (b["id"], b["isbn"], b["view_type"]) == ("1319911330", "9788939572591", "AH1")
    assert b["cover_path"] == "/afile/previewThumbnail/26112606803ryiG4"
    assert (b["subject"], b["librarian"], b["publisher"], b["year"]) == ("문학", "윤영아", "대교", "2026")
    assert b["rec_month"] == "2026-12"
    assert "천문학자" in b["intro"]


def test_parse_age_tabs():
    assert ks.parse_age_tabs(HTML) == {"_nlcy_normal0801": "유아", "_nlcy_normal0802": "초등 저학년"}
    squashed = HTML.replace("<span>초등 저학년</span>", "<span>초등저학년</span>")
    assert ks.parse_age_tabs(squashed)["_nlcy_normal0802"] == "초등 저학년"


YEARS_HTML = HTML.replace("</body>", '<select id="recYear"><option value="">전체</option>'
                          '<option value="2026">2026</option><option value="2025">2025</option></select></body>')


def test_parse_years():
    assert ks.parse_years(YEARS_HTML) == [2026, 2025]
    assert ks.parse_years(HTML) == []


def test_scrape_reads_each_age_tab_once_for_all_years():
    calls = []

    def get(params):
        calls.append(params)
        return YEARS_HTML

    out = ks.scrape(get=get, delay=0)
    assert len(calls) == 3                                       # 첫 화면 + 탭 2개 (쪽 나눔 없음)
    assert {c["schOpt2"] for c in calls[1:]} == {"-"}
    assert len(out["books"]) == 2
    assert out["books"][0]["ages"] == ["유아", "초등 저학년"]      # 두 탭에 나온 책은 하나로
    assert out["range"] == "2026-11~2026-12"


def test_scrape_falls_back_to_years_when_all_is_empty():
    def get(params):
        if not params:
            return YEARS_HTML
        if params["schOpt2"] == "-":
            return "" if params["schBdcode"].endswith("0802") else HTML
        return HTML if params["schOpt2"] == "2025-" else ""

    calls = []
    out = ks.scrape(get=lambda p: (calls.append(p), get(p))[1], delay=0)
    assert [c["schOpt2"] for c in calls[1:]] == ["-", "-", "2026-", "2025-"]
    assert out["books"][0]["ages"] == ["유아", "초등 저학년"]


def test_scrape_survives_failures():
    def get(params):
        if not params or params["schBdcode"].endswith("0802"):
            raise ConnectionError("끊김")
        return HTML

    out = ks.scrape(get=get, delay=0)
    assert len(out["books"]) == 2                       # 기본 연령 탭으로 계속 읽었다
    assert out["books"][0]["ages"] == ["유아", "초등 고학년", "청소년", "기타"]
    assert out["failures"] >= 2


def test_refresh_keeps_cache_when_site_returns_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(ks, "CACHE_PATH", tmp_path / "c.json")
    ks.save_cache({"books": [BOOKS[0]], "fetched_at": "2000-01-01T00:00:00"})
    monkeypatch.setattr(ks, "scrape", lambda: {"books": [], "requests": 3})
    assert ks.refresh_if_stale()["books"][0]["title"] == "숲속 식물 탐험"


# ── 검색 · 그래프 ──
def test_search_finds_by_meaning_words(st):
    top = kx.search("식물", st=st)
    assert {b["title"] for b in top[:2]} == {"숲속 식물 탐험", "씨앗이 자라요"}
    assert "낱말 일치" in top[0]["why"]


def test_search_tolerates_typos_and_spacing(st):
    assert kx.search("우주로간 고양이", st=st)[0]["title"] == "우주로 간 고양이"
    assert kx.search("숲속식물", st=st)[0]["title"] == "숲속 식물 탐험"


def test_search_age_filter(st):
    assert [b["title"] for b in kx.search("친구", age="청소년", st=st)] == ["따돌림을 이겨낸 여름"]


def test_related_links_same_author_with_reason(st):
    rel = kx.related("3", st=st)
    assert rel[0]["title"] == "따돌림을 이겨낸 여름"
    assert any("같은 작가" in r for r in rel[0]["reasons"])
    g = kx.graph("3", st=st)
    assert g["nodes"][0]["center"] and len(g["edges"]) == len(g["nodes"]) - 1


# ── Agent ──
def _answer(books):
    return NS(stop_reason="end_turn", content=[text(json.dumps({"summary": "요약", "books": books}, ensure_ascii=False))])


def test_agent_keeps_only_books_from_tool_results(st):
    client = FakeClient([
        NS(stop_reason="tool_use", content=[tool_use("t1", "search_kids_books", query="식물", age="", subject="")]),
        _answer([{"id": "1", "reason": "관찰", "tip": ""}, {"id": "4", "reason": "안 본 책", "tip": ""},
                 {"id": "999", "reason": "지어냄", "tip": ""}]),
    ])
    agent = kids_agent.KidsAgent(client, st=st, skill_text="규칙")
    out = asyncio.run(agent.run("식물 좋아하는 7살"))
    assert [b["title"] for b in out["books"]] == ["숲속 식물 탐험"]
    assert out["dropped"] == 2 and out["used_claude"]
    assert client.calls[0]["output_config"]["format"]["type"] == "json_schema"


def test_agent_related_tool(st):
    client = FakeClient([
        NS(stop_reason="tool_use", content=[tool_use("t1", "get_related_books", book_id="3")]),
        _answer([{"id": "5", "reason": "같은 작가", "tip": "함께 읽기"}]),
    ])
    out = asyncio.run(kids_agent.KidsAgent(client, st=st, skill_text="").run("친구 관계"))
    assert out["books"][0]["tip"] == "함께 읽기"
    assert "같은 작가" in client.calls[1]["messages"][-1]["content"][0]["content"]


# ── API ──
@pytest.fixture
def api(st, monkeypatch):
    import server.main as m
    monkeypatch.setattr(kids_agent, "is_enabled", lambda: False)
    return TestClient(m.app)


def test_api_books_and_book_detail(api):
    r = api.get("/api/kids/books", params={"q": "식물"}).json()
    assert r["books"][0]["cover"].startswith("/api/kids/cover/")
    assert "cover_path" not in r["books"][0] and "intro" not in r["books"][0]
    d = api.get("/api/kids/book/3").json()
    assert d["book"]["title"] == "친구가 미울 때" and d["related"][0]["reasons"]
    assert "nlcy.go.kr" in d["book"]["detail_url"]
    assert api.get("/api/kids/book/nope").status_code == 404


def test_api_ask_falls_back_to_search(api):
    r = api.post("/api/kids/ask", json={"question": "식물"}).json()
    assert r["used_claude"] is False and r["books"]


def test_api_cover_rejects_unknown_and_unsafe(api, st):
    assert api.get("/api/kids/cover/nope").status_code == 404
    st["by_id"]["4"]["cover_path"] = "https://evil.example/x.png"
    assert api.get("/api/kids/cover/4").status_code == 404


def test_api_not_ready_is_503(monkeypatch):
    import server.main as m
    kx.build([], use_embeddings=False)
    assert TestClient(m.app).get("/api/kids/books").status_code == 503


def test_month_filter_and_month_facets():
    books = [dict(b) for b in BOOKS]
    books[0]["rec_month"] = "2025-03"
    st = kx.build(books, use_embeddings=False)
    assert [b["title"] for b in kx.search("", month="2025-03", st=st)] == ["숲속 식물 탐험"]
    assert len(kx.search("", month="2026", st=st)) == 4          # 연도만 주면 그해 전체
    assert kx.facets(st)["months"] == [("2026-10", 4), ("2025-03", 1)]


def test_diagnose_logs_counts_without_book_text(capsys, monkeypatch):
    monkeypatch.setattr(ks.time, "sleep", lambda s: None)
    ks.diagnose(get=lambda p: HTML)
    out = capsys.readouterr().out
    assert "[kids-diag] 전체연월: 2권" in out
    assert "천문학자" not in out                                   # 소개글은 로그에 남기지 않는다


def test_empty_query_lists_newest_month_first():
    books = [dict(b) for b in BOOKS]
    books[2]["rec_month"] = "2026-12"
    st = kx.build(books, use_embeddings=False)
    assert kx.search("", st=st)[0]["title"] == "친구가 미울 때"

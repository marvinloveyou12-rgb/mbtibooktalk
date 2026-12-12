"""사서 답변 속 도서 그래프·퍼지 매칭·책 안내 Agent·학교 찾기 테스트 (네트워크·API 키 없이)."""

import asyncio
import json
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from server import database as db
from server import qa_books as qb
from server.book_guide_agent import BookGuideAgent, fallback

A1 = """요청하신 자료를 안내해 드립니다.
• 82년생 김지영 : 조남주 장편소설 / 조남주 지음, 민음사, 2016
• 페미니즘의 도전 / 정희진, 교양인, 2013
• 그녀 이름은 / 조남주, 다산책방, 2018
감사합니다."""
A2 = """1. 82년생 김지영 / 조남주, 민음사, 2016
2. 이갈리아의 딸들 / 게르드 브란튼베르그 지음, 황금가지, 1996"""
A3 = """• 줄무늬가 생겼어요 / 데이빗 섀논 글·그림, 비룡소, 2006
• 출처 / 국립중앙도서관, 2020"""


@pytest.fixture
def graph_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "qa.db")
    db.init_db()
    for i, (a, q, d) in enumerate([(A1, "페미니즘 소설 추천", "2024-03-01"),
                                   (A2, "여성 문학 읽을거리", "2025-05-01"),
                                   (A3, "그림책 추천", "2023-01-01")]):
        db.upsert_item(rec_key=f"R{i}", question=q, answer=a, subject="문학", answer_date=d)
    qb.invalidate()
    yield
    qb.invalidate()


def test_parse_books_cleans_title_author_and_skips_noise():
    books = qb.parse_books(A1 + "\n" + A3)
    titles = [b["title"] for b in books]
    assert titles == ["82년생 김지영", "페미니즘의 도전", "그녀 이름은", "줄무늬가 생겼어요"]
    assert books[0]["author"] == "조남주" and books[0]["publisher"] == "민음사" and books[0]["year"] == "2016"
    assert books[3]["author"] == "데이빗 섀논"
    # 띄어쓰기 없는 "제목/ 저자"와 짝 없는 괄호도 읽는다
    assert [b["title"] for b in qb.parse_books("2. 진짜야 내가 안그랬어/ 로렌 차일드 저, 국민서관, 2007\n"
                                               "• (철학대사전 / 한국철학사상연구회, 동녘, 2009")] == ["진짜야 내가 안그랬어", "철학대사전"]


def test_graph_related_mentions_and_fuzzy(graph_db):
    g = qb.graph()
    key = qb.norm("82년생 김지영")
    assert len(g["books"][key]["qa"]) == 2

    rel = qb.related(key)
    by_title = {r["title"]: r for r in rel}
    assert "같은 저자" in by_title["그녀 이름은"]["reasons"]
    assert "같은 사서 답변에 함께 추천" in by_title["그녀 이름은"]["reasons"]
    assert "이갈리아의 딸들" in by_title and "줄무늬가 생겼어요" not in by_title

    men = qb.mentions(key)
    assert [m["rec_key"] for m in men] == ["R1", "R0"]   # 최근 답변 먼저

    # 띄어쓰기·부제가 달라도 같은 책으로 맞춘다
    assert qb.match("82년생김지영 : 소설")["key"] == key
    assert qb.match("줄무니가 생겼어요")["title"] == "줄무늬가 생겼어요"   # 오타
    assert qb.match("전혀 상관없는 제목") is None


def test_rebuilt_after_invalidate(graph_db):
    assert qb.norm("새 책") not in qb.graph()["books"]
    db.upsert_item(rec_key="R9", question="새 질문", answer="• 새 책 / 홍길동, 출판사, 2026", subject="문학")
    qb.invalidate()
    assert qb.norm("새 책") in qb.graph()["books"]


# ── Agent ─────────────────────────────────────────────

def tool_use(id_, name, **inp):
    return NS(type="tool_use", id=id_, name=name, input=inp)


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.beta = NS(messages=NS(create=self._create))

    async def _create(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.responses.pop(0)


def test_guide_agent_uses_graph_and_keeps_only_seen_titles(graph_db):
    final = json.dumps({"summary": "여성의 삶을 다룬 소설이에요.", "for_question": "질문과 이어져요.",
                        "read_next": [{"title": "그녀 이름은", "reason": "같은 작가"},
                                      {"title": "지어낸 책", "reason": "x"},
                                      {"title": "82년생 김지영", "reason": "자기 자신"}]}, ensure_ascii=False)
    client = FakeClient([
        NS(stop_reason="tool_use", content=[tool_use("t1", "get_book_graph", title="82년생 김지영", author="조남주")]),
        NS(stop_reason="end_turn", content=[NS(type="text", text=final)]),
    ])
    agent = BookGuideAgent(qa_search=lambda q: [], client=client)
    out = asyncio.run(agent.run("82년생 김지영", "조남주", "페미니즘 소설", ""))
    assert out["used_claude"] is True
    assert [r["title"] for r in out["read_next"]] == ["그녀 이름은"]
    assert out["agent_steps"][0]["tool"] == "get_book_graph"
    tool_text = client.calls[1]["messages"][-1]["content"][0]["content"]
    assert "[이 책을 추천한 사서 질문]" in tool_text and "여성 문학 읽을거리" in tool_text


def test_fallback_without_claude(graph_db):
    out = fallback("82년생 김지영", "조남주", "")
    assert out["used_claude"] is False
    assert "사서 답변 2건" in out["summary"]
    assert out["read_next"] and out["read_next"][0]["reason"]


# ── API ─────────────────────────────────────────────

@pytest.fixture
def client(graph_db, monkeypatch):
    from server import main
    from server import search_stats as st
    monkeypatch.setattr(main, "hybrid_search", lambda q, k: [
        {"rec_key": "R0", "question": "페미니즘 소설 추천", "answer": A1, "subject": "문학"},
        {"rec_key": "X9", "question": "비슷한 질문", "answer": "답", "subject": "문학", "vector_engine": "tfidf"},
    ])
    recorded = []
    monkeypatch.setattr(st, "record", lambda *a, **k: recorded.append((a, k)) or True)

    async def no_yes24(q, isbn):
        return {"cover": "", "desc": "", "link": ""}
    monkeypatch.setattr(main, "_yes24_info", no_yes24)
    monkeypatch.setattr(main._guide, "is_enabled", lambda: False)
    c = TestClient(main.app)
    c.recorded = recorded
    return c


def test_book_endpoint_returns_graph_semantic_and_fuzzy(client):
    r = client.get("/api/librarian/book", params={"title": "82년생 김지영", "author": "조남주"})
    assert r.status_code == 200
    d = r.json()
    assert d["book"]["title"] == "82년생 김지영"
    assert {x["title"] for x in d["related"]} >= {"그녀 이름은", "이갈리아의 딸들"}
    assert d["mentions"][0]["source_url"].endswith("R1")
    # 이 책을 추천한 답변(R0)은 '의미가 비슷한 Q&A'에서 뺀다
    assert [s["rec_key"] for s in d["similar_qa"]] == ["X9"]
    assert client.recorded[-1][0][0] == "view_lib"

    assert client.get("/api/librarian/book", params={"title": "  "}).status_code == 400


def test_guide_endpoint_falls_back(client):
    r = client.post("/api/librarian/book/guide", json={"title": "82년생 김지영", "author": "조남주", "question": "q"})
    assert r.status_code == 200
    assert r.json()["used_claude"] is False


def test_school_search_validates_and_trims(client, monkeypatch):
    from server import main
    assert client.get("/api/school/search", params={"prov": "Z99", "q": "경복"}).status_code == 400
    assert client.get("/api/school/search", params={"prov": "B10", "q": " "}).status_code == 400

    class FakeResp:
        def json(self):
            return {"status": "OK", "data": [
                {"neisCode": "B100000379", "schoolName": "경복고등학교", "schoolLevel": "고등학교",
                 "addr": "서울특별시 종로구", "tel": "02-000", "masterName": "누구"},
                {"neisCode": "", "schoolName": "코드 없음"}]}

    class FakeHttp:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None):
            assert params["provCode"] == "B10" and params["searchKeyword"] == "경복"
            return FakeResp()

    main._school_cache.clear()
    monkeypatch.setattr(main.httpx, "AsyncClient", FakeHttp)
    r = client.get("/api/school/search", params={"prov": "B10", "q": "경복"})
    assert r.status_code == 200
    assert r.json() == {"schools": [{"neisCode": "B100000379", "schoolName": "경복고등학교",
                                     "schoolLevel": "고등학교", "addr": "서울특별시 종로구", "provCode": "B10"}]}


def test_answer_graph_links_books_and_suggests_shared_neighbours(graph_db):
    db.upsert_item(rec_key="R5", question="또 다른 질문", subject="문학", answer_date="2025-06-01",
                   answer="• 페미니즘의 도전 / 정희진, 교양인, 2013\n• 이갈리아의 딸들 / 게르드 브란튼베르그/ 황금가지, 1996")
    qb.invalidate()
    d = qb.answer_graph([{"title": "82년생 김지영"}, {"title": "그녀 이름은", "author": "조남주"},
                         {"title": "없는 책 제목입니다"}])
    assert [b["in_graph"] for b in d["books"]] == [True, True, False]
    assert d["books"][0]["author"] == "조남주"
    link = d["links"][0]
    assert (link["a"], link["b"]) == (0, 1) and "같은 저자" in link["reasons"]
    ext = {e["title"]: e for e in d["extra"]}
    assert ext["페미니즘의 도전"]["from"] == [0, 1]       # 두 권과 함께 추천된 책이 앞에
    assert d["extra"][0]["title"] == "페미니즘의 도전"
    assert qb.graph()["books"][qb.norm("이갈리아의 딸들")]["author"] in ("게르드 브란튼베르그", "게르드 브란튼베르그 지음")


def test_answer_graph_endpoint(client):
    r = client.post("/api/librarian/answer-graph", json={"books": [{"title": "82년생 김지영", "author": "조남주"},
                                                                   {"title": "이갈리아의 딸들"}]})
    assert r.status_code == 200
    assert len(r.json()["books"]) == 2
    assert client.post("/api/librarian/answer-graph", json={"books": [{"title": " "}]}).status_code == 400


def test_yes24_info_prefers_matching_isbn_and_single_volume(monkeypatch):
    from server import main
    found = [
        {"title": "책 세트 (전6권)", "isbn": "9780000000001", "cover": "set", "desc": "", "link": ""},
        {"title": "책", "isbn": "9780000000002", "cover": "single", "desc": "d", "link": ""},
        {"title": "책 (개정판)", "isbn": "9780000000003", "cover": "rev", "desc": "", "link": ""},
    ]

    async def search(q, page, size):
        return found

    async def detail(*a, **k):
        return [{"cover": "wrong-product", "desc": "", "link": ""}]
    monkeypatch.setattr(main, "_yes24_search", search)
    monkeypatch.setattr(main, "_yes24_get", detail)
    main._book_info_cache.clear()
    assert asyncio.run(main._yes24_info("책", "9780000000003"))["cover"] == "rev"   # 그 ISBN 판본
    assert asyncio.run(main._yes24_info("책", ""))["cover"] == "single"            # 세트보다 단권
    assert asyncio.run(main._yes24_info("", "9780000000009"))["cover"] == "wrong-product"  # 제목 없으면 ISBN 상세


def test_yes24_info_retries_title_only_when_author_query_finds_only_sets(monkeypatch):
    """'알사탕 백희나'처럼 저자를 붙이면 세트 상품만 나와 세트 표지가 걸리던 문제."""
    from server import main
    by_q = {
        "알사탕 백희나": [{"title": "백희나 그림책 4종 세트", "isbn": "", "cover": "set", "desc": "", "link": ""}],
        "알사탕": [
            {"title": "알사탕 + 강아지똥 세트", "isbn": "", "cover": "set2", "desc": "", "link": ""},
            {"title": "알사탕", "isbn": "9791198610614", "cover": "single", "desc": "d", "link": ""},
        ],
    }
    calls = []

    async def search(q, page, size):
        calls.append(q)
        return by_q.get(q, [])
    monkeypatch.setattr(main, "_yes24_search", search)
    main._book_info_cache.clear()
    assert asyncio.run(main._yes24_info("알사탕 백희나", "9791198610614"))["cover"] == "single"
    assert calls == ["알사탕 백희나", "알사탕"]
    main._book_info_cache.clear()
    assert asyncio.run(main._yes24_info("알사탕 백희나", ""))["cover"] == "single"   # ISBN 없어도 단권 우선

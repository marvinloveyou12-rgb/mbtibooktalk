"""검색·조회 통계 — 날짜별·주제별 집계, 인기 검색어·도서, 관리자 API."""

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from server import community_store as cs
from server import search_stats as st

KST = cs._KST
NOW = datetime(2026, 12, 11, 15, 0, tzinfo=KST)


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "LOCAL_DIR", str(tmp_path))
    monkeypatch.setattr(st, "DEDUP_SECONDS", 0)
    st._reset_for_tests()
    yield
    st._reset_for_tests()


@pytest.mark.parametrize("text,subject,topic", [
    ("요즘 우울할 때 읽을 책", "", "심리·마음"),
    ("인공지능 미래 관련 도서", "", "과학·기술"),
    ("한국 근현대사 도서", "", "역사·사회"),
    ("환경 문제 관련 책", "", "환경·자연"),
    ("경제 공부 입문서", "", "경제·경영"),
    ("청소년 진로 추천 도서", "", "진로·공부"),
    ("", "자연과학", "과학·기술"),
    ("아무거나", "", "기타"),
])
def test_classify(text, subject, topic):
    assert st.classify(text, subject) == topic


def test_summary_groups_by_day_topic_and_query():
    st.record("librarian", "우울할 때 읽을 책", results=3, now=NOW - timedelta(days=1))
    st.record("librarian", "우울할  때 읽을 책", results=0, now=NOW)
    st.record("recommend", "경제 공부 입문서", mbti="enfp", results=4, now=NOW)
    st.record("view_book", title="여행의 이유", author="김영하", mbti="ENFP", now=NOW)
    st.record("view_book", title="여행의 이유", author="김영하", mbti="INFP", now=NOW)
    st.record("view_kids", title="공룡 친구", age="유아", subject="자연과학", now=NOW)

    s = st.summary(days=7, now=NOW)
    assert s["range"] == {"from": "2026-12-05", "to": "2026-12-11", "days": 7}
    assert s["totals"]["search"] == 3 and s["totals"]["view"] == 3
    assert s["totals"]["zero_result"] == 1
    assert s["daily"][-1] == {"date": "2026-12-11", "search": 2, "view": 3}
    assert s["daily"][-2]["search"] == 1 and s["daily"][0]["search"] == 0
    top = s["top_queries"][0]
    assert top["count"] == 2 and top["topic"] == "심리·마음" and top["zero"] == 1
    assert s["top_books"][0]["title"] == "여행의 이유" and s["top_books"][0]["count"] == 2
    assert set(s["top_books"][0]["mbti"]) == {"ENFP", "INFP"}
    topics = dict(s["by_topic"])
    assert topics["심리·마음"] == 2 and topics["경제·경영"] == 1 and topics["과학·기술"] == 1
    assert dict(s["by_mbti"])["ENFP"] == 2

    only_views = st.summary(days=7, src="view", now=NOW)
    assert only_views["totals"]["search"] == 0 and only_views["totals"]["view"] == 3

    today = st.summary(days=1, now=NOW)
    assert today["totals"]["search"] == 2


def test_record_skips_empty_and_clips():
    assert st.record("librarian", "   ", now=NOW) is False
    assert st.record("nope", "x", now=NOW) is False
    st.record("librarian", "가" * 500, now=NOW)
    assert len(st._state["events"][-1]["q"]) == 100


def test_dedup_within_window(monkeypatch):
    monkeypatch.setattr(st, "DEDUP_SECONDS", 60)
    assert st.record("kids_search", "공룡", now=NOW) is True
    assert st.record("kids_search", "공룡", now=NOW) is False
    assert st.record("kids_search", "공룡", age="유아", now=NOW) is True


def test_events_are_capped_but_daily_counts_stay(monkeypatch):
    monkeypatch.setattr(st, "MAX_EVENTS", 3)
    for i in range(5):
        st.record("librarian", f"질문 {i}", now=NOW)
    assert len(st._state["events"]) == 3
    assert st.summary(days=1, now=NOW)["totals"]["search"] == 5


def test_csv_export():
    st.record("recommend", "경제 공부", mbti="ENFP", results=2, now=NOW)
    text = st.export_csv(now=NOW)
    assert text.startswith("﻿일시,")
    assert "AI 맞춤 추천" in text and "경제 공부" in text and "ENFP" in text


def test_merge_keeps_events_recorded_before_restore():
    st.record("librarian", "새 질문", now=NOW)
    st._merge({"events": [{"at": "2026-12-01T10:00:00+09:00", "src": "librarian", "topic": "기타", "q": "옛 질문"}],
               "daily": {"2026-12-01": {"src": {"librarian": 1}, "topic": {"기타": 1}}}})
    assert [e["q"] for e in st._state["events"]] == ["옛 질문", "새 질문"]
    assert st.summary(days=30, now=NOW)["totals"]["search"] == 2


def test_admin_stats_api(monkeypatch):
    from server import main as m
    monkeypatch.setattr(m, "_ADMIN_PASSWORD", "pw1234")
    monkeypatch.setattr(cs, "_admin", {})
    m._admin_fails.clear()
    c = TestClient(m.app)
    assert c.get("/api/admin/stats").status_code == 401
    assert c.post("/api/stats/view", json={"title": "여행의 이유", "author": "김영하", "mbti": "enfp"}).json()["ok"]
    r = c.get("/api/admin/stats?days=7", headers={"X-Admin-Key": "pw1234"})
    assert r.status_code == 200 and r.json()["top_books"][0]["title"] == "여행의 이유"
    assert c.get("/api/admin/stats?src=bad", headers={"X-Admin-Key": "pw1234"}).status_code == 400
    r = c.get("/api/admin/stats.csv", headers={"X-Admin-Key": "pw1234"})
    assert r.status_code == 200 and "여행의 이유" in r.text

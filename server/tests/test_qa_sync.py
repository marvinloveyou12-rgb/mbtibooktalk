"""사서 Q&A 동기화 — 새 Q&A 저장·백업·복원, 관리자만 수집 시작, 상태 표시."""

import json

import pytest
from fastapi.testclient import TestClient

from server import community_store as cs
from server import crawler
from server import database as db
from server import qa_sync as qs


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "LOCAL_DIR", str(tmp_path))
    monkeypatch.setattr(cs, "HF_TOKEN", "")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "qa.db")
    db.init_db()
    qs._reset_for_tests()
    yield tmp_path
    qs._reset_for_tests()


def _fake_crawl(items, listed=None):
    async def run(rebuild_index_fn=None, force=False, max_pages=200):
        for it in items:
            db.upsert_item(**it)
        crawler.crawl_state.update({"running": False, "listed": len(items) if listed is None else listed,
                                    "errors": 0, "message": "완료"})
        if rebuild_index_fn and items:
            rebuild_index_fn()
        return list(items)
    return run


ITEM = {"rec_key": "K1", "question": "행복해지는 책?", "answer": "『행복의 기원』을 권합니다.", "subject": "문학",
        "reg_date": "2026-12-10", "answer_date": "2026-12-11", "answer_lib": "국립중앙도서관"}


def test_sync_saves_backup_and_restores(env, monkeypatch):
    rebuilt = []
    monkeypatch.setattr(crawler, "run_crawl", _fake_crawl([ITEM]))
    qs._rebuild_fn = lambda: rebuilt.append(1)
    rec = qs.run_sync("manual")
    assert rec["ok"] and rec["saved"] == 1 and rec["after"] == rec["before"] + 1
    assert rebuilt == [1]
    saved = json.loads((env / qs.FILE).read_text(encoding="utf-8"))
    assert saved["items"]["K1"]["question"] == "행복해지는 책?"
    assert saved["history"][0]["trigger"] == "manual"

    # 서버 재시작: DB는 비고 백업만 남은 상태
    (env / "qa.db").unlink()
    db.init_db()
    qs._reset_for_tests()
    assert qs.restore() == 1
    assert db.count_items() == 1
    st = qs.status()
    assert st["count"] == 1 and st["last"]["saved"] == 1 and st["last_ok_at"]


def test_listing_failure_is_reported(env, monkeypatch):
    monkeypatch.setattr(crawler, "run_crawl", _fake_crawl([], listed=0))
    rec = qs.run_sync("auto")
    assert rec["ok"] is False and rec["saved"] == 0
    assert qs.public_info()["last_sync"] is None


def test_crawl_exception_resets_state(env, monkeypatch):
    async def boom(**kw):
        crawler.crawl_state["running"] = True
        raise RuntimeError("nl.go.kr down")
    monkeypatch.setattr(crawler, "run_crawl", boom)
    rec = qs.run_sync("auto")
    assert rec["ok"] is False and "nl.go.kr down" in rec["error"]
    assert crawler.crawl_state["running"] is False
    assert not qs.is_running()


def test_crawl_start_requires_admin(env, monkeypatch):
    from server import main as m
    monkeypatch.setattr(m, "_ADMIN_PASSWORD", "pw1234")
    monkeypatch.setattr(cs, "_admin", {})
    m._admin_fails.clear()
    started = []
    monkeypatch.setattr(qs, "run_in_background", lambda trigger="manual", force=False: started.append((trigger, force)) or True)
    c = TestClient(m.app)
    assert c.post("/api/crawl/start").status_code == 401
    assert started == []
    r = c.post("/api/admin/qa-sync/run", json={"force": False}, headers={"X-Admin-Key": "pw1234"})
    assert r.status_code == 200 and r.json()["started"] is True and started == [("manual", False)]
    st = c.get("/api/admin/qa-sync", headers={"X-Admin-Key": "pw1234"}).json()
    assert set(st["keys"]) == {"data4lib", "nl"} and "hour" in st
    pub = c.get("/api/librarian/stats").json()
    assert "last_sync" in pub and "data4lib" in pub and "keys" not in pub

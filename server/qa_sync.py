"""국립중앙도서관 「사서에게 물어보세요」 Q&A 자동 동기화.

- 매일 QA_SYNC_HOUR시(한국 시간, 기본 4시)에 nl.go.kr 목록을 훑어 새 Q&A만 상세 수집한다.
  무료 Space가 잠들어 그 시각을 놓쳤으면, 깨어난 뒤 10분 안에 한 번 돌린다(마지막 동기화가 하루 넘게 지났을 때).
- 처음 이미지에 들어 있는 seed(nl_qa_seed_*.json) 밖에서 새로 모은 Q&A는 비공개 HF 데이터셋의
  nl_qa_sync.json에 백업하고, 서버가 다시 시작되면 DB에 되살린다.
- 관리자 페이지에서 '지금 동기화'로 바로 돌릴 수도 있다(/api/admin/qa-sync/run).

ENV
---
QA_SYNC_ENABLED : 0이면 자동 동기화를 끈다(관리자 수동 동기화는 가능). 기본 1
QA_SYNC_HOUR    : 자동 동기화 시각(0~23, 한국 시간). 기본 4
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from datetime import datetime, timedelta

from . import community_store as _cs
from . import crawler as _crawler
from . import database as _db

FILE = "nl_qa_sync.json"
ENABLED = os.getenv("QA_SYNC_ENABLED", "1") != "0"
HOUR = min(23, max(0, int(os.getenv("QA_SYNC_HOUR", "4"))))
CATCH_UP_DELAY = 600       # 잠에서 깬 뒤 밀린 동기화까지 기다리는 시간(초)
STALE_HOURS = 26           # 마지막 동기화가 이보다 오래되면 밀린 것으로 본다
_FIELDS = ("rec_key", "question", "answer", "subject", "reg_date", "answer_date", "answer_lib")

_lock = threading.Lock()          # 동기화는 한 번에 하나
_state_lock = threading.RLock()
_store: dict = {"items": {}, "history": []}
_status = {"remote_ready": False, "last_error": None, "last_backup": None, "next_run": None,
           "restored": 0}
_rebuild_fn = None


def _now() -> datetime:
    return datetime.now(_cs._KST)


# ── 백업·복원 ───────────────────────────────────────────────
def _path() -> str:
    return os.path.join(_cs.LOCAL_DIR, FILE)


def _write_local():
    try:
        os.makedirs(_cs.LOCAL_DIR, exist_ok=True)
        with _state_lock:
            payload = json.dumps(_store, ensure_ascii=False)
        tmp = _path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(payload)
        os.replace(tmp, _path())
    except OSError as e:
        print(f"[qa-sync] 로컬 저장 실패: {e}")


def _apply_to_db(items: list[dict]) -> int:
    n = 0
    for it in items:
        if it.get("rec_key") and (it.get("question") or it.get("answer")):
            _db.upsert_item(**{k: it.get(k, "") or "" for k in _FIELDS})
            n += 1
    return n


def _merge(loaded: dict):
    with _state_lock:
        for k, it in (loaded.get("items") or {}).items():
            _store["items"].setdefault(k, it)
        seen = {(h.get("at"), h.get("trigger")) for h in _store["history"]}
        hist = [h for h in loaded.get("history") or [] if (h.get("at"), h.get("trigger")) not in seen]
        _store["history"] = sorted(_store["history"] + hist, key=lambda h: h.get("at", ""), reverse=True)[:60]


def _download() -> dict | None:
    """원격 백업을 읽는다. 아직 없으면 빈 dict, 실패하면 예외."""
    from huggingface_hub import hf_hub_download
    from huggingface_hub import errors as hf_errors
    missing = tuple(c for c in (getattr(hf_errors, "EntryNotFoundError", None),
                                getattr(hf_errors, "RemoteEntryNotFoundError", None),
                                getattr(hf_errors, "RepositoryNotFoundError", None)) if c)
    try:
        p = hf_hub_download(_cs.DATA_REPO, FILE, repo_type="dataset", token=_cs.HF_TOKEN, force_download=True,
                            local_dir=os.path.join(_cs.LOCAL_DIR, ".remote"))
    except missing:
        return {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def restore() -> int:
    """서버 시작 때(인덱스 빌드 전에) 부른다. 백업해 둔 Q&A를 DB에 넣고 넣은 건수를 돌려준다."""
    loaded = None
    if _cs.HF_TOKEN:
        for attempt in range(3):
            try:
                loaded = _download()
                _status["remote_ready"] = True
                break
            except Exception as e:
                _status["last_error"] = f"{_cs._now()} 백업 복원 실패: {e}"
                print(f"[qa-sync] 원격 복원 실패({attempt + 1}/3): {e}")
                time.sleep(5)
    else:
        try:
            with open(_path(), encoding="utf-8") as f:
                loaded = json.load(f)
        except FileNotFoundError:
            loaded = {}
        except Exception as e:
            print(f"[qa-sync] 로컬 백업 읽기 실패: {e}")
    if not loaded:
        return 0
    _merge(loaded)
    with _state_lock:
        items = list(_store["items"].values())
    n = _apply_to_db(items)
    _status["restored"] = n
    print(f"[qa-sync] 백업에서 Q&A {n}건 복원")
    return n


def _upload() -> bool:
    if not _cs.HF_TOKEN:
        _write_local()
        return True
    if not _status["remote_ready"]:
        # 복원에 실패한 채로 올리면 원격 백업을 덮어쓰므로, 먼저 원격과 합친다
        try:
            loaded = _download()
            _merge(loaded or {})
            _status["remote_ready"] = True
        except Exception as e:
            _status["last_error"] = f"{_cs._now()} 백업 실패(원격 읽기): {e}"
            return False
    from huggingface_hub import HfApi, CommitOperationAdd
    with _state_lock:
        payload = json.dumps(_store, ensure_ascii=False).encode("utf-8")
    try:
        HfApi(token=_cs.HF_TOKEN).create_commit(
            _cs.DATA_REPO, repo_type="dataset", operations=[CommitOperationAdd(FILE, payload)],
            commit_message=f"nl qa sync {_cs._now()}")
        _status["last_backup"] = _cs._now()
        _write_local()
        return True
    except Exception as e:
        _status["last_error"] = f"{_cs._now()} 백업 실패: {e}"
        print(f"[qa-sync] 백업 실패: {e}")
        return False


# ── 동기화 ───────────────────────────────────────────────────
def is_running() -> bool:
    return _lock.locked()


def run_sync(trigger: str = "auto", force: bool = False) -> dict:
    """한 번 동기화한다(블로킹). 이미 돌고 있으면 {"skipped": True}."""
    if not _lock.acquire(blocking=False):
        return {"skipped": True}
    started = time.monotonic()
    before = _db.count_items()
    rec = {"at": _cs._now(), "trigger": trigger, "force": force, "before": before}
    try:
        saved = asyncio.run(_crawler.run_crawl(rebuild_index_fn=_rebuild_fn, force=force))
        with _state_lock:
            for it in saved:
                _store["items"][it["rec_key"]] = {k: it.get(k, "") or "" for k in _FIELDS}
        rec.update({"saved": len(saved), "listed": _crawler.crawl_state.get("listed", 0),
                    "errors": _crawler.crawl_state.get("errors", 0), "ok": True})
        if not rec["listed"]:
            rec.update({"ok": False, "error": _crawler.crawl_state.get("message") or "목록을 읽지 못했어요"})
    except Exception as e:
        rec.update({"ok": False, "saved": 0, "error": f"{type(e).__name__}: {e}"[:300]})
        _crawler.crawl_state.update({"running": False, "stage": "idle", "message": f"오류: {e}"[:200]})
    finally:
        rec["after"] = _db.count_items()
        rec["seconds"] = round(time.monotonic() - started)
        with _state_lock:
            _store["history"].insert(0, rec)
            del _store["history"][60:]
        rec["backup"] = _upload()
        _lock.release()
    print(f"[qa-sync] {trigger} 동기화: {rec}", flush=True)
    return rec


def run_in_background(trigger: str = "manual", force: bool = False) -> bool:
    if is_running():
        return False
    threading.Thread(target=run_sync, args=(trigger, force), daemon=True).start()
    return True


def _next_run(now: datetime) -> datetime:
    nxt = now.replace(hour=HOUR, minute=0, second=0, microsecond=0)
    return nxt if nxt > now else nxt + timedelta(days=1)


def _last_ok_at() -> datetime | None:
    with _state_lock:
        for h in _store["history"]:
            if h.get("ok"):
                try:
                    return datetime.fromisoformat(h["at"])
                except (KeyError, ValueError):
                    return None
    return None


def _loop():
    # 잠에서 깼는데 하루 넘게 동기화하지 못했으면 곧 한 번 돌린다
    last = _last_ok_at()
    if last is None or _now() - last > timedelta(hours=STALE_HOURS):
        _status["next_run"] = (_now() + timedelta(seconds=CATCH_UP_DELAY)).isoformat(timespec="seconds")
        time.sleep(CATCH_UP_DELAY)
        run_sync("auto")
    while True:
        nxt = _next_run(_now())
        _status["next_run"] = nxt.isoformat(timespec="seconds")
        while _now() < nxt:
            time.sleep(min(600, max(1, (nxt - _now()).total_seconds())))
        run_sync("auto")


def start(rebuild_fn):
    """restore() 뒤에 부른다."""
    global _rebuild_fn
    _rebuild_fn = rebuild_fn
    if ENABLED:
        threading.Thread(target=_loop, daemon=True).start()


def status() -> dict:
    with _state_lock:
        hist = list(_store["history"][:10])
        synced = len(_store["items"])
    return {
        "count": _db.count_items(),
        "synced_items": synced,
        "auto": ENABLED,
        "hour": HOUR,
        "running": is_running() or bool(_crawler.crawl_state.get("running")),
        "crawl": {k: _crawler.crawl_state.get(k) for k in ("stage", "message", "done", "total", "errors", "listed")},
        "last": hist[0] if hist else None,
        "last_ok_at": (_last_ok_at().isoformat(timespec="seconds") if _last_ok_at() else None),
        "history": hist,
        "keys": {"data4lib": bool(os.getenv("DATA4LIB_API_KEY")), "nl": bool(os.getenv("NL_API_KEY"))},
        **_status,
    }


def public_info() -> dict:
    last = _last_ok_at()
    return {"last_sync": last.isoformat(timespec="seconds") if last else None,
            "data4lib": bool(os.getenv("DATA4LIB_API_KEY"))}


def _reset_for_tests():
    with _state_lock:
        _store["items"], _store["history"] = {}, []
    _status.update({"remote_ready": False, "last_error": None, "last_backup": None, "next_run": None, "restored": 0})

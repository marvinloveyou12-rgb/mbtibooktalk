"""/api/kids/* — 국립어린이청소년도서관 사서추천도서 (수집·검색·관계 그래프·AI Agent·표지)."""

from __future__ import annotations

import os
import re
import threading
import time
from urllib.parse import quote
from collections import OrderedDict
from typing import Optional

import httpx
from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel

from . import agent_core as core
from . import kids_agent
from . import kids_index as kx
from . import kids_scraper as ks
from . import search_stats as stats

router = APIRouter(prefix="/api/kids")
_status = {"state": "starting", "fetched_at": "", "error": ""}

DETAIL_URL = ks.BASE + "/NLCY/contents/C61000000000.do"


def _public(b: dict, extra: Optional[dict] = None) -> dict:
    """화면에 보낼 필드만."""
    out = {k: b.get(k) for k in ("id", "title", "author", "publisher", "year", "subject", "librarian",
                                 "ages", "rec_month", "intro", "isbn", "keywords")}
    out["cover"] = f"/api/kids/cover/{b['id']}" if b.get("cover_path") else ""
    out["detail_url"] = f"{DETAIL_URL}?kwd={quote(b.get('title', ''))}" \
        f"#viewKey={b['id']}&viewType={b.get('view_type') or 'AH1'}&pageNum=1&pageSize=10"
    if extra:
        out.update(extra)
    return out


def _load(force: bool = False) -> None:
    data = ks.refresh_if_stale(force=force)
    if not data or not data.get("books"):
        _status.update(state="empty", error="수집된 책이 없습니다")
        return
    for b in data["books"]:         # 예전 저장본의 붙여 쓴 연령 이름도 맞춘다
        b["ages"] = [ks._age_label(a) for a in b.get("ages", [])]
    t0 = time.monotonic()
    kx.build(data["books"], use_embeddings=os.getenv("KIDS_EMBED", "1") != "0")
    _status.update(state="ready", fetched_at=data.get("fetched_at", ""), error="")
    print(f"[kids] 인덱스 준비: {len(data['books'])}권 의미벡터={'on' if kx.state().get('E') is not None else 'off'} "
          f"{time.monotonic() - t0:.1f}s", flush=True)


def _worker() -> None:
    if os.getenv("KIDS_DIAG", "0") == "1":
        try:
            ks.diagnose()
        except Exception as e:
            print(f"[kids-diag] 실패: {e!r}", flush=True)
    every = float(os.getenv("KIDS_REFRESH_HOURS", "24")) * 3600
    first = True
    while True:
        try:
            _load(force=not first)
        except Exception as e:
            _status.update(state="error", error=type(e).__name__)
            print(f"[kids] 준비 실패: {e!r}", flush=True)
        first = False
        # 아직 책이 없으면 하루를 기다리지 않고 30분 뒤 다시
        time.sleep(every if kx.state().get("ready") else float(os.getenv("KIDS_RETRY_MIN", "30")) * 60)


def start() -> None:
    if os.getenv("KIDS_ENABLED", "1") == "0":
        _status["state"] = "off"
        return
    threading.Thread(target=_worker, daemon=True, name="kids").start()


def _need_ready() -> dict:
    st = kx.state()
    if not st.get("ready"):
        raise HTTPException(status_code=503, detail="사서추천도서를 불러오는 중이에요. 잠시 후 다시 시도해 주세요.")
    return st


@router.get("/status")
async def status():
    return {**_status, "count": len(kx.state().get("books", []))}


@router.get("/facets")
async def facets():
    _need_ready()
    return kx.facets()


@router.get("/books")
async def books(q: str = "", age: str = "", subject: str = "", month: str = "",
                limit: int = Query(60, ge=1, le=3000)):
    _need_ready()
    rows = kx.search(q[:100], age=age[:20], subject=subject[:20], month=month[:7], limit=limit)
    stats.record("kids_search", q, age=age, subject=subject, results=len(rows))
    out = []
    for r in rows:                  # 목록에는 소개글을 빼서 가볍게 (상세에서 보여 준다)
        b = _public(r, {"score": r["score"], "why": r["why"]})
        b.pop("intro", None)
        out.append(b)
    return {"total": len(rows), "books": out}


@router.get("/book/{book_id}")
async def book(book_id: str):
    st = _need_ready()
    b = st["by_id"].get(book_id)
    if not b:
        raise HTTPException(status_code=404, detail="없는 책")
    rel = kx.related(book_id, limit=8)
    stats.record("view_kids", title=b.get("title", ""), author=b.get("author", ""),
                 age=(b.get("ages") or [""])[0], subject=b.get("subject", ""))
    return {"book": _public(b), "related": [_public(r, {"score": r["score"], "reasons": r["reasons"]}) for r in rel]}


class AskRequest(BaseModel):
    question: str


@router.post("/ask")
async def ask(req: AskRequest):
    _need_ready()
    q = req.question.strip()[:300]
    if not q:
        raise HTTPException(status_code=400, detail="질문을 입력해 주세요")
    out, err = None, ""
    if kids_agent.is_enabled():
        agent = kids_agent.KidsAgent()
        t0 = time.monotonic()
        try:
            out = await agent.run(q)
            core.log_run("kids", "ok", time.monotonic() - t0, model=agent.model, steps=agent.steps,
                         usage=agent.usage, extra=f"books={len(out['books'])} dropped={out['dropped']} q_len={len(q)}")
        except Exception as e:
            err = type(e).__name__
            core.log_run("kids", "FAIL→search", time.monotonic() - t0, model=agent.model, steps=agent.steps,
                         usage=agent.usage, error=repr(e)[:300])
    else:
        core.log_run("kids", "off→search", 0.0)
    if out is None:
        out = kids_agent.fallback(q)
    stats.record("kids_ask", q, results=len(out["books"]))
    return {
        "summary": out["summary"],
        "books": [_public(b, {"reason": b.get("reason", ""), "tip": b.get("tip", "")}) for b in out["books"]],
        "used_claude": out["used_claude"],
        "agent_steps": [{"tool": s["tool"], "input": core.summarize_input(s["input"]),
                         "result_count": s["result_count"], "error": s["error"]} for s in out.get("agent_steps", [])],
        "agent_fallback": err,
    }


# ── 표지: 국립어린이청소년도서관 썸네일을 받아 메모리에 잠깐 보관 ──
_covers: "OrderedDict[str, tuple[bytes, str]]" = OrderedDict()
_COVER_MAX = 400
_SAFE_PATH = re.compile(r"^/afile/previewThumbnail/[A-Za-z0-9_\-]+$")


@router.get("/cover/{book_id}")
async def cover(book_id: str):
    b = kx.state().get("by_id", {}).get(book_id)
    path = (b or {}).get("cover_path", "")
    if not b or not _SAFE_PATH.match(path or ""):
        raise HTTPException(status_code=404, detail="no cover")
    hit = _covers.get(book_id)
    if hit is None:
        try:
            async with httpx.AsyncClient(timeout=10, headers={"User-Agent": ks.UA, "Referer": ks.LIST_URL}) as c:
                r = await c.get(ks.BASE + path)
        except Exception:
            raise HTTPException(status_code=404, detail="no cover")
        ct = r.headers.get("content-type", "")
        if r.status_code != 200 or not ct.startswith("image/") or len(r.content) < 200:
            raise HTTPException(status_code=404, detail="no cover")
        hit = (r.content, ct)
        _covers[book_id] = hit
        while len(_covers) > _COVER_MAX:
            _covers.popitem(last=False)
    return Response(content=hit[0], media_type=hit[1], headers={"Cache-Control": "public, max-age=86400"})

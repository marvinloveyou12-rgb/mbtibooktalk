from fastapi import FastAPI, HTTPException, Query, Response, Header, Request
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import httpx
import xml.etree.ElementTree as ET
import asyncio
import json
import os
import re
import time as _time
import threading as _threading
from typing import Optional, Tuple
from dotenv import load_dotenv

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), '.env'))

from .database import init_db, count_items, seed_from_json as _seed, get_conn as _get_conn
from .database import count_items as _count_items
from .crawler import crawl_state, run_crawl
from .search_engine import hybrid_search, build_index, invalidate_cache
from .search_engine import build_index as _build_index
from .claude_chat import get_librarian_response
from . import librarian_agent as _agent
from . import recommend_agent as _rec
from . import agent_core as _core
from . import community_store as _cs
from . import search_stats as _stats
from . import qa_sync as _qa_sync

app = FastAPI(title="도서 큐레이션 API")

# ── 실시간 접속자 추적 ────────────────────────────────────────
_presence: dict[str, float] = {}
_PRESENCE_TTL = 90  # 90초 이상 ping 없으면 오프라인 처리

# ── CORS 화이트리스트 ────────────────────────────────────────
_cors_default = (
    "http://localhost:8000,http://127.0.0.1:8000,"
    "https://dongle0516-mbtibooktalk.hf.space,"
    "https://marvinloveyou12-rgb.github.io"
)
_cors_env = os.getenv("CORS_ALLOW_ORIGINS", _cors_default).strip()
_cors_origins = ["*"] if _cors_env == "*" else [
    o.strip() for o in _cors_env.split(",") if o.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# ── 앱 시작 시 DB 초기화 + 인덱스 복구 ──────────────────────
init_db()

def _rebuild_indexes():
    """Q&A가 늘었을 때 검색 인덱스(TF-IDF, 가능하면 시맨틱)를 다시 만든다."""
    invalidate_cache()
    _build_index()
    from . import qa_books as _qb_mod
    _qb_mod.invalidate()
    _qb_mod.warm()
    try:
        from .semantic_engine import build_index as _sem_build, invalidate_cache as _sem_inv, is_available
        if is_available():
            _sem_inv()
            _sem_build()
    except Exception as e:
        print(f"[qa-sync] semantic index 재빌드 스킵: {e}")


def _startup():
    _seed()
    # 지난번까지 새로 모아 둔 Q&A를 되살린 뒤 인덱스를 만든다
    try:
        _qa_sync.restore()
    except Exception as e:
        print(f"[qa-sync] 복원 실패(seed만 사용): {e}")
    if _count_items() > 0:
        # word-level TF-IDF로 교체 후 첫 기동 시 기존 char_wb 캐시 자동 무효화
        from pathlib import Path as _P
        import pickle as _pk
        cache = _P(__file__).parent / "tfidf_cache.pkl"
        if cache.exists():
            try:
                with open(cache, "rb") as _f:
                    _meta = _pk.load(_f)
                # vectorizer analyzer가 char_wb이면 낡은 캐시 → 삭제 후 재빌드
                _old_vec = _meta.get("vectorizer")
                if _old_vec and getattr(_old_vec, "analyzer", None) == "char_wb":
                    cache.unlink()
                    print("[startup] char_wb 캐시 감지 → 삭제 후 word-level 재빌드")
            except Exception:
                cache.unlink(missing_ok=True)
        _build_index()
        # 시맨틱 인덱스(가용 시) — 백그라운드 빌드
        try:
            from .semantic_engine import build_index as _sem_build, is_available
            if is_available():
                _sem_build()
        except Exception as e:
            print(f"[startup] semantic index 빌드 스킵: {e}")
        # 사서 답변 속 도서 그래프 — 첫 클릭이 느리지 않게 미리 만든다
        from . import qa_books as _qb_mod
        _qb_mod.warm()
    _qa_sync.start(_rebuild_indexes)

_threading.Thread(target=_startup, daemon=True).start()
print(f"[agent] 시작 상태: key={'있음' if _core.api_key_present() else '없음'} "
      f"librarian={'on' if _agent.is_enabled() else 'off'} recommend={'on' if _rec.is_enabled() else 'off'} "
      f"model={_core.MODEL}", flush=True)
_cs.start()
_stats.start()

from . import kids_routes as _kids_routes
app.include_router(_kids_routes.router)
_kids_routes.start()


@app.on_event("shutdown")
def _flush_community():
    _cs.flush()
    _stats.flush()


# ── YES24 Open API ───────────────────────────────────────────
_YES24_KEY = os.getenv("YES24_API_KEY", "")
_YES24_BASE = "https://apis.yes24.com/v1/goods"
_GOOGLE_BOOKS_URL  = "https://www.googleapis.com/books/v1/volumes"
_TAG_RE = re.compile(r"<[^>]+>")


def _yes24_book(b: dict) -> dict:
    cd = b.get("contentDetail") or {}
    desc = cd.get("bookIntroduction") or cd.get("bookSummary") or ""
    return {
        "title":     b.get("title", ""),
        "author":    b.get("author", ""),
        "publisher": b.get("publisher", ""),
        "isbn":      b.get("isbn13") or "",
        "cover":     b.get("cover") or "",
        "link":      b.get("link", ""),
        "desc":      _TAG_RE.sub("", desc).strip(),
        "source":    "yes24",
    }


async def _yes24_get(path: str, params: dict) -> list[dict]:
    if not _YES24_KEY:
        print("[yes24] YES24_API_KEY 미설정")
        return []
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            r = await client.get(f"{_YES24_BASE}/{path}", params=params,
                                 headers={"X-Api-Key": _YES24_KEY})
        if r.status_code != 200:
            print(f"[yes24] {path} HTTP {r.status_code}: {r.text[:200]}")
            return []
        return [_yes24_book(b) for b in (r.json().get("data") or {}).get("items") or []]
    except Exception as e:
        print(f"[yes24] {path} error: {e}")
        return []


async def _yes24_search(q: str, page: int = 1, page_size: int = 50) -> list[dict]:
    return await _yes24_get("itemList", {
        "query": q, "category": "BOOK", "sort": "RELATION",
        "page": page, "pageSize": page_size,
    })


# 표지·소개 조회 결과 캐시 (일일 호출 한도 절약)
_book_info_cache: dict[str, dict] = {}


_SET_RE = re.compile(r"세트|\(전\s*\d+권\)|전\d+권|시리즈")


async def _yes24_info(q: str, isbn: str) -> dict:
    key = f"{isbn}|{q}"
    if key in _book_info_cache:
        return _book_info_cache[key]
    items = []
    if isbn and not q:
        items = await _yes24_get("itemDetail", {"searchType": "ISBN13", "query": isbn})
    if q:
        # 제목 검색 결과에서 그 ISBN 판본(없으면 단권)을 고른다 — ISBN 상세 조회는 다른 상품을 돌려줄 때가 있다.
        # '알사탕 백희나'처럼 저자·출판사를 붙이면 세트 상품만 나올 수 있어, 못 찾으면 끝 단어를 빼고 다시 찾는다.
        words, queries = q.split(), [q]
        while len(words) > 1 and len(queries) < 3:
            words = words[:-1]
            queries.append(" ".join(words))
        pool = []
        for qq in queries:
            found = await _yes24_search(qq, 1, 20)
            pool += found
            if isbn:
                items = [b for b in found if b["isbn"] == isbn]
                if items:
                    break
            elif any(b["isbn"] and not _SET_RE.search(b.get("title", "")) for b in found):
                break
        if not items:
            # 세트 상품(ISBN 없음, '세트'·'전N권')보다 단권을 우선한다
            single = [b for b in pool if b["isbn"] and not _SET_RE.search(b.get("title", ""))]
            items = single or [b for b in pool if b["isbn"]] or pool
    b = items[0] if items else {}
    info = {"cover": b.get("cover", ""), "desc": b.get("desc", ""), "link": b.get("link", "")}
    if len(_book_info_cache) > 5000:
        _book_info_cache.clear()
    _book_info_cache[key] = info
    return info


async def _google_books_search(q: str, max_results: int = 40) -> list[dict]:
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.get(_GOOGLE_BOOKS_URL, params={
                "q": q, "langRestrict": "ko", "maxResults": min(max_results, 40),
            })
        items = r.json().get("items", [])
        return [{
            "title":     v.get("title", ""),
            "author":    ", ".join(v.get("authors", [])),
            "publisher": v.get("publisher", ""),
            "isbn":      next((x["identifier"] for x in v.get("industryIdentifiers", []) if x["type"] == "ISBN_13"), ""),
            "cover":     (v.get("imageLinks", {}).get("thumbnail") or "").replace("http://", "https://"),
            "link":      v.get("infoLink", ""),
            "source":    "google",
        } for i in items for v in [i.get("volumeInfo", {})]]
    except Exception as e:
        print(f"[book-search] google error: {e}")
        return []


# ── 국립중앙도서관 외부 API ──────────────────────────────────
API_KEY = os.getenv("NL_API_KEY")
SEARCH_URL = "https://www.nl.go.kr/NL/search/openApi/search.do"
SASEO_URL  = "https://www.nl.go.kr/NL/search/openApi/saseoApi.do"
NL_QA_VIEW_URL = "https://www.nl.go.kr/NL/contents/N30501000000.do?schM=view&ackRecKey={rec_key}"

# Claude 답변 본문에서 『도서명』을 추출해 도서 검색 API와 연동하기 위한 정규식
_BOOK_TITLE_RE = re.compile(r"『([^』]{1,60})』")


def strip_html(text: str) -> str:
    import html as _html
    text = _html.unescape(text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def parse_search_xml(xml_text: str, keyword: str) -> Tuple[list, int]:
    try:
        root = ET.fromstring(xml_text)
        total = int(root.findtext(".//total") or 0)
        items = []
        for item in root.findall(".//item"):
            title = item.findtext("title_info") or ""
            items.append({
                "id":          item.findtext("id"),
                "title":       title,
                "author":      item.findtext("author_info") or "-",
                "publisher":   item.findtext("pub_info") or "-",
                "year":        item.findtext("pub_year_info") or "-",
                "call_no":     item.findtext("call_no") or "-",
                "kdc_name":    item.findtext("kdc_name_1s") or "-",
                "kdc_code":    item.findtext("kdc_code_1s") or "",
                "type":        item.findtext("type_name") or "-",
                "detail_link": "https://www.nl.go.kr" + (item.findtext("detail_link") or ""),
            })
        return items, total
    except Exception:
        return [], 0


def parse_saseo_xml(xml_text: str) -> list:
    try:
        root = ET.fromstring(xml_text)
        items = []
        for item in root.findall(".//item"):
            image = item.findtext("mokchFilePath") or item.findtext("recomfilepath") or ""
            image = image.strip().replace("http://", "https://")
            content = strip_html(item.findtext("recomcontens") or "")
            items.append({
                "recom_no":  item.findtext("recomNo"),
                "title":     item.findtext("recomtitle") or "-",
                "author":    item.findtext("recomauthor") or "-",
                "publisher": item.findtext("recompublisher") or "-",
                "call_no":   item.findtext("recomcallno") or "-",
                "image":     image.strip(),
                "content":   content,
                "isbn":      item.findtext("recomisbn") or "",
                "category":  item.findtext("drCodeName") or "",
            })
        return items
    except Exception:
        return []


# ── 사서 Q&A 엔드포인트 (RAG) ───────────────────────────────
class AskRequest(BaseModel):
    query: str
    top_k: int = 8


async def _enrich_with_books(answer_text: str, max_books: int = 5) -> list[dict]:
    """Claude 답변에서 『…』로 표기된 도서명을 추출해 국중도 검색 API로 메타데이터 보강."""
    if not API_KEY or not answer_text:
        return []
    titles = []
    seen = set()
    for t in _BOOK_TITLE_RE.findall(answer_text):
        t = t.strip()
        if t and t not in seen:
            seen.add(t)
            titles.append(t)
        if len(titles) >= max_books:
            break
    if not titles:
        return []

    async with httpx.AsyncClient(timeout=4.0) as client:
        async def _one(title: str) -> Optional[dict]:
            try:
                r = await client.get(SEARCH_URL, params={
                    "key": API_KEY, "kwd": title,
                    "pageNum": 1, "pageSize": 1,
                    "type_name": "도서", "sort": "S",
                })
                items, _ = parse_search_xml(r.text, title)
                if items:
                    items[0]["matched_title"] = title
                    return items[0]
            except Exception:
                return None
            return None
        results = await asyncio.gather(*[_one(t) for t in titles])
    return [r for r in results if r]


async def _catalog_search(q: str) -> list[dict]:
    """Agent의 search_book_catalog 도구 — YES24 우선, 없으면 Google Books."""
    return (await _yes24_search(q, 1, 5)) or (await _google_books_search(q, 5))


def _format_sources(results: list[dict]) -> list[dict]:
    return [{
        "rec_key": r.get("rec_key"),
        "question": r.get("question", "")[:150],
        "answer": r.get("answer", "")[:400],
        "subject": r.get("subject", ""),
        "answer_date": r.get("answer_date", ""),
        "answer_lib": r.get("answer_lib", ""),
        "search_type": r.get("search_type", ""),
        "score": round(r.get("combined_score", r.get("score", 0)), 4),
        "kw_rrf": round(r.get("kw_rrf", 0), 5),
        "vec_rrf": round(r.get("vec_rrf", 0), 5),
        "source_url": NL_QA_VIEW_URL.format(rec_key=r.get("rec_key", "")),
    } for r in results]


async def _template_answer(query: str, top_k: int) -> dict:
    """기존 방식: 하이브리드 검색 1회 + 정해진 문장 틀. Agent를 못 쓸 때의 대체 경로."""
    loop = asyncio.get_running_loop()
    results = await loop.run_in_executor(None, hybrid_search, query, top_k)
    chat = await loop.run_in_executor(None, get_librarian_response, query, results)
    return {**chat, "sources": results, "agent_steps": []}


@app.post("/api/librarian/ask")
async def librarian_ask(req: AskRequest):
    if not req.query.strip():
        raise HTTPException(status_code=400, detail="질문을 입력해주세요.")

    # 1) AI 사서 Agent — Claude가 검색 도구를 골라 쓰며 근거를 모으고 답한다
    chat = None
    agent_error = ""
    if _agent.is_enabled():
        agent = _agent.LibrarianAgent(catalog_search=_catalog_search)
        t0 = _time.monotonic()
        try:
            chat = await agent.run(req.query)
            _core.log_run("librarian", "ok", _time.monotonic() - t0, model=agent.model,
                          steps=agent.steps, usage=agent.usage,
                          extra=f"tier={chat.get('response_tier')} cites={len(chat.get('cited_indices', []))} q_len={len(req.query)}")
        except Exception as e:
            agent_error = type(e).__name__
            _core.log_run("librarian", "FAIL→template", _time.monotonic() - t0, model=agent.model,
                          steps=agent.steps, usage=agent.usage, error=repr(e)[:300])
    else:
        _core.log_run("librarian", "off(ANTHROPIC_API_KEY 없음 또는 LIBRARIAN_AGENT=0)→template", 0.0)

    # 2) Agent가 꺼져 있거나 실패하면 기존 템플릿 답변
    if chat is None:
        chat = await _template_answer(req.query, req.top_k)

    results = chat["sources"]

    # 3) 응답 본문 『도서명』 → 국중도 도서검색 API 메타데이터 보강
    book_cards = await _enrich_with_books(chat["response"])

    vec_engine = results[0].get("vector_engine", "tfidf") if results else "tfidf"
    _stats.record("librarian", req.query, results=len(results))

    return {
        "query": req.query,
        "response": chat["response"],
        "used_claude": chat["used_claude"],
        "source_count": chat["source_count"],
        "cited_indices": chat.get("cited_indices", []),
        "response_mode": chat.get("response_mode", "rag"),
        "response_tier": chat.get("response_tier", "high"),
        "top_score": chat.get("top_score", 0.0),
        "norm_score": chat.get("norm_score", 0.0),
        "data4lib_count": chat.get("data4lib_count", 0),
        "weights": {
            "vector": float(os.getenv("HYBRID_VECTOR_WEIGHT", "0.7")),
            "keyword": float(os.getenv("HYBRID_KEYWORD_WEIGHT", "0.3")),
        },
        "vector_engine": vec_engine,
        "agent_steps": [{
            "tool": s["tool"],
            "input": _agent.summarize_input(s["input"]),
            "result_count": s["result_count"],
            "error": s["error"],
        } for s in chat.get("agent_steps", [])],
        "agent_fallback": agent_error,
        "sources": _format_sources(results),
        "book_cards": book_cards,
    }


# ── 맞춤 추천 Agent ──────────────────────────────────────────
class RecommendRequest(BaseModel):
    mbti: str
    request: str = ""


def _community_recs(mbti: str) -> list[dict]:
    return (_cs.snapshot().get("recs") or {}).get(mbti, [])


@app.post("/api/recommend")
async def recommend(req: RecommendRequest):
    mbti = (req.mbti or "").upper()
    if not _rec.MBTI_RE.match(mbti):
        raise HTTPException(status_code=400, detail="잘못된 MBTI 유형")
    request = req.request.strip()[:300]

    out = None
    agent_error = ""
    if _rec.is_enabled():
        agent = _rec.RecommendAgent(community_recs=_community_recs, catalog_search=_catalog_search)
        t0 = _time.monotonic()
        try:
            out = await agent.run(mbti, request)
            _core.log_run("recommend", "ok", _time.monotonic() - t0, model=agent.model,
                          steps=agent.steps, usage=agent.usage,
                          extra=f"mbti={mbti} books={len(out['books'])} dropped={out.get('dropped', 0)} req_len={len(request)}")
        except Exception as e:
            agent_error = type(e).__name__
            _core.log_run("recommend", "FAIL→curated", _time.monotonic() - t0, model=agent.model,
                          steps=agent.steps, usage=agent.usage, error=repr(e)[:300])
    else:
        _core.log_run("recommend", "off(ANTHROPIC_API_KEY 없음 또는 RECOMMEND_AGENT=0)→curated", 0.0)
    if out is None:
        out = _rec.default_recommendation(mbti)
    if request:
        _stats.record("recommend", request, mbti=mbti, results=len(out["books"]))

    return {
        "mbti": mbti,
        "request": request,
        "summary": out["summary"],
        "books": out["books"],
        "dropped": out.get("dropped", 0),
        "used_claude": out["used_claude"],
        "response_mode": out["response_mode"],
        "agent_steps": [{
            "tool": s["tool"],
            "input": _agent.summarize_input(s["input"]),
            "result_count": s["result_count"],
            "error": s["error"],
        } for s in out.get("agent_steps", [])],
        "agent_fallback": agent_error,
    }


class FeedbackRequest(BaseModel):
    query: str
    response_tier: str
    top_score: float = 0.0
    norm_score: float = 0.0
    helpful: bool


@app.post("/api/librarian/feedback")
async def librarian_feedback(req: FeedbackRequest):
    """이용자 피드백 저장 — 임계값 자동 튜닝 데이터 수집용."""
    with _get_conn() as conn:
        conn.execute(
            "INSERT INTO feedback (query, response_tier, top_score, norm_score, helpful) "
            "VALUES (?, ?, ?, ?, ?)",
            (req.query[:500], req.response_tier, req.top_score, req.norm_score, int(req.helpful)),
        )
        conn.commit()
    return {"status": "ok"}


@app.post("/api/crawl/start")
async def crawl_start(request: Request, force: bool = Query(False, description="True면 기존 답변까지 전수 재수집"),
                      x_admin_key: str = Header("")):
    """수집은 nl.go.kr에 부담을 주므로 관리자만 시작할 수 있다(관리자 페이지의 '지금 동기화')."""
    _require_admin(request, x_admin_key)
    if not _qa_sync.run_in_background("manual", force):
        return {"status": "already_running", **crawl_state}
    return {"status": "started", "force": force, **crawl_state}


@app.post("/api/presence/ping")
async def presence_ping(sid: str = Query(...)):
    now = _time.time()
    _presence[sid] = now
    cutoff = now - _PRESENCE_TTL
    stale = [k for k, v in _presence.items() if v < cutoff]
    for k in stale:
        del _presence[k]
    return {"online": len(_presence)}


@app.get("/api/presence/count")
async def presence_count():
    cutoff = _time.time() - _PRESENCE_TTL
    return {"online": sum(1 for v in _presence.values() if v >= cutoff)}


@app.get("/api/img-proxy")
async def img_proxy(url: str = Query(...)):
    """HTTP 이미지를 HTTPS 환경에서 사용하기 위한 프록시."""
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            r = await client.get(url)
        ct = r.headers.get("content-type", "image/jpeg")
        return Response(content=r.content, media_type=ct)
    except Exception:
        raise HTTPException(status_code=404, detail="image not found")


@app.get("/api/crawl/status")
async def crawl_status():
    return {"db_count": count_items(), **crawl_state}


@app.get("/api/librarian/stats")
async def librarian_stats():
    return {
        "db_count": count_items(),
        "crawl_stage": crawl_state["stage"],
        "crawl_running": crawl_state["running"],
        **_qa_sync.public_info(),
    }


# ── 도서 검색 프록시 (YES24 + Google Books) ──────────────────
@app.get("/api/book-search")
async def book_search_proxy(
    q: str = Query(..., description="검색어"),
    filter_type: str = Query("all", description="all|title|author|publisher"),
    max_results: int = Query(30, ge=1, le=100),
):
    field_map = {"title": "title", "author": "author", "publisher": "publisher"}

    if filter_type in field_map:
        google_q = {"title": f"intitle:{q}", "author": f"inauthor:{q}", "publisher": f"inpublisher:{q}"}[filter_type]
    else:
        google_q = q

    results = await asyncio.gather(
        _yes24_search(q, 1, 50), _yes24_search(q, 2, 50), _google_books_search(google_q),
    )
    items = [item for sub in results for item in sub]
    _stats.record("book_search", q, results=len(items))

    # YES24는 필드별 검색이 없으므로 결과에서 해당 필드로 거른다
    if filter_type in field_map:
        f, needle = field_map[filter_type], q.replace(" ", "").lower()
        items = [b for b in items if needle in (b[f] or "").replace(" ", "").lower()]

    seen, books = set(), []
    for b in items:
        key = b["isbn"] or (b["title"] + b["author"])
        if key not in seen:
            seen.add(key)
            books.append(b)

    return {"books": books[:max_results]}


# ── 표지·책 소개 조회 (YES24) ────────────────────────────────
@app.get("/api/book-info")
async def book_info(q: str = Query("", description="제목+저자"), isbn: str = Query("")):
    if not q and not isbn:
        raise HTTPException(status_code=400, detail="q 또는 isbn 필요")
    return await _yes24_info(q.strip(), isbn.strip())


# ── 커뮤니티 데이터 (추천 도서·후기·하트·참가자) ──────────────
_MBTI_RE = re.compile(r"^[EI][NS][TF][JP]$")


class RecIn(BaseModel):
    type: str
    title: str
    author: str = ""
    isbn: str = ""
    cover: str = ""
    publisher: str = ""
    review: str = ""
    userKey: str


class ReviewIn(BaseModel):
    bkey: str
    text: str
    mbti: str = "MBTI"
    title: str = ""
    userKey: str


class HeartIn(BaseModel):
    key: str
    userKey: str
    on: bool
    type: str = ""


class ParticipateIn(BaseModel):
    type: str
    userKey: str


class ImportIn(BaseModel):
    userKey: str
    recs: dict = {}
    reviews: dict = {}
    hearts: list = []


def _require_ready():
    # 원격 복원 전에 쓰면 복원 시 덮어써져 유실되므로 잠시 거절
    if not _cs.is_ready():
        raise HTTPException(status_code=503, detail="저장소 준비 중입니다. 잠시 후 다시 시도해 주세요.")


def _check_type(t: str):
    if not _MBTI_RE.match(t or ""):
        raise HTTPException(status_code=400, detail="잘못된 MBTI 유형")


@app.get("/api/community")
async def community_snapshot():
    return _cs.snapshot()


@app.get("/api/community/status")
async def community_status():
    return _cs.status()


@app.post("/api/community/recs")
async def community_add_rec(body: RecIn):
    _require_ready()
    _check_type(body.type)
    if not body.title.strip() or not body.userKey:
        raise HTTPException(status_code=400, detail="title, userKey 필요")
    return _cs.add_rec(body.type, body.model_dump())


@app.get("/api/community/reviews")
async def community_reviews(bkey: str = Query(...)):
    return {"reviews": _cs.get_reviews(bkey)}


@app.post("/api/community/reviews")
async def community_add_review(body: ReviewIn):
    _require_ready()
    if not body.text.strip() or not body.bkey or not body.userKey:
        raise HTTPException(status_code=400, detail="bkey, text, userKey 필요")
    return _cs.add_review(body.bkey[:100], body.model_dump())


@app.post("/api/community/heart")
async def community_heart(body: HeartIn):
    _require_ready()
    if not body.key or not body.userKey:
        raise HTTPException(status_code=400, detail="key, userKey 필요")
    mbti = body.type if _MBTI_RE.match(body.type or "") else ""
    return {"count": _cs.set_heart(body.key[:200], body.userKey[:64], body.on, mbti)}


@app.post("/api/community/participate")
async def community_participate(body: ParticipateIn):
    _require_ready()
    _check_type(body.type)
    _cs.participate(body.type, body.userKey[:64])
    return {"ok": True}


@app.post("/api/community/import")
async def community_import(body: ImportIn):
    _require_ready()
    recs = {t: v for t, v in body.recs.items() if _MBTI_RE.match(t) and isinstance(v, list)}
    reviews = {k[:100]: v for k, v in body.reviews.items() if isinstance(v, list)}
    hearts = [h for h in body.hearts if isinstance(h, str)][:500]
    return {"added": _cs.import_local(body.userKey[:64], recs, reviews, hearts)}


# ── 관리자 (커뮤니티 글 삭제) ───────────────────────────────
from fastapi import Header, Request

_ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
_admin_fails: dict[str, list[float]] = {}  # IP → 최근 실패 시각
_ADMIN_MAX_FAILS, _ADMIN_WINDOW = 5, 600     # 10분에 5번 틀리면 잠시 차단


def _require_admin(request: Request, key: str):
    if not _cs.admin_configured(_ADMIN_PASSWORD):
        raise HTTPException(status_code=503, detail="ADMIN_PASSWORD가 설정되지 않았습니다.")
    ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "").split(",")[0].strip()
    now = _time.time()
    fails = [t for t in _admin_fails.get(ip, []) if now - t < _ADMIN_WINDOW]
    if len(fails) >= _ADMIN_MAX_FAILS:
        raise HTTPException(status_code=429, detail="비밀번호를 여러 번 틀렸습니다. 10분 뒤 다시 시도해 주세요.")
    if not _cs.check_admin_password(key, _ADMIN_PASSWORD):
        _admin_fails[ip] = fails + [now]
        raise HTTPException(status_code=401, detail="비밀번호가 올바르지 않습니다.")
    _admin_fails.pop(ip, None)


class AdminDeleteIn(BaseModel):
    kind: str   # rec | review
    group: str  # rec: MBTI 유형, review: 도서 키
    id: str


class AdminPasswordIn(BaseModel):
    newPassword: str


@app.post("/api/admin/password")
async def admin_change_password(body: AdminPasswordIn, request: Request, x_admin_key: str = Header("")):
    _require_admin(request, x_admin_key)
    _require_ready()
    pw = body.newPassword
    if not (4 <= len(pw) <= 100) or pw != pw.strip():
        raise HTTPException(status_code=400, detail="비밀번호는 앞뒤 공백 없이 4~100자로 정해 주세요.")
    _cs.set_admin_password(pw)
    return {"ok": True}


@app.get("/api/admin/items")
async def admin_items(request: Request, x_admin_key: str = Header("")):
    _require_admin(request, x_admin_key)
    return _cs.admin_list()


@app.post("/api/admin/delete")
async def admin_delete(body: AdminDeleteIn, request: Request, x_admin_key: str = Header("")):
    _require_admin(request, x_admin_key)
    _require_ready()
    if body.kind not in ("rec", "review"):
        raise HTTPException(status_code=400, detail="kind는 rec 또는 review")
    if not _cs.admin_delete(body.kind, body.group, body.id):
        raise HTTPException(status_code=404, detail="이미 삭제되었거나 없는 항목입니다.")
    return {"ok": True}


# ── 사서 Q&A 동기화 (관리자) ─────────────────────────────────
class QaSyncIn(BaseModel):
    force: bool = False


@app.get("/api/admin/qa-sync")
async def admin_qa_sync_status(request: Request, x_admin_key: str = Header("")):
    _require_admin(request, x_admin_key)
    return _qa_sync.status()


@app.post("/api/admin/qa-sync/run")
async def admin_qa_sync_run(body: QaSyncIn, request: Request, x_admin_key: str = Header("")):
    _require_admin(request, x_admin_key)
    started = _qa_sync.run_in_background("manual", body.force)
    return {"started": started, **_qa_sync.status()}


# ── 검색·조회 통계 ─────────────────────────────────────────
class StatsViewIn(BaseModel):
    title: str
    author: str = ""
    mbti: str = ""


_view_hits: dict[str, list[float]] = {}


@app.post("/api/stats/view")
async def stats_view(body: StatsViewIn, request: Request):
    """유형 방에서 책 상세를 열면 화면이 알려 준다(통계용, IP는 저장하지 않고 남용만 막는다)."""
    ip = _client_ip(request)
    now = _time.time()
    hits = [t for t in _view_hits.get(ip, []) if now - t < 60]
    if len(hits) >= 60:
        return {"ok": False}
    _view_hits[ip] = hits + [now]
    if len(_view_hits) > 5000:
        _view_hits.clear()
    mbti = (body.mbti or "").upper()
    _stats.record("view_book", title=body.title, author=body.author,
                  mbti=mbti if _rec.MBTI_RE.match(mbti) else "")
    return {"ok": True}


def _stats_args(days: int, src: str) -> tuple[int, str]:
    if src and src not in _stats.SOURCES and src not in ("search", "view"):
        raise HTTPException(status_code=400, detail="잘못된 구분")
    return max(0, min(days, 3650)), src


@app.get("/api/admin/stats")
async def admin_stats(request: Request, days: int = 30, src: str = "", x_admin_key: str = Header("")):
    _require_admin(request, x_admin_key)
    return _stats.summary(*_stats_args(days, src))


@app.get("/api/admin/stats.csv")
async def admin_stats_csv(request: Request, days: int = 0, src: str = "", x_admin_key: str = Header("")):
    _require_admin(request, x_admin_key)
    body = _stats.export_csv(*_stats_args(days, src))
    return Response(content=body.encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="search_stats.csv"'})


# ── 사서 답변 속 책: 도서 그래프 · 시맨틱 검색 · 퍼지 매칭 + AI 가이드 ──────
from collections import OrderedDict as _OrderedDict
from . import qa_books as _qb
from . import book_guide_agent as _guide

_rate_hits: dict[str, dict[str, list[float]]] = {}


def _rate_ok(bucket: str, request: Request, limit: int, window: float = 60.0) -> bool:
    """IP당 분당 호출 수 제한(메모리에만, 저장하지 않는다)."""
    ip = _client_ip(request)
    now = _time.time()
    hits_by_ip = _rate_hits.setdefault(bucket, {})
    hits = [t for t in hits_by_ip.get(ip, []) if now - t < window]
    if len(hits) >= limit:
        hits_by_ip[ip] = hits
        return False
    hits_by_ip[ip] = hits + [now]
    if len(hits_by_ip) > 5000:
        hits_by_ip.clear()
    return True


def _lib_book_payload(title: str, author: str) -> dict:
    g = _qb.graph()
    m = _qb.match(title, author, g=g)
    rel = _qb.related(m["key"], limit=8, g=g) if m else []
    men = _qb.mentions(m["key"], limit=6, g=g) if m else []
    skip = {_qb.norm(title)} | ({m["key"]} if m else set()) | {r["key"] for r in rel}
    # 퍼지(글자 n-gram) 유사도가 너무 낮은 제목은 잡음이라 보여 주지 않는다
    fz = [f for f in _qb.fuzzy(title, author, limit=12, g=g) if f["key"] not in skip and f["score"] >= 0.25][:6]
    # 시맨틱(벡터) + 키워드 하이브리드 — 책을 추천한 답변은 이미 위에 보이므로 뺀다
    men_keys = {x["rec_key"] for x in men}
    sim = _format_sources(hybrid_search(f"{title} {author}".strip(), 10))
    similar = [s for s in sim if s.get("rec_key") not in men_keys][:5]
    for x in men:
        x["source_url"] = NL_QA_VIEW_URL.format(rec_key=x.get("rec_key", ""))
    return {
        "query": {"title": title, "author": author},
        "book": m,
        "related": rel,
        "mentions": men,
        "similar_qa": similar,
        "vector_engine": sim[0].get("vector_engine", "tfidf") if sim else "",
        "fuzzy": fz,
        "graph_size": {"books": len(g["books"]), "answers": len(g["qa_books"])},
    }


@app.get("/api/librarian/book")
async def librarian_book(title: str = Query(..., max_length=120), author: str = Query("", max_length=60)):
    """사서 답변에서 누른 책 — 도서 그래프(함께 추천·같은 저자), 추천한 답변, 의미가 비슷한 Q&A, 제목이 비슷한 책."""
    title, author = title.strip(), author.strip()
    if not _qb.norm(title):
        raise HTTPException(status_code=400, detail="책 제목이 필요해요.")
    out = await _core.run_blocking(_lib_book_payload, title, author)
    _stats.record("view_lib", title=title, author=author)
    return out


class AnswerBook(BaseModel):
    title: str
    author: str = ""


class AnswerGraphIn(BaseModel):
    books: list[AnswerBook]


@app.post("/api/librarian/answer-graph")
async def librarian_answer_graph(body: AnswerGraphIn):
    """사서 답변에 나온 책들을 한 장의 관계 지도로 — 책끼리의 관계 + 여러 권과 이어진 다음 책."""
    items = [{"title": b.title.strip()[:120], "author": b.author.strip()[:60]} for b in body.books[:12]]
    if not any(_qb.norm(i["title"]) for i in items):
        raise HTTPException(status_code=400, detail="책 제목이 필요해요.")
    return await _core.run_blocking(_qb.answer_graph, items)


class BookGuideIn(BaseModel):
    title: str
    author: str = ""
    question: str = ""


_guide_cache: "_OrderedDict[tuple, dict]" = _OrderedDict()
_GUIDE_CACHE_MAX = 300


@app.post("/api/librarian/book/guide")
async def librarian_book_guide(body: BookGuideIn, request: Request):
    """AI Agent가 도서 그래프·Q&A 검색·퍼지 매칭 도구로 책을 풀어 준다. 못 쓰면 규칙 기반 안내."""
    title, author, question = body.title.strip()[:120], body.author.strip()[:60], body.question.strip()[:300]
    if not _qb.norm(title):
        raise HTTPException(status_code=400, detail="책 제목이 필요해요.")
    key = (_qb.norm(title), _qb.norm(author), question)
    if key in _guide_cache:
        _guide_cache.move_to_end(key)
        return {**_guide_cache[key], "cached": True}
    info = await _yes24_info(f"{title} {author}".strip(), "")
    desc = info.get("desc", "")
    out = None
    if not _guide.is_enabled():
        _core.log_run("book-guide", "off(ANTHROPIC_API_KEY 없음 또는 BOOK_GUIDE_AGENT=0)→fallback", 0.0)
    elif not _rate_ok("guide", request, 10):
        _core.log_run("book-guide", "rate-limited→fallback", 0.0)
    else:
        agent = _guide.BookGuideAgent(qa_search=lambda q: hybrid_search(q, 6))
        t0 = _time.monotonic()
        try:
            out = await agent.run(title, author, question, desc)
            _core.log_run("book-guide", "ok", _time.monotonic() - t0, model=agent.model, steps=agent.steps,
                          usage=agent.usage, extra=f"next={len(out['read_next'])} q_len={len(question)}")
        except Exception as e:
            _core.log_run("book-guide", "FAIL→fallback", _time.monotonic() - t0, model=agent.model,
                          steps=agent.steps, usage=agent.usage, error=repr(e)[:300])
    if out is None:
        return await _core.run_blocking(_guide.fallback, title, author, desc)
    _guide_cache[key] = out
    while len(_guide_cache) > _GUIDE_CACHE_MAX:
        _guide_cache.popitem(last=False)
    return out


# ── 학교도서관 '우리학교 검색'(독서로 read365) 연결 ─────────────────
READ365_SCHOOL_API = "https://read365.edunet.net/dls/api/school/list"
SCHOOL_PROVS = {"B10", "C10", "D10", "E10", "F10", "G10", "H10", "I10", "J10",
                "K10", "M10", "N10", "P10", "Q10", "R10", "S10", "T10"}
_school_cache: "_OrderedDict[tuple, list]" = _OrderedDict()


@app.get("/api/school/search")
async def school_search(request: Request, prov: str = Query(...), q: str = Query(..., max_length=30)):
    """학교 이름으로 학교 찾기 — 브라우저에서 바로 부를 수 없어(CORS) 서버가 대신 묻는다."""
    q = q.strip()
    if prov not in SCHOOL_PROVS:
        raise HTTPException(status_code=400, detail="지역을 골라 주세요.")
    if len(q) < 1:
        raise HTTPException(status_code=400, detail="학교 이름을 입력해 주세요.")
    key = (prov, q)
    if key in _school_cache:
        return {"schools": _school_cache[key]}
    if not _rate_ok("school", request, 30):
        raise HTTPException(status_code=429, detail="잠시 후 다시 검색해 주세요.")
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.get(READ365_SCHOOL_API, params={
                "provCode": prov, "searchKeyword": q, "schoolLevel": "", "schoolCode": ""})
        data = r.json().get("data") or []
    except Exception as e:
        print(f"[school] 학교 찾기 실패: {type(e).__name__}")
        raise HTTPException(status_code=502, detail="학교 목록을 불러오지 못했어요.")
    schools = [{
        "neisCode": str(d.get("neisCode", ""))[:20],
        "schoolName": str(d.get("schoolName", ""))[:60],
        "schoolLevel": str(d.get("schoolLevel", ""))[:20],
        "addr": str(d.get("addr", ""))[:80],
        "provCode": prov,
    } for d in data[:40] if d.get("neisCode") and d.get("schoolName")]
    _school_cache[key] = schools
    while len(_school_cache) > 1000:
        _school_cache.popitem(last=False)
    return {"schools": schools}


# ── 네컷 QR 공유 ─────────────────────────────────────────────
from fastapi.responses import HTMLResponse
from . import share_store as _share


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "")


def _share_url(request: Request, share_id: str) -> str:
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}/s/{share_id}"


@app.post("/api/share")
async def share_upload(request: Request):
    """네컷 JPEG을 24시간 보관하고 QR·링크로 열 수 있는 주소를 돌려준다."""
    data = await request.body()
    try:
        share_id = _share.save(data, _client_ip(request))
    except _share.ShareError as e:
        raise HTTPException(status_code=e.status, detail=e.message)
    return {
        "id": share_id,
        "url": _share_url(request, share_id),
        "qr": f"/api/share/{share_id}/qr.svg",
        "expires_hours": int(_share.TTL_SEC // 3600),
    }


@app.get("/api/share/{share_id}.jpg")
async def share_image(share_id: str):
    data = _share.load(share_id)
    if data is None:
        raise HTTPException(status_code=404, detail="만료되었거나 없는 이미지입니다.")
    return Response(content=data, media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=3600"})


@app.get("/api/share/{share_id}/qr.svg")
async def share_qr(share_id: str, request: Request):
    if _share.load(share_id) is None:
        raise HTTPException(status_code=404, detail="만료되었거나 없는 이미지입니다.")
    return Response(content=_share.qr_svg(_share_url(request, share_id)), media_type="image/svg+xml",
                    headers={"Cache-Control": "private, max-age=3600"})


@app.get("/s/{share_id}", response_class=HTMLResponse)
async def share_page(share_id: str):
    if _share.load(share_id) is None:
        return HTMLResponse(
            "<!DOCTYPE html><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<body style='font-family:sans-serif;text-align:center;padding:60px 20px'>"
            "<h3>링크가 만료되었어요</h3><p>네컷 공유 링크는 24시간 동안만 열립니다.</p>"
            "<a href='/'>MBTI Book Talk로 가기 →</a></body>", status_code=404)
    return HTMLResponse(_share.viewer_html(share_id), headers={"Cache-Control": "no-store"})


# HTML·JS에 캐시 헤더가 없으면 브라우저가 배포 전 옛 페이지를 계속 쓰므로 매번 재검증하게 한다
@app.middleware("http")
async def _no_stale_pages(request, call_next):
    resp = await call_next(request)
    path = request.url.path
    if not path.startswith("/api/") and (path.endswith("/") or path.endswith((".html", ".js"))):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


# 화면에 필요한 파일만 공개한다.
# 예전에는 저장소 루트 전체를 공개해서 .git/, data/(커뮤니티 데이터·관리자 비밀번호 해시),
# server/(소스·DB)까지 누구나 받아 갈 수 있었다.
from fastapi.responses import FileResponse

_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_PUBLIC_PAGES = {"index.html", "admin.html"}


@app.get("/", include_in_schema=False)
async def _index_page():
    return FileResponse(os.path.join(_root, "index.html"), media_type="text/html")


@app.get("/{page}.html", include_in_schema=False)
async def _public_page(page: str):
    name = f"{page}.html"
    if name not in _PUBLIC_PAGES:
        raise HTTPException(status_code=404, detail="Not Found")
    return FileResponse(os.path.join(_root, name), media_type="text/html")


app.mount("/js", StaticFiles(directory=os.path.join(_root, "js")), name="js")
if os.path.isdir(os.path.join(_root, "img")):
    app.mount("/img", StaticFiles(directory=os.path.join(_root, "img")), name="img")

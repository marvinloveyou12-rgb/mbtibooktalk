"""어린이·청소년 사서추천도서 검색 + 관계 그래프.

검색 (하이브리드)
  - 단어 벡터   : 단어 TF-IDF — 정확히 같은 낱말
  - 퍼지 벡터   : 글자 2~3-gram TF-IDF — 오타·띄어쓰기·조사 차이에 강함 ("해리포터" ≈ "해리 포터")
  - 의미 벡터   : 한국어 문장 임베딩(가능할 때만) — "공룡 좋아하는 7살" 처럼 뜻으로 찾기
  - 제목 퍼지 일치: 제목과 거의 같으면 가산점

그래프 (메모리 안의 그래프 DB)
  노드: 책 · 주제 · 연령 · 작가 · 추천월 · 키워드
  간선: 책-속성 (주제/연령/작가/추천월/키워드) + 책-책 (의미가 비슷함, 가중치=유사도)
  related(): 한 책에서 가까운 책을 관계 이유와 함께 돌려준다.
"""

from __future__ import annotations

import re
import threading
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from typing import Optional

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize

_lock = threading.Lock()
_state: dict = {"ready": False, "books": [], "by_id": {}}

_STOP = set("그리고 그러나 하지만 이야기 책 그림책 이 책은 있는 하는 것을 것이 수 있다 대한 통해 함께 우리 아이 아이들 어린이 "
            "한다 된다 있다 없는 위한 모든 같은 한 더 또 그 저 이런 그런 다시 바로 너무 정말 가장 많은 작가 작품 "
            "주인공 독자 시간 마음 세상 자신 사람 사람들 모습 이야기를 이야기다 보여준다 담았다 담은 들려준다".split())


def _norm(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", (text or "").lower())


def _doc(b: dict) -> str:
    return " ".join([b.get("title", ""), b.get("subject", ""), " ".join(b.get("ages", [])),
                     b.get("author", ""), b.get("intro", "")])


def _fuzzy_doc(b: dict) -> str:
    return " ".join([b.get("title", "")] * 3 + [b.get("subject", ""), " ".join(b.get("ages", [])),
                                                b.get("author", ""), b.get("intro", "")[:300]])


def _tokens(text: str) -> list[str]:
    # 한국어 조사 몇 개를 떼어 낸 2글자 이상 낱말
    out = []
    for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", text or ""):
        w = re.sub(r"(은|는|이|가|을|를|의|에|와|과|도|로|으로|에서|에게|처럼|까지|부터|이다|이며)$", "", w)
        if len(w) >= 2 and w not in _STOP:
            out.append(w.lower())
    return out


def _embed(texts: list[str]) -> Optional[np.ndarray]:
    try:
        from .semantic_engine import _try_load_model
        model = _try_load_model()
        if model is None:
            return None
        vec = model.encode(texts, batch_size=32, show_progress_bar=False, normalize_embeddings=True)
        return np.asarray(vec, dtype=np.float32)
    except Exception as e:
        print(f"[kids] 의미 벡터 생략: {e!r}", flush=True)
        return None


def build(books: list[dict], *, use_embeddings: bool = True, neighbors: int = 6) -> dict:
    """검색 인덱스와 그래프를 만든다."""
    books = [b for b in books if b.get("title")]
    st: dict = {"ready": bool(books), "books": books, "by_id": {b["id"]: b for b in books}}
    if not books:
        with _lock:
            _state.clear(); _state.update(st)
        return st

    word = TfidfVectorizer(tokenizer=_tokens, lowercase=False, token_pattern=None, min_df=1, sublinear_tf=True)
    W = word.fit_transform([_doc(b) for b in books])
    fuzzy = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 3), min_df=1, sublinear_tf=True)
    F = fuzzy.fit_transform([_fuzzy_doc(b) for b in books])
    E = _embed([f"{b['title']}. {b.get('subject','')}. {b.get('intro','')[:400]}" for b in books]) \
        if use_embeddings else None

    # 책-책 유사도 (의미 벡터가 있으면 함께)
    sim = (W @ W.T).toarray() * 0.5 + (F @ F.T).toarray() * 0.5
    if E is not None:
        sim = sim * 0.5 + (E @ E.T) * 0.5
    np.fill_diagonal(sim, 0)

    # 책마다 대표 키워드 3개
    vocab = np.array(word.get_feature_names_out())
    keywords = []
    for i in range(len(books)):
        row = W[i].toarray().ravel()
        top = [vocab[j] for j in row.argsort()[::-1][:6] if row[j] > 0]
        top = [t for t in top if t not in _norm(books[i].get("author", "")) and len(t) >= 2][:3]
        keywords.append(top)
        books[i]["keywords"] = top

    # 그래프: 속성 노드 + 책-책 간선
    attr_index: dict[tuple, set] = defaultdict(set)
    for i, b in enumerate(books):
        for kind, vals in (("subject", [b.get("subject")]), ("age", b.get("ages", [])),
                           ("author", [a.strip() for a in re.split(r"[;,]", b.get("author", "")) if a.strip()]),
                           ("month", [b.get("rec_month")]), ("keyword", keywords[i])):
            for v in vals:
                if v:
                    attr_index[(kind, re.sub(r"\s*(지음|글|그림|옮김|글·그림|엮음)\s*$", "", v))].add(i)
    sim_edges = {}
    for i in range(len(books)):
        order = sim[i].argsort()[::-1][:neighbors]
        sim_edges[i] = [(int(j), float(sim[i, j])) for j in order if sim[i, j] > 0.05]

    st.update({"word": word, "W": W, "fuzzy": fuzzy, "F": F, "E": E, "sim": sim,
               "attr_index": attr_index, "sim_edges": sim_edges,
               "pos": {b["id"]: i for i, b in enumerate(books)}})
    with _lock:
        _state.clear(); _state.update(st)
    return st


def state() -> dict:
    return _state


def facets(st: Optional[dict] = None) -> dict:
    st = st or _state
    books = st.get("books", [])
    return {
        "total": len(books),
        "ages": Counter(a for b in books for a in b.get("ages", [])).most_common(),
        "subjects": Counter(b.get("subject") for b in books if b.get("subject")).most_common(),
        "months": sorted(Counter(b.get("rec_month") for b in books if b.get("rec_month")).items(), reverse=True),
    }


def _match_filters(b: dict, age: str, subject: str, month: str = "") -> bool:
    if month and not (b.get("rec_month") or "").startswith(month):   # "2026-12" 또는 "2026"
        return False
    if age and not any(age.replace(" ", "") in a.replace(" ", "") for a in b.get("ages", [])):
        return False
    if subject and subject.replace(" ", "") not in (b.get("subject") or "").replace(" ", ""):
        return False
    return True


def search(query: str, *, age: str = "", subject: str = "", month: str = "", limit: int = 20,
           st: Optional[dict] = None) -> list[dict]:
    """하이브리드 검색. 각 결과에 score와 어떤 신호로 찾았는지(why)를 붙인다."""
    st = st or _state
    books = st.get("books", [])
    if not books:
        return []
    q = (query or "").strip()
    n = len(books)
    if not q:
        idx = [i for i in range(n) if _match_filters(books[i], age, subject, month)]
        idx.sort(key=lambda i: books[i].get("rec_month") or "", reverse=True)   # 최신 추천월부터 (안정 정렬)
        return [{**books[i], "score": 0.0, "why": []} for i in idx[:limit]]

    w = (st["word"].transform([q]) @ st["W"].T).toarray().ravel()
    f = (st["fuzzy"].transform([q]) @ st["F"].T).toarray().ravel()
    e = np.zeros(n)
    if st.get("E") is not None:
        qe = _embed([q])
        if qe is not None:
            e = (st["E"] @ qe[0]).ravel()
    has_e = st.get("E") is not None and e.any()
    score = (0.35 * w + 0.3 * f + 0.35 * e) if has_e else (0.55 * w + 0.45 * f)

    qn = _norm(q)
    out = []
    for i, b in enumerate(books):
        if not _match_filters(b, age, subject, month):
            continue
        tn = _norm(b["title"].split(":")[0])
        title_sim = SequenceMatcher(None, qn, tn).ratio() if qn and tn else 0
        s = float(score[i]) + (0.6 if qn and qn in _norm(b["title"]) else 0) + (0.4 * title_sim if title_sim > 0.6 else 0)
        if s <= 0.02:
            continue
        why = []
        if w[i] > 0.05: why.append("낱말 일치")
        if f[i] > 0.12: why.append("비슷한 표기")
        if has_e and e[i] > 0.35: why.append("비슷한 의미")
        if title_sim > 0.6 or (qn and qn in _norm(b["title"])): why.append("제목 일치")
        out.append({**b, "score": round(s, 4), "why": why})
    out.sort(key=lambda r: -r["score"])
    return out[:limit]


_REL_LABEL = {"subject": "같은 주제", "age": "같은 연령", "author": "같은 작가", "month": "같은 달 추천", "keyword": "공통 키워드"}


def related(book_id: str, *, limit: int = 8, st: Optional[dict] = None) -> list[dict]:
    """한 책과 연결된 책들. 의미 유사도 + 공유 속성으로 점수를 매긴다."""
    st = st or _state
    pos = st.get("pos", {})
    if book_id not in pos:
        return []
    i = pos[book_id]
    books = st["books"]
    score: dict[int, float] = defaultdict(float)
    reasons: dict[int, list[str]] = defaultdict(list)
    for j, w in st["sim_edges"].get(i, []):
        score[j] += w * 2
        reasons[j].append("내용이 비슷함")
    me = books[i]
    for (kind, val), members in st["attr_index"].items():
        if i not in members or len(members) > 60:
            continue
        bonus = {"author": 1.0, "keyword": 0.35, "subject": 0.15, "age": 0.1, "month": 0.05}[kind]
        for j in members:
            if j == i:
                continue
            score[j] += bonus
            label = f"{_REL_LABEL[kind]}: {val}" if kind in ("author", "keyword", "subject") else _REL_LABEL[kind]
            if label not in reasons[j]:
                reasons[j].append(label)
    ranked = sorted(score, key=lambda j: -score[j])[:limit]
    return [{**books[j], "score": round(score[j], 3), "reasons": sorted(reasons[j], key=_reason_rank)[:4]}
            for j in ranked]


_REASON_ORDER = ("같은 작가", "공통 키워드", "내용이 비슷함", "같은 주제", "같은 연령", "같은 달 추천")


def _reason_rank(r: str) -> int:
    """화면에 먼저 보일 관계: 구체적인 것(작가·키워드)부터."""
    return next((i for i, p in enumerate(_REASON_ORDER) if r.startswith(p)), len(_REASON_ORDER))


def graph(book_id: str, *, limit: int = 8, st: Optional[dict] = None) -> dict:
    """한 책 중심의 관계 그래프 (화면에 그리기 위한 노드·간선)."""
    st = st or _state
    me = st.get("by_id", {}).get(book_id)
    if not me:
        return {"nodes": [], "edges": []}
    rel = related(book_id, limit=limit, st=st)
    nodes = [{"id": me["id"], "type": "book", "center": True, "title": me["title"]}]
    edges = []
    for r in rel:
        nodes.append({"id": r["id"], "type": "book", "title": r["title"], "score": r["score"]})
        edges.append({"from": me["id"], "to": r["id"], "label": r["reasons"][0] if r["reasons"] else "",
                      "reasons": r["reasons"], "weight": r["score"]})
    return {"nodes": nodes, "edges": edges}

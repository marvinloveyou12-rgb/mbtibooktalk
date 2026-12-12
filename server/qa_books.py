"""사서 Q&A 속 도서 그래프 + 퍼지 제목 검색.

국립중앙도서관 사서 답변에는 "• 제목 : 부제 / 저자, 출판사, 2023" 꼴의 도서 목록이 많다.
이것을 뽑아
- 노드: 책 (제목·저자·출판사·연도, 그 책이 나온 사서 답변들)
- 관계: 같은 사서 답변에 함께 추천됨(공동 추천), 같은 저자
로 그래프를 만들고, 글자 n-gram TF-IDF(퍼지 벡터)로 제목을 찾는다 — 띄어쓰기·부제·오타가 달라도 맞춘다.

DB가 바뀌면(동기화) invalidate()로 다시 만든다. 처음 쓸 때 만들어지고, 서버 시작 때 미리 만들어 둔다.
"""
from __future__ import annotations

import math
import re
import threading
from collections import Counter, defaultdict

from . import database as _db

# "• 제목 : 부제 / 저자, 출판사, 2023" — 앞의 글머리표·번호는 있어도 없어도 되고, "제목/ 저자"처럼 띄어쓰기가 없어도 된다
_LINE = re.compile(r"^\s*(?:[•·\-\*▶▷○●◦ㅇ]|\d{1,3}[.)])?\s*(?P<t>[^/\n]{2,150}?)\s*/\s*(?P<rest>[^\n]{2,250})$")
_YEAR = re.compile(r"(?:19|20)\d{2}")
_BRACKETS = re.compile(r"^[\(\[][^\)\]]{0,30}[\)\]]\s*")
_AUTHOR_TAIL = re.compile(r"\s*(?:지음|지은이|글|그림|글·그림|저|편|편저|엮음|옮김|역|외|공저|著|編)\s*$")
_NOISE = {"중심으로", "출처", "학술연구", "단행본", "학위논문", "학술기사", "참고자료", "온라인 정보원"}
_GENERIC_AUTHORS = {"", "편집부", "편집부 편", "미상", "저자 미상", "한국도서관협회", "국립중앙도서관"}


def norm(s: str) -> str:
    return re.sub(r"[\s\W_]+", "", (s or "").lower())


def _clean_title(t: str) -> str:
    t = re.sub(r"^[^\w(\[]+", "", t.strip()).strip("'\"‘’“”")  # ⦁ ⇒ 같은 글머리 기호
    t = _BRACKETS.sub("", t)
    t = re.sub(r"^\d{1,2}\s{2,}", "", t)          # "8  취업 성공 전략" 같은 번호
    if t.startswith("(") and ")" not in t:          # 짝 없는 여는 괄호
        t = t[1:]
    t = re.split(r"\s*[:：]\s+|\s+[:：]\s*|\s*=\s*", t)[0].strip()
    return t.strip(" .,·-")


def _clean_author(a: str) -> str:
    a = re.split(r"[;\[/]", a)[0].strip()
    a = _AUTHOR_TAIL.sub("", a).strip()
    return a[:60]


def parse_books(answer: str) -> list[dict]:
    """사서 답변 한 건에서 도서 목록을 뽑는다."""
    out, seen = [], set()
    for line in (answer or "").splitlines():
        m = _LINE.match(line)
        if not m:
            continue
        rest = m.group("rest")
        ym = _YEAR.search(rest)
        if not ym:
            continue
        title = _clean_title(m.group("t"))
        key = norm(title)
        if len(key) < 2 or len(title) > 70 or title in _NOISE or title.startswith(("[", "http")) or key.isdigit():
            continue
        if key in seen:
            continue
        seen.add(key)
        parts = [p.strip() for p in rest[:ym.start()].split(",") if p.strip()]
        author = _clean_author(parts[0]) if parts else ""
        publisher = parts[-1][:40] if len(parts) >= 2 else ""
        out.append({"key": key, "title": title, "author": author, "publisher": publisher, "year": ym.group(0)})
    return out


_lock = threading.Lock()
_G: dict | None = None


def invalidate():
    global _G
    with _lock:
        _G = None


def _build() -> dict:
    with _db.get_conn() as conn:
        rows = conn.execute("SELECT id, rec_key, question, subject, answer_date, answer FROM qa_items").fetchall()
    books: dict[str, dict] = {}
    qa_books: dict[int, list[str]] = {}
    qa_meta: dict[int, dict] = {}
    by_author: dict[str, set] = defaultdict(set)
    for r in rows:
        found = parse_books(r["answer"])
        if not found:
            continue
        qa_books[r["id"]] = [b["key"] for b in found]
        qa_meta[r["id"]] = {"rec_key": r["rec_key"], "question": (r["question"] or "")[:160],
                            "subject": r["subject"] or "", "answer_date": r["answer_date"] or ""}
        for b in found:
            node = books.setdefault(b["key"], {"key": b["key"], "title": b["title"], "qa": [],
                                               "authors": Counter(), "publishers": Counter(), "years": Counter()})
            node["qa"].append(r["id"])
            if b["author"]:
                node["authors"][b["author"]] += 1
            if b["publisher"]:
                node["publishers"][b["publisher"]] += 1
            node["years"][b["year"]] += 1
    for k, node in books.items():
        a = node["authors"].most_common(1)[0][0] if node["authors"] else ""
        node["author"] = a
        node["publisher"] = node["publishers"].most_common(1)[0][0] if node["publishers"] else ""
        node["year"] = node["years"].most_common(1)[0][0] if node["years"] else ""
        del node["authors"], node["publishers"], node["years"]
        if a not in _GENERIC_AUTHORS and len(norm(a)) >= 2:
            by_author[norm(a)].add(k)

    keys = list(books)
    vec = mat = None
    if keys:
        from sklearn.feature_extraction.text import TfidfVectorizer
        vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 3), min_df=1, sublinear_tf=True)
        mat = vec.fit_transform([books[k]["title"] for k in keys])
    return {"books": books, "qa_books": qa_books, "qa_meta": qa_meta, "by_author": by_author,
            "keys": keys, "vec": vec, "mat": mat}


def graph() -> dict:
    global _G
    with _lock:
        if _G is None:
            _G = _build()
        return _G


def warm():
    try:
        g = graph()
        print(f"[qa-books] 도서 그래프: 책 {len(g['books'])}권 · 사서 답변 {len(g['qa_books'])}건", flush=True)
    except Exception as e:
        print(f"[qa-books] 그래프 만들기 실패: {e}", flush=True)


def _public(node: dict, **extra) -> dict:
    return {"key": node["key"], "title": node["title"], "author": node["author"], "publisher": node["publisher"],
            "year": node["year"], "mentions": len(node["qa"]), **extra}


def fuzzy(title: str, author: str = "", limit: int = 6, g: dict | None = None) -> list[dict]:
    """글자 n-gram 벡터로 제목이 비슷한 책. 저자가 맞으면 점수를 조금 올린다."""
    g = g or graph()
    if not g["keys"] or not norm(title):
        return []
    q = g["vec"].transform([_clean_title(title) or title])
    sims = (g["mat"] @ q.T).toarray().ravel()
    top = sims.argsort()[::-1][: limit * 4]
    na = norm(author)
    out = []
    for i in top:
        s = float(sims[i])
        if s <= 0.05:
            break
        node = g["books"][g["keys"][i]]
        if na and len(na) >= 2 and (na in norm(node["author"]) or norm(node["author"]) in na) and node["author"]:
            s = min(1.0, s + 0.15)
        out.append(_public(node, score=round(s, 3)))
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


def match(title: str, author: str = "", g: dict | None = None) -> dict | None:
    g = g or graph()
    key = norm(_clean_title(title))
    if key in g["books"]:
        return _public(g["books"][key], score=1.0)
    cands = fuzzy(title, author, limit=1, g=g)
    return cands[0] if cands and cands[0]["score"] >= 0.6 else None


def related(key: str, limit: int = 10, g: dict | None = None) -> list[dict]:
    """같은 사서 답변에 함께 추천된 책(답변의 목록이 길수록 약하게) + 같은 저자."""
    g = g or graph()
    node = g["books"].get(key)
    if not node:
        return []
    score: Counter = Counter()
    together: Counter = Counter()
    for qid in node["qa"]:
        others = [k for k in g["qa_books"].get(qid, []) if k != key]
        if not others:
            continue
        w = 1.0 / math.log2(len(others) + 2)
        for k in others:
            score[k] += w
            together[k] += 1
    a = norm(node["author"])
    same_author = g["by_author"].get(a, set()) - {key} if a else set()
    for k in same_author:
        score[k] += 0.5
    # 같은 사서 답변에 함께 나온 책을 먼저, 저자만 같은 책은 뒤에 최대 3권
    # (흔한 이름은 다른 사람일 수 있어 공동 추천보다 앞세우지 않는다)
    co = [k for k, _ in score.most_common() if together[k]]
    only_author = sorted((k for k in same_author if not together[k]),
                         key=lambda k: -len(g["books"][k]["qa"]))[:3]
    picked = (co[: max(0, limit - len(only_author))] + only_author)[:limit]
    out = []
    for k, s in ((k, score[k]) for k in picked):
        reasons = []
        if k in same_author:
            reasons.append("같은 저자")
        if together[k]:
            reasons.append(f"같은 사서 답변 {together[k]}건에 함께 추천" if together[k] > 1 else "같은 사서 답변에 함께 추천")
        out.append(_public(g["books"][k], score=round(s, 3), reasons=reasons))
    return out


def mentions(key: str, limit: int = 6, g: dict | None = None) -> list[dict]:
    """그 책을 추천한 사서 답변(최근 답변 먼저)."""
    g = g or graph()
    node = g["books"].get(key)
    if not node:
        return []
    metas = [g["qa_meta"][q] for q in node["qa"] if q in g["qa_meta"]]
    metas.sort(key=lambda m: m.get("answer_date", ""), reverse=True)
    return metas[:limit]


def answer_graph(items: list[dict], extra: int = 8, g: dict | None = None) -> dict:
    """사서 답변 하나에 나온 책들을 한 장의 관계 지도로.

    - books: 답변 속 책(그래프에서 찾으면 저자·출판사·연도·추천 횟수를 채운다)
    - links: 답변 속 책끼리의 관계(같은 저자, 다른 사서 답변에도 함께 추천)
    - extra: 답변 속 책 여러 권과 이어진 책 — 다음에 읽을 만한 책(어느 책과 이어졌는지 from에 번호)
    """
    g = g or graph()
    books, keys = [], []
    for it in items[:12]:
        title, author = str(it.get("title", "")).strip(), str(it.get("author", "")).strip()
        if not norm(title):
            continue
        m = match(title, author, g=g)
        k = m["key"] if m else ""
        if k and k in keys:
            continue
        keys.append(k)
        books.append({"title": title, "author": author or (m["author"] if m else ""),
                      "publisher": m["publisher"] if m else "", "year": m["year"] if m else "",
                      "mentions": m["mentions"] if m else 0, "in_graph": bool(m)})
    links = []
    for i in range(len(books)):
        for j in range(i + 1, len(books)):
            a, b = keys[i], keys[j]
            if not a or not b:
                continue
            reasons = []
            na, nb = norm(g["books"][a]["author"]), norm(g["books"][b]["author"])
            if na and na == nb and g["books"][a]["author"] not in _GENERIC_AUTHORS:
                reasons.append("같은 저자")
            shared = len(set(g["books"][a]["qa"]) & set(g["books"][b]["qa"]))
            if shared:
                reasons.append(f"다른 사서 답변 {shared}건에도 함께 추천")
            if reasons:
                links.append({"a": i, "b": j, "reasons": reasons})
    score: Counter = Counter()
    src: dict[str, dict[int, str]] = defaultdict(dict)
    picked = set(k for k in keys if k)
    for i, k in enumerate(keys):
        if not k:
            continue
        for r in related(k, limit=10, g=g):
            if r["key"] in picked:
                continue
            score[r["key"]] += r["score"]
            src[r["key"]][i] = r["reasons"][0] if r["reasons"] else ""
    # 답변 속 책 여러 권과 이어진 책을 먼저
    order = sorted(score, key=lambda k: (-len(src[k]), -score[k]))[:extra]
    ext = [_public(g["books"][k], score=round(score[k], 3),
                   **{"from": sorted(src[k]), "reason": next(iter(src[k].values()), "")}) for k in order]
    return {"books": books, "links": links, "extra": ext}

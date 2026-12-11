"""국립중앙도서관 큐레이션 검색 — 정확도 보정.

국중도 검색 API(search.do)는 키워드가 제목·주제어·초록 어디에 있든 결과로 돌려주고
순서도 키워드와의 관련도와 잘 맞지 않는다. 그래서
  1) 제목 검색(srchTarget=title)과 전체 검색을 함께 불러와 합치고
  2) 제목에 키워드가 들어간 책을 위로 올려 다시 정렬하고
  3) KDC 주제는 키워드 사전이 아니라 실제로 찾은 책들의 분류로 정한다.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Optional

_SPACE = re.compile(r"\s+")
_PUNCT = re.compile(r"[\s\-_·:;,.!?()\[\]{}<>《》〈〉「」『』\"'“”‘’/]+")


def _norm(text: str) -> str:
    return _PUNCT.sub("", (text or "").lower())


def _tokens(keyword: str) -> list[str]:
    return [t for t in (_norm(w) for w in _SPACE.split(keyword or "")) if t]


def kdc_digit(code: str) -> Optional[str]:
    """'480.1', '4', '480' → '4'. 숫자로 시작하지 않으면 None."""
    code = (code or "").strip()
    return code[0] if code[:1].isdigit() else None


def title_match(title: str, keyword: str) -> int:
    """제목이 키워드와 얼마나 맞는지 점수 (0 = 전혀 없음)."""
    t, kw = _norm(title), _norm(keyword)
    if not t or not kw:
        return 0
    score = 0
    if kw in t:
        score += 10
        if t.startswith(kw):
            score += 3
    toks = _tokens(keyword)
    if len(toks) > 1:
        hit = sum(1 for tok in toks if tok in t)
        score += 3 * hit
        if hit == len(toks):
            score += 4
    return score


def merge_results(title_items: list[dict], all_items: list[dict]) -> list[dict]:
    """두 검색 결과를 합친다. 같은 책은 한 번만 (제목 검색 쪽을 우선)."""
    seen, out = set(), []
    for src, items in (("title", title_items), ("all", all_items)):
        for i, it in enumerate(items):
            key = it.get("id") or (_norm(it.get("title", "")) + "|" + _norm(it.get("author", "")))
            if key in seen:
                continue
            seen.add(key)
            out.append({**it, "_src": src, "_pos": i})
    return out


def vote_kdc(items: list[dict], keyword: str) -> Optional[str]:
    """찾은 책들의 KDC 대분류로 주제를 정한다.

    제목이 키워드와 맞는 책이 2권 이상이면 그 책들만, 아니면 전체에서 센다.
    가장 많은 분류가 2권 이상이고 30% 이상을 차지할 때만 채택한다.
    """
    matched = [it for it in items if title_match(it.get("title", ""), keyword) > 0]
    pool = matched if len(matched) >= 2 else items
    digits = [d for d in (kdc_digit(it.get("kdc_code", "")) for it in pool) if d]
    if not digits:
        return None
    code, n = Counter(digits).most_common(1)[0]
    if n >= 2 and n / len(digits) >= 0.3:
        return code
    return None


def rank_results(items: list[dict], keyword: str, kdc_code: Optional[str]) -> list[dict]:
    """관련도 순으로 다시 정렬한다. 점수가 같으면 API가 준 순서를 지킨다."""
    def score(it: dict) -> tuple:
        s = title_match(it.get("title", ""), keyword)
        if it.get("_src") == "title":
            s += 2
        if kdc_code and kdc_digit(it.get("kdc_code", "")) == kdc_code:
            s += 2
        return (-s, 0 if it.get("_src") == "title" else 1, it.get("_pos", 0))

    ranked = sorted(items, key=score)
    return [{k: v for k, v in it.items() if not k.startswith("_")} for it in ranked]

"""사서 응답 생성 모듈 — 국립중앙도서관 Q&A DB + 정보나루 대출 데이터 기반.

Claude API 없이 동작하며, 검색 결과와 정보나루 도서 데이터를 조합해 응답을 구성한다.
"""

import os
import re

from .data4lib import search_books

# 환경변수 (임계값 조정 가능)
RAG_SCORE_HIGH = float(os.getenv("RAG_SCORE_HIGH", "0.020"))
RAG_SCORE_MID  = float(os.getenv("RAG_SCORE_MID",  "0.013"))
RAG_MARGIN_MIN = float(os.getenv("RAG_MARGIN_MIN", "0.05"))
RAG_NORMALIZE  = os.getenv("RAG_NORMALIZE", "1") == "1"

_legacy = os.getenv("MIN_RAG_SCORE")
if _legacy:
    RAG_SCORE_MID = float(_legacy)

CONTEXT_TOP_N = 8


def _classify_tier(results: list[dict]) -> str:
    if not results:
        return "low"
    top = results[0]
    raw = float(top.get("combined_score", top.get("score", 0.0)))

    if RAG_NORMALIZE and "norm_score" in top:
        norm   = float(top.get("norm_score", 0.0))
        margin = float(top.get("margin", 0.0))
        if norm >= 0.6 and margin >= RAG_MARGIN_MIN:
            return "high"
        elif norm >= 0.3:
            return "mid"
        else:
            return "low"

    if raw >= RAG_SCORE_HIGH:
        return "high"
    elif raw >= RAG_SCORE_MID:
        return "mid"
    else:
        return "low"


_SENT_RE = re.compile(r"(?<=[.!?。])\s+|(?<=다\.)|(?<=요\.)")


def _clean(text: str) -> str:
    """원문 답변의 공백·불릿 기호를 정리한다."""
    text = re.sub(r"[ \t\u00a0]+", " ", text or "")
    text = re.sub(r"\s*[■□▶▷◆◇●○•]\s*", " · ", text)
    return re.sub(r"\s*\n\s*", " ", text).strip(" ·")


def _summary(text: str, limit: int) -> str:
    """앞부분을 문장 단위로 잘라 limit 글자 안쪽으로 요약한다."""
    text = _clean(text)
    if len(text) <= limit:
        return text
    out = ""
    for sent in _SENT_RE.split(text):
        sent = sent.strip()
        if not sent:
            continue
        if out and len(out) + len(sent) + 1 > limit:
            break
        out = f"{out} {sent}".strip()
    if not out or len(out) > limit:
        out = text[:limit].rsplit(" ", 1)[0]
    return out.rstrip(" ,·") + " …"


def _question_title(q: str, limit: int = 48) -> str:
    q = _clean(q)
    return q if len(q) <= limit else q[:limit].rstrip() + "…"


def _book_lines(d4l_books: list[dict]) -> list[str]:
    lines = []
    for b in d4l_books:
        meta = ", ".join(filter(None, [b.get("publisher", ""), str(b.get("pub_year", "") or "")]))
        lines.append(
            f"• 『{b.get('title', '')}』 — {b.get('authors') or '저자 미상'}"
            + (f" ({meta})" if meta else "")
            + f" · 대출 {b.get('loan_count', 0)}회"
        )
    return lines


def _build_response(
    user_query: str,
    results: list[dict],
    d4l_books: list[dict],
    tier: str,
) -> str:
    """AI 없이 만드는 기본 답변. 원문 전체는 아래 '참고한 Q&A' 카드에 있으므로
    여기서는 핵심만 짧게, 문단·목록으로 나눠 보여 준다. [n]은 참고 카드 번호."""
    blocks: list[str] = []

    if tier == "high":
        top = results[0]
        blocks.append(f"💡 핵심 답변\n{_summary(top.get('answer', ''), 260)} [1]")
        if len(results) > 1:
            blocks.append("📋 함께 볼 만한 사서 답변\n" + "\n".join(
                f"• {_question_title(r.get('question', ''))} [{i}]"
                for i, r in enumerate(results[1:4], 2)))
    elif tier == "mid":
        blocks.append("💡 질문과 비슷한 사서 답변을 찾았어요\n" + "\n".join(
            f"• {_question_title(r.get('question', ''))} [{i}]\n  → {_summary(r.get('answer', ''), 110)}"
            for i, r in enumerate(results[:3], 1)))
    else:
        blocks.append("💡 질문과 딱 맞는 사서 답변은 찾지 못했어요.\n"
                      "아래 대출 통계 추천 도서와 참고 자료를 확인해 보세요.")

    if d4l_books:
        blocks.append("📚 도서관에서 많이 빌린 관련 도서\n" + "\n".join(_book_lines(d4l_books)))

    if tier != "high":
        blocks.append("※ 더 정확한 안내는 국립중앙도서관 「사서에게 물어보세요」 https://www.nl.go.kr/ask/")

    return "\n\n".join(blocks).strip()


def get_librarian_response(user_query: str, search_results: list[dict]) -> dict:
    tier = _classify_tier(search_results)
    top  = search_results[0] if search_results else {}
    top_score  = float(top.get("combined_score", top.get("score", 0.0)))
    norm_score = float(top.get("norm_score", 0.0))

    d4l_books = search_books(user_query)
    response  = _build_response(user_query, search_results, d4l_books, tier)

    return {
        "response":      response,
        "used_claude":   False,
        "source_count":  len(search_results),
        "cited_indices": sorted({int(n) for n in re.findall(r"\[(\d{1,2})\]", response)
                                 if 1 <= int(n) <= len(search_results)}),
        "response_mode": "general" if tier == "low" else "rag",
        "response_tier": tier,
        "top_score":     round(top_score, 5),
        "norm_score":    round(norm_score, 5),
        "data4lib_count": len(d4l_books),
    }

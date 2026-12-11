"""AI 없이 만드는 기본 답변 형식 테스트 — 짧고, 블록·목록으로 나뉘고, 참고 번호가 맞아야 한다."""

from server.claude_chat import _build_response, get_librarian_response

LONG = "용산도서관에서는 사서추천도서를 제공합니다. " * 30
RESULTS = [
    {"question": "아이 책 추천\n 35개월 아이에게 맞는 책을 알려주세요", "answer": LONG},
    {"question": "도서선정을 위한 자료", "answer": "■ 사서추천도서 목록 • 2012 추천 도서"},
    {"question": "세 번째 질문", "answer": "짧은 답"},
]
BOOKS = [{"title": "불안", "authors": "알랭 드 보통", "publisher": "은행나무", "pub_year": "2011", "loan_count": 120}]


def test_high_tier_is_short_and_structured():
    text = _build_response("q", RESULTS, BOOKS, "high")
    blocks = text.split("\n\n")
    assert blocks[0].startswith("💡 핵심 답변")
    assert len(blocks[0]) < 320                       # 원문을 통째로 붙이지 않는다
    assert "• 도서선정을 위한 자료 [2]" in text
    assert "• 『불안』 — 알랭 드 보통 (은행나무, 2011) · 대출 120회" in text


def test_mid_tier_lists_each_answer_with_citation():
    text = _build_response("q", RESULTS, [], "mid")
    for n in (1, 2, 3):
        assert f"[{n}]" in text
    assert "■" not in text and "\n " not in text.replace("\n  →", "")


def test_low_tier_without_books_still_guides_user():
    text = _build_response("q", [], [], "low")
    assert "찾지 못했어요" in text and "nl.go.kr/ask" in text


def test_cited_indices_match_text(monkeypatch):
    monkeypatch.setattr("server.claude_chat.search_books", lambda q: [])
    out = get_librarian_response("q", [dict(r, combined_score=0.03, norm_score=0.9, margin=0.2) for r in RESULTS])
    assert out["cited_indices"] == [1, 2, 3]

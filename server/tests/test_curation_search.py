"""큐레이션 검색 정확도 보정 테스트 (국중도 API 없이)."""

from server import curation_search as cs


def book(title, kdc="", id=None, author="-"):
    return {"id": id or title, "title": title, "author": author, "kdc_code": kdc}


def test_title_match_prefers_titles_containing_keyword():
    assert cs.title_match("식물의 사생활", "식물") > cs.title_match("멸종 생물", "식물") == 0
    assert cs.title_match("반려 식물 키우기", "반려 식물") > cs.title_match("식물도감", "반려 식물")


def test_ranking_puts_title_matches_first_and_keeps_api_order_otherwise():
    merged = cs.merge_results(
        [book("식물의 사생활", "480"), book("우리 동네 식물 도감", "480")],
        [book("멸종 생물", "490"), book("식물의 사생활", "480"), book("숲의 시간", "480")],
    )
    ranked = cs.rank_results(merged, "식물", "4")
    titles = [b["title"] for b in ranked]
    assert titles[:2] == ["식물의 사생활", "우리 동네 식물 도감"]
    assert titles.count("식물의 사생활") == 1          # 중복 제거
    assert all(not k.startswith("_") for b in ranked for k in b)


def test_kdc_is_voted_from_matching_books():
    items = cs.merge_results([], [
        book("식물학 개론", "480"), book("식물 이야기", "481.2"), book("정원 식물 가꾸기", "525"),
        book("소설 식물", "813"),
    ])
    assert cs.vote_kdc(items, "식물") == "4"


def test_kdc_vote_gives_up_when_results_are_scattered():
    items = cs.merge_results([], [book("가", "100"), book("나", "300"), book("다", "800")])
    assert cs.vote_kdc(items, "없는키워드") is None


def test_kdc_digit():
    assert cs.kdc_digit("480.1") == "4" and cs.kdc_digit("") is None and cs.kdc_digit("K") is None

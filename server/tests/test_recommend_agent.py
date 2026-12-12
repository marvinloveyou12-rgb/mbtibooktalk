"""맞춤 추천 Agent 테스트 — 가짜 Claude 클라이언트, API 키·네트워크 불필요."""

import asyncio
import json
from types import SimpleNamespace as NS

import pytest

from server.recommend_agent import RecommendAgent, default_recommendation, load_curated

from .test_librarian_agent import FakeClient, text, tool_use

CURATED = {
    "INFP": {"name": "중재자", "desc": "이상주의자", "books": [
        {"title": "우리가 빛의 속도로 갈 수 없다면", "author": "김초엽", "year": 2019,
         "isbn": "9791190090018", "reason": "SF 감성"},
    ]},
}
COMMUNITY = {"INFP": [
    {"title": "작별하지 않는다", "author": "한강", "isbn": "111", "review": "위로가 됐어요", "hearts": 5},
    {"title": "하트 적은 책", "author": "누군가", "isbn": "222", "review": "", "hearts": 0},
]}


def answer(books, summary="요약"):
    return NS(stop_reason="end_turn", content=[text(json.dumps({"summary": summary, "books": books},
                                                               ensure_ascii=False))])


def book(title, source="community", **kw):
    return {"title": title, "author": kw.get("author", ""), "isbn": kw.get("isbn", ""),
            "reason": "이유", "fit": "Fi 주기능", "source": source}


def make_agent(responses, **kw):
    client = FakeClient(responses)
    agent = RecommendAgent(
        client=client,
        community_recs=lambda t: COMMUNITY.get(t, []),
        loan_search=lambda k: [],
        curated=CURATED,
        skill_text="규칙",
        **kw,
    )
    return agent, client


def test_recommends_only_books_seen_in_tool_results():
    agent, client = make_agent([
        NS(stop_reason="tool_use", content=[
            tool_use("t1", "get_community_recs", mbti="INFP"),
            tool_use("t2", "get_curated_books", mbti="INFP"),
        ]),
        answer([book("작별하지 않는다"), book("지어낸 책"), book("우리가 빛의 속도로 갈 수 없다면", "curated")]),
    ])
    out = asyncio.run(agent.run("INFP", "위로가 되는 책"))

    assert [b["title"] for b in out["books"]] == ["작별하지 않는다", "우리가 빛의 속도로 갈 수 없다면"]
    assert out["dropped"] == 1                       # 도구 결과에 없던 책은 버린다
    assert out["books"][0]["isbn"] == "111"          # 빠진 ISBN은 도구 결과로 채운다
    assert out["used_claude"] is True
    assert [s["tool"] for s in out["agent_steps"]] == ["get_community_recs", "get_curated_books"]

    # 두 도구 결과가 한 메시지로 돌아가고, 하트 많은 순으로 정렬된다
    results = client.calls[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["t1", "t2"]
    assert results[0]["content"].index("작별하지 않는다") < results[0]["content"].index("하트 적은 책")


def test_requests_structured_json_output():
    agent, client = make_agent([answer([])])
    with pytest.raises(RuntimeError):                # 검증된 책이 하나도 없으면 실패 → 기본 큐레이션
        asyncio.run(agent.run("INFP", ""))
    fmt = client.calls[0]["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    assert "books" in fmt["schema"]["required"]


def test_user_request_and_type_reach_the_model():
    agent, client = make_agent([answer([])])
    with pytest.raises(RuntimeError):
        asyncio.run(agent.run("INFP", "출퇴근길 짧은 소설"))
    msg = client.calls[0]["messages"][0]["content"]
    assert "INFP" in msg and "중재자" in msg and "출퇴근길 짧은 소설" in msg


def test_invalid_mbti_in_tool_call_is_an_error_result():
    agent, client = make_agent([
        NS(stop_reason="tool_use", content=[tool_use("t1", "get_community_recs", mbti="ABCD")]),
        answer([book("작별하지 않는다")]),
    ])
    with pytest.raises(RuntimeError):                # 책을 본 적이 없으므로 검증 실패
        asyncio.run(agent.run("INFP", ""))
    assert client.calls[1]["messages"][-1]["content"][0]["is_error"] is True


def test_duplicate_titles_are_kept_once_and_capped_at_five():
    many = [{"title": f"책{i}", "author": "a", "isbn": str(i), "hearts": i} for i in range(8)]
    client = FakeClient([
        NS(stop_reason="tool_use", content=[tool_use("t1", "get_community_recs", mbti="INFP")]),
        answer([book("책1"), book("책 1")] + [book(f"책{i}") for i in range(2, 8)]),
    ])
    agent = RecommendAgent(client=client, community_recs=lambda t: many, loan_search=lambda k: [],
                           curated=CURATED, skill_text="")
    out = asyncio.run(agent.run("INFP", ""))
    titles = [b["title"] for b in out["books"]]
    assert titles == ["책1", "책2", "책3", "책4", "책5"]


def test_default_recommendation_uses_curated_list():
    out = default_recommendation("INFP", CURATED)
    assert out["used_claude"] is False
    assert out["books"][0]["title"] == "우리가 빛의 속도로 갈 수 없다면"


def test_curated_data_js_has_all_16_types():
    data = load_curated()
    assert len(data) == 16
    assert all(len(v["books"]) >= 3 for v in data.values())


def test_curated_books_cover_four_age_groups_in_order():
    """유형마다 초등 저학년·초등 고학년·중고등·성인 한 권씩, 그 순서로."""
    for mbti, v in load_curated().items():
        assert [b["age"] for b in v["books"]] == ["초등 저학년", "초등 고학년", "중고등", "성인"], mbti
        assert all(len(b["isbn"]) == 13 and b["isbn"].isdigit() for b in v["books"]), mbti

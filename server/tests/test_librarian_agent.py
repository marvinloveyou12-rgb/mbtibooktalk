"""AI 사서 Agent 루프 테스트 — 가짜 Claude 클라이언트로 실행하므로 API 키·네트워크가 필요 없다.

실행: python -m pytest server/tests -q
"""

import asyncio
from types import SimpleNamespace as NS

import pytest

from server.librarian_agent import LibrarianAgent, load_skill


def text(t):
    return NS(type="text", text=t)


def tool_use(id_, name, **inp):
    return NS(type="tool_use", id=id_, name=name, input=inp)


class FakeClient:
    """미리 정한 응답을 차례로 돌려주고, 받은 요청을 기록한다."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.beta = NS(messages=NS(create=self._create))

    async def _create(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.responses.pop(0)


QA = [
    {"rec_key": "A1", "question": "번아웃 책 추천", "answer": "『번아웃 회복』을 권합니다.",
     "answer_lib": "국립중앙도서관", "answer_date": "2024-01-02",
     "combined_score": 0.03, "norm_score": 0.9, "margin": 0.2},
    {"rec_key": "A2", "question": "휴식 관련 책", "answer": "휴식 관련 도서 안내",
     "combined_score": 0.01, "norm_score": 0.0},
]


def make_agent(responses, qa=QA, loans=None, **kw):
    client = FakeClient(responses)
    agent = LibrarianAgent(
        client=client,
        qa_search=lambda q, k: qa,
        loan_search=lambda k: loans or [],
        skill_text="규칙",
        **kw,
    )
    return agent, client


def test_agent_searches_then_answers_with_citations():
    agent, client = make_agent([
        NS(stop_reason="tool_use", content=[tool_use("t1", "search_qa_db", query="번아웃")]),
        NS(stop_reason="end_turn", content=[text("『번아웃 회복』을 추천합니다 [1]. 없는 번호 [9].")]),
    ])
    out = asyncio.run(agent.run("번아웃일 때 읽을 책"))

    assert out["used_claude"] is True
    assert out["response_mode"] == "agent"
    assert out["cited_indices"] == [1]          # 존재하지 않는 [9]는 버린다
    assert [s["rec_key"] for s in out["sources"]] == ["A1", "A2"]
    assert out["response_tier"] == "high"
    assert out["agent_steps"][0]["tool"] == "search_qa_db"
    assert out["agent_steps"][0]["result_count"] == 2

    # 도구 결과가 tool_use id와 짝지어 돌아가고, 출처 번호가 붙어 있다
    tool_msg = client.calls[1]["messages"][-1]
    assert tool_msg["role"] == "user"
    assert tool_msg["content"][0]["tool_use_id"] == "t1"
    assert "[1] 질문: 번아웃 책 추천" in tool_msg["content"][0]["content"]


def test_source_numbers_stay_stable_across_repeated_searches():
    agent, _ = make_agent([
        NS(stop_reason="tool_use", content=[tool_use("t1", "search_qa_db", query="a")]),
        NS(stop_reason="tool_use", content=[tool_use("t2", "search_qa_db", query="b")]),
        NS(stop_reason="end_turn", content=[text("답 [2]")]),
    ])
    out = asyncio.run(agent.run("질문"))
    assert len(out["sources"]) == 2              # 같은 rec_key는 한 번만
    assert out["cited_indices"] == [2]


def test_last_turn_disables_tools():
    agent, client = make_agent([
        NS(stop_reason="tool_use", content=[tool_use("t1", "search_qa_db", query="a")]),
        NS(stop_reason="end_turn", content=[text("최종 답")]),
    ], max_turns=2)
    asyncio.run(agent.run("질문"))
    assert client.calls[0]["tool_choice"] == {"type": "auto"}
    assert client.calls[1]["tool_choice"] == {"type": "none"}


def test_tool_failure_is_reported_to_model_not_raised():
    def boom(q, k):
        raise ValueError("db down")

    client = FakeClient([
        NS(stop_reason="tool_use", content=[tool_use("t1", "search_qa_db", query="a")]),
        NS(stop_reason="end_turn", content=[text("자료를 찾지 못했습니다.")]),
    ])
    agent = LibrarianAgent(client=client, qa_search=boom, loan_search=lambda k: [], skill_text="")
    out = asyncio.run(agent.run("질문"))
    result = client.calls[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True
    assert out["agent_steps"][0]["error"] is True
    assert out["response_tier"] == "low"


def test_loan_stats_tool_counts_books():
    loans = [{"title": "책A", "authors": "저자", "loan_count": 10}]
    agent, client = make_agent([
        NS(stop_reason="tool_use", content=[tool_use("t1", "search_loan_stats", keyword="우주")]),
        NS(stop_reason="end_turn", content=[text("『책A』를 권합니다.")]),
    ], loans=loans)
    out = asyncio.run(agent.run("우주 책"))
    assert out["data4lib_count"] == 1
    assert "『책A』" in client.calls[1]["messages"][-1]["content"][0]["content"]


def test_refusal_raises_so_caller_can_fall_back():
    agent, _ = make_agent([NS(stop_reason="refusal", content=[])])
    with pytest.raises(RuntimeError):
        asyncio.run(agent.run("질문"))


def test_skill_file_loads_without_frontmatter():
    body = load_skill()
    assert not body.startswith("---")
    assert "『』" in body

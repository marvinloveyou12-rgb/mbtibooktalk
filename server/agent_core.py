"""Agent 공통 부품 — 도구 정의 헬퍼, Skill 로더, Claude 도구 호출 루프.

AI 사서(librarian_agent)와 맞춤 추천(recommend_agent)이 함께 쓴다.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

MODEL = os.getenv("AGENT_MODEL", "claude-opus-5-5")
SKILLS_DIR = Path(__file__).parent / "skills"


def api_key_present() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY"))


def load_skill(name: str) -> str:
    """skills/<name>/SKILL.md에서 frontmatter를 떼고 본문만 돌려준다."""
    text = (SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            text = text[end + 4:]
    return text.strip()


def tool(name: str, description: str, props: dict, required: list[str]) -> dict:
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": props,
            "required": required,
            "additionalProperties": False,
        },
    }


def make_client():
    import anthropic
    return anthropic.AsyncAnthropic()


# execute(name, input) -> (결과 텍스트, 결과 건수, 오류 여부)
Executor = Callable[[str, dict], Awaitable[tuple[str, int, bool]]]


async def run_tool_loop(
    client: Any,
    *,
    model: str,
    effort: str,
    system: str,
    tools: list[dict],
    user_content: str,
    execute: Executor,
    max_turns: int,
    steps: list[dict],
    output_format: Optional[dict] = None,
    usage: Optional[dict] = None,
) -> str:
    """Claude가 도구를 다 쓸 때까지 반복하고 최종 텍스트를 돌려준다.

    - 마지막 차례에는 tool_choice none으로 도구를 끄고 답만 쓰게 한다.
    - 도구 호출 기록은 steps에 쌓는다(화면의 'Agent 작업 과정').
    - 거부(refusal)·횟수 초과는 예외 → 호출한 쪽이 기존 방식으로 대체한다.
    """
    max_turns = max(1, max_turns)
    output_config: dict = {"effort": effort}
    if output_format is not None:
        output_config["format"] = output_format
    messages: list = [{"role": "user", "content": user_content}]

    for turn in range(max_turns):
        final = turn == max_turns - 1
        response = await client.beta.messages.create(
            model=model,
            max_tokens=16000,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            tools=tools,
            tool_choice={"type": "none"} if final else {"type": "auto"},
            thinking={"type": "adaptive"},
            output_config=output_config,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=messages,
        )
        if usage is not None:
            _add_usage(usage, response)

        if response.stop_reason == "refusal":
            raise RuntimeError("model refused")
        if response.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": response.content})
            continue

        tool_uses = [b for b in response.content if b.type == "tool_use"]
        if response.stop_reason != "tool_use" or not tool_uses:
            return "".join(b.text for b in response.content if b.type == "text").strip()

        messages.append({"role": "assistant", "content": response.content})
        outputs = await asyncio.gather(*[
            execute(b.name, b.input if isinstance(b.input, dict) else {}) for b in tool_uses
        ])
        results = []
        for block, (text, count, is_error) in zip(tool_uses, outputs):
            steps.append({"tool": block.name, "input": block.input,
                          "result_count": count, "error": is_error})
            results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": text,
                **({"is_error": True} if is_error else {}),
            })
        messages.append({"role": "user", "content": results})
    raise RuntimeError("agent did not finish within max turns")


def new_usage() -> dict:
    return {"calls": 0, "input": 0, "cache_read": 0, "output": 0}


def _add_usage(usage: dict, response: Any) -> None:
    u = getattr(response, "usage", None)
    usage["calls"] += 1
    if u is None:
        return
    usage["input"] += (getattr(u, "input_tokens", 0) or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0)
    usage["cache_read"] += getattr(u, "cache_read_input_tokens", 0) or 0
    usage["output"] += getattr(u, "output_tokens", 0) or 0


def log_run(tag: str, status: str, seconds: float, *, model: str = "", steps: Optional[list] = None,
            usage: Optional[dict] = None, extra: str = "", error: str = "") -> str:
    """Agent 실행 결과를 Space 로그에 한 줄로 남긴다. 질문 내용 같은 개인 정보는 남기지 않는다.

    예) [agent] librarian ok 12.4s model=claude-opus-5-5 calls=3 tools=search_qa_db,search_loan_stats tokens(in/cache/out)=5120/3800/640 tier=high
    """
    parts = [f"[agent] {tag} {status} {seconds:.1f}s"]
    if model:
        parts.append(f"model={model}")
    if usage:
        parts.append(f"calls={usage.get('calls', 0)}")
    if steps is not None:
        names = ",".join(s.get("tool", "?") + ("(오류)" if s.get("error") else "") for s in steps)
        parts.append(f"tools={names or '-'}")
    if usage:
        parts.append(f"tokens(in/cache/out)={usage.get('input', 0)}/{usage.get('cache_read', 0)}/{usage.get('output', 0)}")
    if extra:
        parts.append(extra)
    if error:
        parts.append(f"error={error}")
    line = " ".join(parts)
    print(line, flush=True)
    return line


async def safe_execute(name: str, handlers: dict[str, Callable[[], Awaitable[tuple[str, int]]]],
                       tag: str) -> tuple[str, int, bool]:
    """도구 하나가 실패해도 Agent는 계속 가도록 오류를 결과 텍스트로 바꾼다."""
    if name not in handlers:
        return f"알 수 없는 도구: {name}", 0, True
    try:
        text, count = await handlers[name]()
        return text, count, False
    except Exception as e:
        print(f"[{tag}] {name} 실패: {e}")
        return f"도구 실행 중 오류가 났습니다: {type(e).__name__}", 0, True


async def run_blocking(fn, *args):
    return await asyncio.get_running_loop().run_in_executor(None, fn, *args)


def summarize_input(value: Any) -> str:
    """화면 표시용으로 도구 입력을 짧은 문자열로 만든다."""
    import json
    if isinstance(value, dict) and len(value) == 1:
        return str(next(iter(value.values())))[:60]
    return json.dumps(value, ensure_ascii=False)[:60]

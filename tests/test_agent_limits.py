"""Run limits and the final answer they lead to."""
from __future__ import annotations

import asyncio
import logging

import pytest
from pydantic import ValidationError

from agentflow.agent import runtime
from agentflow.agent.runtime import AgentExecutor
from agentflow.config.schemas import AgentConfig
from agentflow.events import LOOP_LIMIT_REACHED, EventBus
from agentflow.providers.mock import MockLLMProvider
from agentflow.tools.registry import ToolRegistry
from agentflow.types import AgentResponse, Message, Role, ToolCall, ToolResult

FINAL_REQUEST = (
    "You have reached the limit for this run. Do not call any more tools. Answer now using the "
    "results so far, and say what is incomplete."
)


class LLM:
    """Asks for a tool until told to stop, then gives `final`."""

    def __init__(self, final=None, usage=None, on_call=None):
        self.final = final or AgentResponse(text="Best answer")
        self.usage = usage if usage is not None else {"input_tokens": 10, "output_tokens": 5}
        self.on_call = on_call
        self.calls = []

    async def chat(self, messages, **kwargs):
        self.calls.append({"messages": list(messages), **kwargs})
        if self.on_call:
            self.on_call()
        if messages[-1].content == FINAL_REQUEST:
            if isinstance(self.final, Exception):
                raise self.final
            self.final.usage = self.usage
            return self.final
        call = ToolCall(id=f"c{len(self.calls)}", name="lookup", input={})
        return AgentResponse(text="", tool_calls=[call], stop_reason="tool_use", usage=self.usage)


async def _run(llm, bus=None, **config):
    ran = []

    async def lookup():
        ran.append(1)
        return f"result {len(ran)}"

    tools = ToolRegistry()
    tools.add_tool("lookup", lookup)
    executor = AgentExecutor(AgentConfig(name="a", **config), "sys", llm, tools, event_bus=bus)
    return await executor.run("go"), ran


async def test_round_limit_gives_a_final_answer():
    llm = LLM()
    output, ran = await _run(llm, max_tool_rounds=2)
    assert output.text == "Best answer"
    assert len(ran) == 2
    assert len(llm.calls) == 3
    assert output.metadata["stop_reason"] == "max_tool_rounds"
    assert output.metadata["exhausted_rounds"] is True
    assert output.metadata["rounds"] == 3


async def test_token_limit():
    llm = LLM()
    output, ran = await _run(llm, max_total_tokens=30)
    assert (len(ran), len(llm.calls)) == (2, 3)
    assert output.text == "Best answer"
    assert output.metadata["stop_reason"] == "max_total_tokens"
    assert not output.metadata.get("exhausted_rounds")


async def test_time_limit(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(runtime, "_now", lambda: clock[0])
    llm = LLM(on_call=lambda: clock.__setitem__(0, clock[0] + 10))
    output, ran = await _run(llm, max_seconds=15)
    assert (len(ran), len(llm.calls)) == (2, 3)
    assert output.metadata["stop_reason"] == "max_seconds"


async def test_final_request_keeps_the_same_system_and_tools():
    llm = LLM()
    await _run(llm, max_tool_rounds=1)
    first, last = llm.calls[0], llm.calls[-1]
    assert last["system"] == first["system"]
    assert last["tools"] == first["tools"]
    assert last["messages"][-1].role == Role.USER
    assert last["messages"][-2].role == Role.TOOL_RESULT


@pytest.mark.parametrize("final", [
    RuntimeError("down"),
    AgentResponse(text="  "),
    AgentResponse(
        text="", tool_calls=[ToolCall(id="x", name="lookup", input={})], stop_reason="tool_use"
    ),
])
async def test_falls_back_to_raw_results_without_running_more_tools(final):
    output, ran = await _run(LLM(final=final), max_tool_rounds=2)
    assert output.text == "result 1\n\nresult 2"
    assert len(ran) == 2


async def test_zero_rounds_answers_without_running_tools():
    output, ran = await _run(LLM(), max_tool_rounds=0)
    assert output.text == "Best answer"
    assert ran == []


async def test_total_usage_counts_every_call_and_thinking():
    usage = {"input_tokens": 10, "output_tokens": None, "thinking_tokens": 4}
    output, _ = await _run(LLM(usage=usage), max_tool_rounds=1)
    assert output.metadata["total_usage"] == {
        "input_tokens": 20, "output_tokens": 0, "thinking_tokens": 8,
    }
    assert output.metadata["usage"] == usage


async def test_missing_usage_warns_once_when_a_token_limit_is_set(caplog):
    with caplog.at_level(logging.WARNING, logger="agentflow.agent"):
        await _run(LLM(usage={}), max_total_tokens=5, max_tool_rounds=3)
    assert len([r for r in caplog.records if "max_total_tokens" in r.getMessage()]) == 1


async def test_limit_event():
    seen = []

    class Handler:
        async def on_event(self, event_type, data):
            seen.append(data)

    bus = EventBus()
    bus.on(LOOP_LIMIT_REACHED, Handler())
    await _run(LLM(), bus, max_tool_rounds=2)
    assert seen == [
        {"agent": "a", "node": None, "session_id": None, "limit": "max_tool_rounds", "rounds": 2}
    ]


@pytest.mark.parametrize("field", ["max_total_tokens", "max_seconds"])
def test_limits_must_be_positive(field):
    with pytest.raises(ValidationError):
        AgentConfig(name="a", **{field: 0})


async def test_fallback_leaves_out_results_from_earlier_turns():
    async def lookup():
        return "new result"

    tools = ToolRegistry()
    tools.add_tool("lookup", lookup)
    history = [Message(
        role=Role.TOOL_RESULT, content="",
        tool_results=[ToolResult(tool_call_id="old", content="old result")],
    )]
    llm = LLM(final=RuntimeError("down"))
    executor = AgentExecutor(AgentConfig(name="a", max_tool_rounds=1), "sys", llm, tools)
    assert (await executor.run("go", history=history)).text == "new result"


async def test_cached_tokens_count_toward_the_limit():
    usage = {"input_tokens": 1, "output_tokens": 1, "cache_read_input_tokens": 900}
    output, ran = await _run(LLM(usage=usage), max_total_tokens=1000)
    assert len(ran) == 2
    assert output.metadata["total_usage"]["cache_read_input_tokens"] == 2700


async def test_unusable_usage_also_warns(caplog):
    with caplog.at_level(logging.WARNING, logger="agentflow.agent"):
        await _run(LLM(usage={"input_tokens": None, "tokens": 9}), max_total_tokens=5, max_tool_rounds=2)
    assert "max_total_tokens has no effect" in caplog.text


# ── Waiting for approval ─────────────────────────────────────────────────────


@pytest.mark.parametrize("parallel", [False, True])
@pytest.mark.parametrize("slow, stopped", [("approval", False), ("tool", True)])
async def test_only_waiting_for_approval_is_left_out_of_max_seconds(slow, stopped, parallel):
    async def lookup():
        await asyncio.sleep(0.3 if slow == "tool" else 0)
        return "found"

    async def approve(request):
        await asyncio.sleep(0.3 if slow == "approval" else 0)
        return True

    tools = ToolRegistry()
    tools.add_tool("lookup", lookup)
    call = ToolCall(id="c", name="lookup", input={})
    llm = MockLLMProvider([
        AgentResponse(text="", tool_calls=[call], stop_reason="tool_use"),
        AgentResponse(text="done"),
    ])
    config = AgentConfig(
        name="a", max_seconds=0.2, require_approval=["lookup"], parallel_tool_calls=parallel
    )
    output = await AgentExecutor(config, "s", llm, tools, approve_tool=approve).run("go")
    assert (output.metadata["stop_reason"] == "max_seconds") is stopped

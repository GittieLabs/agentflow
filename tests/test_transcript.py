"""Saving a conversation and continuing it later."""
from __future__ import annotations

import json

import pytest

from agentflow import messages_from_json, messages_to_json
from agentflow.agent.runtime import AgentExecutor
from agentflow.config.schemas import AgentConfig
from agentflow.providers.mock import MockLLMProvider
from agentflow.tools.registry import ToolRegistry
from agentflow.types import AgentResponse, Message, Role, ToolCall, ToolResult

CALL = ToolCall(id="c1", name="lookup", input={"q": "x"})
REPLAY = {"provider": "p", "model": "m", "content": ["opaque"]}


async def _run(responses, history=None, message="hi", **config):
    async def lookup(q):
        return "found"

    tools = ToolRegistry()
    tools.add_tool("lookup", lookup)
    llm = MockLLMProvider(responses)
    executor = AgentExecutor(AgentConfig(name="a", **config), "p", llm, tools)
    return await executor.run(message, history=history), llm


def _tool_turn():
    return AgentResponse(text="", tool_calls=[CALL], stop_reason="tool_use", replay=REPLAY, raw=object())


async def test_result_includes_the_whole_conversation():
    output, _ = await _run([_tool_turn(), AgentResponse(text="done", replay=REPLAY)])
    messages = output.metadata["messages"]
    assert [m.role for m in messages] == [Role.USER, Role.ASSISTANT, Role.TOOL_RESULT, Role.ASSISTANT]
    assert messages[-1].content == "done"
    assert messages[-1].metadata["replay"] == REPLAY


def test_round_trip():
    messages = [
        Message(role=Role.USER, content="héllo"),
        Message(
            role=Role.ASSISTANT, content="",
            tool_calls=[CALL, ToolCall(id="c2", name="lookup", input={}, error="bad")],
            metadata={"replay": REPLAY, "_raw_response": object()},
        ),
        Message(
            role=Role.TOOL_RESULT, content="",
            tool_results=[ToolResult(tool_call_id="c1", content="no", is_error=True, name="lookup")],
        ),
    ]
    text = messages_to_json(messages)
    restored = messages_from_json(text)
    assert json.loads(text)["version"] == 1
    assert restored[1].metadata == {"replay": REPLAY}
    messages[1].metadata.pop("_raw_response")
    assert restored == messages


@pytest.mark.parametrize("text", ['{"version": 2, "messages": []}', "[]", '{"messages": []}'])
def test_unknown_versions_are_refused(text):
    with pytest.raises(ValueError, match="version"):
        messages_from_json(text)


async def test_resuming_sends_the_whole_conversation_and_keeps_the_callers_list():
    first, _ = await _run([_tool_turn(), AgentResponse(text="done")])
    history = messages_from_json(messages_to_json(first.metadata["messages"]))
    second, llm = await _run([AgentResponse(text="again")], history=history, message="more")
    assert [m.content for m in second.metadata["messages"]] == ["hi", "", "", "done", "more", "again"]
    assert llm.calls[0]["messages"][:4] == history
    assert len(history) == 4


@pytest.mark.parametrize("stop_reason", ["max_tokens", "end_turn"])
async def test_calls_that_never_ran_are_left_out(stop_reason):
    response = AgentResponse(text="part", tool_calls=[CALL], stop_reason=stop_reason, replay=REPLAY)
    output, _ = await _run([response])
    last = output.metadata["messages"][-1]
    assert (last.content, last.tool_calls, last.metadata) == ("part", [], {})


async def test_cut_off_text_is_saved_without_replay():
    output, _ = await _run([AgentResponse(text="part", stop_reason="max_tokens", replay=REPLAY)])
    assert output.metadata["messages"][-1].metadata == {}


async def test_empty_answer_is_left_out():
    output, _ = await _run([AgentResponse(text="", stop_reason="max_tokens", replay=REPLAY)])
    assert [m.role for m in output.metadata["messages"]] == [Role.USER]


async def test_a_limited_run_ends_with_the_answer_the_caller_got():
    output, _ = await _run([_tool_turn(), AgentResponse(text="")], max_tool_rounds=1)
    assert output.text == "found"
    assert output.metadata["messages"][-1] == Message(role=Role.ASSISTANT, content="found")

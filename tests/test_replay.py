"""Providers get back exactly what they need to continue a tool loop."""
from __future__ import annotations

import json
from types import SimpleNamespace as NS
from unittest.mock import patch

from agentflow.agent.runtime import AgentExecutor
from agentflow.config.schemas import AgentConfig
from agentflow.providers._replay import CONTINUES_TURN
from agentflow.providers.anthropic import AnthropicProvider
from agentflow.providers.google_genai import GoogleGenAIProvider
from agentflow.providers.mock import MockLLMProvider
from agentflow.tools.registry import ToolRegistry
from agentflow.types import AgentResponse, Message, Role, ToolCall, ToolResult


class Obj(NS):
    """An SDK-like object: attribute access plus model_dump."""

    def model_dump(self, mode="python", exclude_none=False, by_alias=False):
        def convert(value):
            if isinstance(value, Obj):
                return value.model_dump(mode=mode, exclude_none=exclude_none)
            if isinstance(value, list):
                return [convert(v) for v in value]
            if isinstance(value, bytes):
                return "AP8="
            return value

        return {
            k: convert(v) for k, v in vars(self).items() if not (exclude_none and v is None)
        }


THINKING = {"type": "thinking", "thinking": "", "signature": "sig"}
REDACTED = {"type": "redacted_thinking", "data": "secret"}
TOOL_USE = {"type": "tool_use", "id": "c1", "name": "lookup", "input": {"q": "x"}}


def _claude(model="claude-a"):
    with patch("agentflow.providers.anthropic.anthropic"):
        return AnthropicProvider(api_key="k", model=model)


def _gemini(model="gemini-a"):
    with (
        patch("agentflow.providers.google_genai.genai"),
        patch("agentflow.providers.google_genai.genai_types"),
    ):
        return GoogleGenAIProvider(api_key="k", model=model)


def _claude_response():
    blocks = [Obj(**THINKING), Obj(**REDACTED), Obj(**TOOL_USE, caller=None)]
    return NS(content=blocks, stop_reason="tool_use", usage=NS(input_tokens=1, output_tokens=1))


def _gemini_response():
    call = Obj(name="lookup", args={"q": "x"}, id=None)
    part = Obj(text=None, thought=None, function_call=call, thought_signature=b"\x00\xff")
    candidate = NS(content=Obj(role="model", parts=[part]), finish_reason="STOP")
    return NS(candidates=[candidate], usage_metadata=None)


def _turn(response, *, later_user=False):
    metadata = json.loads(json.dumps({"replay": response.replay}))
    messages = [
        Message(role=Role.USER, content="hi"),
        Message(
            role=Role.ASSISTANT,
            content=response.text,
            tool_calls=response.tool_calls,
            metadata=metadata,
        ),
        Message(
            role=Role.TOOL_RESULT,
            content="",
            tool_results=[ToolResult(tool_call_id="c1", content="found", name="lookup")],
        ),
    ]
    if later_user:
        messages.append(Message(role=Role.ASSISTANT, content="It is x"))
        messages.append(Message(role=Role.USER, content="and now?"))
    return messages


def test_anthropic_sends_saved_content_unchanged_during_a_tool_loop():
    provider = _claude()
    messages = _turn(provider._from_api_response(_claude_response()))
    assert provider._to_api_messages(messages)[1] == {
        "role": "assistant",
        "content": [THINKING, REDACTED, TOOL_USE],
    }


def test_anthropic_drops_thinking_when_a_new_run_follows_tool_results():
    """A run can end without an answer, so tool results don't mean the turn goes on."""
    provider = _claude()
    messages = _turn(provider._from_api_response(_claude_response()))
    messages.append(Message(role=Role.USER, content="try again"))
    assert provider._to_api_messages(messages)[1]["content"] == [TOOL_USE]


def test_anthropic_skips_blank_text_when_rebuilding():
    messages = [Message(
        role=Role.ASSISTANT, content="\n\n",
        tool_calls=[ToolCall(id="c1", name="lookup", input={"q": "x"})],
    )]
    assert _claude()._to_api_messages(messages)[0]["content"] == [TOOL_USE]


def test_anthropic_reports_cached_tokens():
    response = _claude_response()
    response.usage = NS(input_tokens=1, output_tokens=2, cache_read_input_tokens=30,
                        cache_creation_input_tokens=None)
    assert _claude()._from_api_response(response).usage == {
        "input_tokens": 1, "output_tokens": 2, "cache_read_input_tokens": 30,
    }


def test_anthropic_keeps_thinking_for_the_final_answer_request():
    """The executor's request for a final answer is still the same Claude turn."""
    provider = _claude()
    messages = _turn(provider._from_api_response(_claude_response()))
    messages.append(Message(role=Role.USER, content="Answer now",
                            metadata={CONTINUES_TURN: True}))
    assert provider._to_api_messages(messages)[1]["content"][0] == THINKING


def test_anthropic_leaves_thinking_out_of_earlier_turns():
    provider = _claude()
    messages = _turn(provider._from_api_response(_claude_response()), later_user=True)
    assert provider._to_api_messages(messages)[1]["content"] == [TOOL_USE]


def test_anthropic_ignores_replay_from_another_model():
    messages = _turn(_claude("claude-b")._from_api_response(_claude_response()))
    assert _claude()._to_api_messages(messages)[1]["content"] == [TOOL_USE]


def test_gemini_saved_content_survives_json():
    provider = _gemini()
    contents = provider._to_api_contents(_turn(provider._from_api_response(_gemini_response())))
    assert contents[1] == {
        "role": "model",
        "parts": [{
            "function_call": {"name": "lookup", "args": {"q": "x"}},
            "thought_signature": "AP8=",
        }],
    }


def test_gemini_ignores_replay_from_another_model_even_with_a_raw_response():
    response = _gemini("gemini-b")._from_api_response(_gemini_response())
    messages = _turn(response)
    messages[1].metadata["_raw_response"] = _gemini_response()
    part = _gemini()._to_api_contents(messages)[1]["parts"][0]
    assert part == {"function_call": {"name": "lookup", "args": {"q": "x"}}}


def test_gemini_ignores_replay_from_another_provider():
    messages = _turn(_claude("same")._from_api_response(_claude_response()))
    part = _gemini("same")._to_api_contents(messages)[1]["parts"][0]
    assert part == {"function_call": {"name": "lookup", "args": {"q": "x"}}}


def test_gemini_names_the_tool_not_the_call_id():
    messages = [Message(
        role=Role.TOOL_RESULT, content="",
        tool_results=[ToolResult(tool_call_id="call_9", content="found", name="lookup")],
    )]
    part = _gemini()._to_api_contents(messages)[0]["parts"][0]
    assert part["function_response"]["name"] == "lookup"


def _gemini_ids(*ids):
    parts = [
        Obj(text=None, thought=None, function_call=Obj(name="lookup", args={}, id=i)) for i in ids
    ]
    candidate = NS(content=Obj(role="model", parts=parts), finish_reason="STOP")
    return NS(candidates=[candidate], usage_metadata=None)


def test_gemini_returns_the_call_id_with_its_result():
    provider = _gemini()
    messages = _turn(provider._from_api_response(_gemini_ids("c1")))
    part = provider._to_api_contents(messages)[2]["parts"][0]
    assert part["function_response"] == {
        "id": "c1", "name": "lookup", "response": {"result": "found"},
    }


def test_gemini_calls_without_an_id_get_a_unique_one():
    calls = _gemini()._from_api_response(_gemini_ids(None, None)).tool_calls
    assert calls[0].id != calls[1].id
    assert all(isinstance(call.id, str) and call.id for call in calls)


def test_gemini_finds_the_tool_name_when_a_result_lacks_it():
    """Results built by applications may only have the call ID."""
    messages = [
        Message(role=Role.ASSISTANT, content="",
                tool_calls=[ToolCall(id="call_9", name="lookup", input={})]),
        Message(role=Role.TOOL_RESULT, content="",
                tool_results=[ToolResult(tool_call_id="call_9", content="found")]),
    ]
    part = _gemini()._to_api_contents(messages)[1]["parts"][0]
    assert part["function_response"]["name"] == "lookup"


async def _loop(replay):
    async def lookup(q):
        return "found"

    tools = ToolRegistry()
    tools.add_tool("lookup", lookup)
    call = ToolCall(id="c1", name="lookup", input={"q": "x"})
    llm = MockLLMProvider([
        AgentResponse(text="", tool_calls=[call], stop_reason="tool_use", replay=replay),
        AgentResponse(text="done"),
    ])
    output = await AgentExecutor(AgentConfig(name="a"), "p", llm, tools).run("hi")
    return output, llm.calls[1]["messages"]


async def test_executor_carries_replay_and_tool_name():
    replay = {"provider": "p", "model": "m", "content": [1]}
    output, messages = await _loop(replay)
    assert output.text == "done"
    assert messages[1].metadata["replay"] == replay
    assert messages[2].tool_results[0].name == "lookup"


async def test_provider_without_replay_still_completes_a_loop():
    output, messages = await _loop(None)
    assert output.text == "done"
    assert "replay" not in messages[1].metadata

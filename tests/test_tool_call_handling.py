"""How provider stop labels and malformed arguments affect tool execution."""
from __future__ import annotations

from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from agentflow.agent.runtime import AgentExecutor
from agentflow.config.schemas import AgentConfig
from agentflow.providers.anthropic import AnthropicProvider
from agentflow.providers.google_genai import GoogleGenAIProvider
from agentflow.providers.mock import MockLLMProvider
from agentflow.providers.openai_compat import OpenAICompatProvider
from agentflow.tools.registry import ToolRegistry
from agentflow.types import AgentResponse, ToolCall


def _openai_response(finish_reason: str, arguments="{}", *, calls: bool = True):
    tool_calls = [NS(id="c1", function=NS(name="lookup", arguments=arguments))] if calls else None
    message = NS(content="", tool_calls=tool_calls)
    return NS(choices=[NS(finish_reason=finish_reason, message=message)], usage=None)


def _openai():
    with patch("agentflow.providers.openai_compat.openai"):
        return OpenAICompatProvider(api_key="k")


@pytest.mark.parametrize(
    ("finish_reason", "expected"),
    [
        ("tool_calls", "tool_use"),
        ("stop", "tool_use"),
        ("length", "max_tokens"),
        ("content_filter", "end_turn"),
    ],
)
def test_openai_compat_stop_reason_with_tool_calls(finish_reason, expected):
    result = _openai()._from_api_response(_openai_response(finish_reason))
    assert result.stop_reason == expected


def test_openai_compat_truncated_text():
    result = _openai()._from_api_response(_openai_response("length", calls=False))
    assert result.stop_reason == "max_tokens"


@pytest.mark.parametrize("arguments", ["", None, "null", "{}"])
def test_openai_compat_no_arguments_is_valid(arguments):
    call = _openai()._from_api_response(_openai_response("stop", arguments)).tool_calls[0]
    assert call.input == {}
    assert call.error is None


@pytest.mark.parametrize("arguments", ['{"q": "unfin', "[1, 2]", '"text"'])
def test_openai_compat_malformed_arguments_are_flagged(arguments):
    call = _openai()._from_api_response(_openai_response("tool_calls", arguments)).tool_calls[0]
    assert call.input == {}
    assert "arguments" in call.error


@pytest.mark.parametrize(
    ("vendor", "expected"),
    [
        ("tool_use", "tool_use"),
        ("max_tokens", "max_tokens"),
        ("model_context_window_exceeded", "max_tokens"),
        ("refusal", "end_turn"),
    ],
)
def test_anthropic_stop_reason(vendor, expected):
    with patch("agentflow.providers.anthropic.anthropic"):
        provider = AnthropicProvider(api_key="k")
    block = NS(type="tool_use", id="c1", name="lookup", input={})
    response = NS(content=[block], stop_reason=vendor, usage=NS(input_tokens=1, output_tokens=1))
    assert provider._from_api_response(response).stop_reason == expected


@pytest.mark.parametrize(
    ("finish_reason", "expected"),
    [(NS(name="STOP"), "tool_use"), (NS(name="MAX_TOKENS"), "max_tokens"), ("MAX_TOKENS", "max_tokens")],
)
def test_gemini_stop_reason(finish_reason, expected):
    with (
        patch("agentflow.providers.google_genai.genai"),
        patch("agentflow.providers.google_genai.genai_types"),
    ):
        provider = GoogleGenAIProvider(api_key="k")
    part = NS(thought=False, text=None, function_call=NS(name="lookup", args={}))
    candidate = NS(content=NS(parts=[part]), finish_reason=finish_reason)
    result = provider._from_api_response(NS(candidates=[candidate], usage_metadata=None))
    assert result.stop_reason == expected


async def _run(first: AgentResponse):
    ran: list[dict] = []

    async def lookup(**kwargs):
        ran.append(kwargs)
        return "found"

    tools = ToolRegistry()
    tools.add_tool("lookup", lookup)
    llm = MockLLMProvider([first, AgentResponse(text="done")])
    output = await AgentExecutor(AgentConfig(name="a"), "p", llm, tools).run("hi")
    return output, ran, llm


async def test_tool_runs_when_server_labels_the_response_stop():
    response = _openai()._from_api_response(_openai_response("stop", '{"q": "x"}'))
    output, ran, _ = await _run(response)
    assert ran == [{"q": "x"}]
    assert output.text == "done"
    assert output.metadata["stop_reason"] == "end_turn"


async def test_tool_does_not_run_from_a_truncated_response():
    response = _openai()._from_api_response(_openai_response("length", '{"q": "x"}'))
    output, ran, llm = await _run(response)
    assert ran == []
    assert len(llm.calls) == 1
    assert output.metadata["stop_reason"] == "max_tokens"


async def test_malformed_call_is_reported_to_the_model_without_running():
    call = ToolCall(id="c1", name="lookup", input={}, error="Invalid tool arguments: bad JSON")
    output, ran, llm = await _run(AgentResponse(text="", tool_calls=[call], stop_reason="tool_use"))
    assert ran == []
    assert output.text == "done"
    assert output.metadata["tool_calls"][0]["is_error"] is True
    result = llm.calls[1]["messages"][-1].tool_results[0]
    assert result.is_error and "Invalid tool arguments" in result.content

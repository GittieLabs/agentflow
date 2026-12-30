"""The same tool-loop scenarios, run through every provider adapter.

Each adapter talks to a scripted stand-in for its vendor's API. The stand-in
checks that every request is one the vendor would accept, so these tests fail
if a conversation is sent back in a broken shape.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from agentflow import messages_from_json, messages_to_json
from agentflow.agent.runtime import AgentExecutor
from agentflow.config.schemas import AgentConfig, WorkflowConfig
from agentflow.providers import (
    AnthropicProvider,
    GoogleGenAIProvider,
    OpenAICompatProvider,
    OpenAIResponsesProvider,
)
from agentflow.tools.registry import ToolRegistry
from agentflow.workflow.executor import WorkflowExecutor
from agentflow.workflow.node import NodeRunner


class Obj(NS):
    def model_dump(self, mode="python", exclude_none=False, by_alias=False):
        def convert(value):
            if isinstance(value, Obj):
                return value.model_dump(mode, exclude_none)
            return [convert(v) for v in value] if isinstance(value, list) else value

        return {k: convert(v) for k, v in vars(self).items() if not (exclude_none and v is None)}


def _check_pairs(calls, results, *, unique=True):
    if unique:
        assert len(set(calls)) == len(calls), "call IDs must be unique"
    assert sorted(calls) == sorted(results), "every tool call needs exactly one result"


class Anthropic:
    target = "agentflow.providers.anthropic"

    def client(self, sdk, create):
        sdk.AsyncAnthropic.return_value = NS(messages=NS(create=create))
        return AnthropicProvider(api_key="k", model="m")

    def reply(self, text, calls):
        blocks = [Obj(type="thinking", thinking="", signature="sig")]
        blocks += [Obj(type="text", text=text)] if text else []
        blocks += [Obj(type="tool_use", id=i, name=n, input=a) for i, n, a in calls]
        return NS(content=blocks, stop_reason="tool_use" if calls else "end_turn",
                  usage=NS(input_tokens=1, output_tokens=1))

    def check(self, request):
        calls, results = [], []
        for message in request["messages"]:
            assert message["content"], "empty content is rejected"
            for block in message["content"] if isinstance(message["content"], list) else []:
                if block["type"] == "tool_use":
                    calls.append(block["id"])
                elif block["type"] == "tool_result":
                    results.append(block["tool_use_id"])
        _check_pairs(calls, results)

    def reasoning(self, request):
        return sum(
            block.get("signature") == "sig"
            for m in request["messages"] if isinstance(m["content"], list) for block in m["content"]
        )


class OpenAICompat:
    target = "agentflow.providers.openai_compat"

    def client(self, sdk, create):
        sdk.AsyncOpenAI.return_value = NS(chat=NS(completions=NS(create=create)))
        return OpenAICompatProvider(api_key="k", model="m")

    def reply(self, text, calls):
        tool_calls = [NS(id=i, function=NS(name=n, arguments=json.dumps(a))) for i, n, a in calls]
        message = NS(content=text or None, tool_calls=tool_calls or None)
        return NS(choices=[NS(finish_reason="stop", message=message)], usage=None)

    def check(self, request):
        calls = [c["id"] for m in request["messages"] for c in m.get("tool_calls", [])]
        _check_pairs(calls, [m["tool_call_id"] for m in request["messages"] if m["role"] == "tool"])

    def reasoning(self, request):
        return 0


class OpenAIResponses:
    target = "agentflow.providers.openai_responses"

    def client(self, sdk, create):
        sdk.AsyncOpenAI.return_value = NS(responses=NS(create=create))
        return OpenAIResponsesProvider(api_key="k", model="m")

    def reply(self, text, calls):
        items = [Obj(type="reasoning", id="rs", summary=[], encrypted_content="enc")]
        if text:
            part = Obj(type="output_text", text=text)
            items.append(Obj(type="message", role="assistant", content=[part]))
        items += [
            Obj(type="function_call", id="fc", call_id=i, name=n, arguments=json.dumps(a),
                status="completed")
            for i, n, a in calls
        ]
        return NS(output=items, status="completed", incomplete_details=None, error=None, usage=None)

    def check(self, request):
        items = request["input"]
        _check_pairs(
            [i["call_id"] for i in items if i.get("type") == "function_call"],
            [i["call_id"] for i in items if i.get("type") == "function_call_output"],
        )

    def reasoning(self, request):
        return sum(i.get("type") == "reasoning" for i in request["input"])


class Gemini:
    target = "agentflow.providers.google_genai"

    def client(self, sdk, create):
        sdk.Client.return_value = NS(aio=NS(models=NS(generate_content=create)))
        return GoogleGenAIProvider(api_key="k", model="m")

    def reply(self, text, calls):
        parts = [Obj(text=text, function_call=None, thought_signature="sig")] if text else []
        parts += [
            Obj(text=None, function_call=Obj(name=n, args=a), thought_signature="sig")
            for _, n, a in calls
        ]
        return NS(candidates=[NS(content=Obj(role="model", parts=parts), finish_reason="STOP")],
                  usage_metadata=None)

    def check(self, request):
        parts = [p for c in request["contents"] for p in c["parts"]]
        assert parts and all(c["parts"] for c in request["contents"]), "empty content is rejected"
        _check_pairs(
            [p["function_call"]["name"] for p in parts if "function_call" in p],
            [p["function_response"]["name"] for p in parts if "function_response" in p],
            unique=False,  # Gemini can match by name and order
        )

    def reasoning(self, request):
        return sum("thought_signature" in p for c in request["contents"] for p in c["parts"])


VENDORS = [Anthropic(), OpenAICompat(), OpenAIResponses(), Gemini()]


@pytest.fixture(params=VENDORS, ids=lambda v: type(v).__name__)
def vendor(request):
    return request.param


@contextmanager
def provider_for(vendor, *turns):
    """Yield a provider that replies with each (text, calls) turn, and its requests."""
    script, requests = list(turns), []

    async def create(**request):
        vendor.check(request)
        requests.append(request)
        return vendor.reply(*script.pop(0))

    attribute = {"anthropic": "anthropic", "google_genai": "genai"}.get(
        vendor.target.rsplit(".", 1)[1], "openai"
    )
    with patch(f"{vendor.target}.{attribute}") as sdk:
        sdk.BadRequestError = type("BadRequestError", (Exception,), {})
        if attribute == "genai":
            with patch(f"{vendor.target}.genai_types"):
                yield vendor.client(sdk, create), requests
        else:
            yield vendor.client(sdk, create), requests


def _executor(provider, name="a", **config):
    async def lookup(q):
        if q == "bad":
            raise RuntimeError("lookup broke")
        return f"found {q}"

    tools = ToolRegistry()
    tools.add_tool("lookup", lookup)
    return AgentExecutor(AgentConfig(name=name, **config), "sys", provider, tools)


def call(call_id, q):
    return (call_id, "lookup", {"q": q})


async def test_two_rounds_then_an_answer(vendor):
    with provider_for(vendor, ("", [call("c1", "a")]), ("hmm", [call("c2", "b")]), ("done", [])) as (p, requests):
        output = await _executor(p).run("go")
    assert output.text == "done"
    assert [c["result"] for c in output.metadata["tool_calls"]] == ["found a", "found b"]
    if vendor.reasoning(requests[1]):
        assert vendor.reasoning(requests[2]) > vendor.reasoning(requests[1])


@pytest.mark.parametrize("parallel", [False, True])
async def test_same_tool_twice_in_one_turn(vendor, parallel):
    turn = ("", [call("c1", "a"), call("c2", "b")])
    with provider_for(vendor, turn, ("done", [])) as (p, _):
        output = await _executor(p, parallel_tool_calls=parallel).run("go")
    assert [c["result"] for c in output.metadata["tool_calls"]] == ["found a", "found b"]


async def test_tool_error_reaches_the_model(vendor):
    with provider_for(vendor, ("", [call("c1", "bad")]), ("sorry", [])) as (p, requests):
        output = await _executor(p).run("go")
    assert output.text == "sorry"
    assert "lookup broke" in str(requests[1])


async def test_round_limit(vendor):
    with provider_for(vendor, ("", [call("c1", "a")]), ("so far", [])) as (p, requests):
        output = await _executor(p, max_tool_rounds=1).run("go")
    assert output.text == "so far"
    assert output.metadata["stop_reason"] == "max_tool_rounds"
    if not isinstance(vendor, OpenAICompat):
        assert vendor.reasoning(requests[1]) == 1


async def test_save_reload_and_resume(vendor):
    with provider_for(vendor, ("", [call("c1", "a")]), ("one", []), ("two", [])) as (p, requests):
        first = await _executor(p).run("go")
        history = messages_from_json(messages_to_json(first.metadata["messages"]))
        second = await _executor(p).run("more", history=history)
    assert second.text == "two"
    if isinstance(vendor, Anthropic):
        assert vendor.reasoning(requests[2]) == 0  # Thinking stays with its own turn


@pytest.mark.parametrize("other", VENDORS, ids=lambda v: f"to{type(v).__name__}")
async def test_resume_on_another_provider(vendor, other):
    turn = ("", [call("c1", "a"), call("c2", "b")])
    with provider_for(vendor, turn, ("one", [])) as (p, _):
        first = await _executor(p).run("go")
    history = messages_from_json(messages_to_json(first.metadata["messages"]))
    with provider_for(other, ("two", [])) as (p, requests):
        second = await _executor(p).run("more", history=history)
    assert second.text == "two"
    if other is not vendor:
        assert other.reasoning(requests[0]) == 0


async def test_workflow_node_runs_the_loop_and_passes_on_its_answer(vendor):
    config = WorkflowConfig(name="w", nodes=[
        {"id": "research", "agent": "research", "next": "write"},
        {"id": "write", "agent": "write", "inputs": {"message": "research.text"}},
    ])
    turns = [("", [call("c1", "a")]), ("", [call("c2", "b")]), ("facts", []), ("article", [])]
    with provider_for(vendor, *turns) as (p, requests):
        nodes = {node.id: node for node in config.nodes}
        workflow = WorkflowExecutor(config, lambda i: NodeRunner(nodes[i], _executor(p, i)))
        outputs = await workflow.run("go")
    assert outputs["research"].metadata["rounds"] == 3
    assert outputs["write"].text == "article"
    assert "facts" in str(requests[3])

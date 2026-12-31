"""What events and outputs carry, so a run can be shown and saved."""
from __future__ import annotations

import json
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from agentflow.agent.runtime import AgentExecutor
from agentflow.config.schemas import AgentConfig, WorkflowConfig
from agentflow.events import (
    ERROR,
    FOREACH_ITERATION,
    LLM_CALL_COMPLETED,
    NODE_COMPLETED,
    NODE_STARTED,
    TOOL_APPROVAL,
    TOOL_CALLED,
    TOOL_RESULT,
    EventBus,
)
from agentflow.providers.anthropic import AnthropicProvider
from agentflow.providers.google_genai import GoogleGenAIProvider
from agentflow.providers.mock import MockLLMProvider
from agentflow.providers.openai_compat import OpenAICompatProvider
from agentflow.providers.openai_responses import OpenAIResponsesProvider
from agentflow.tools.registry import ToolRegistry
from agentflow.types import AgentResponse, NodeOutput, ToolCall
from agentflow.workflow import NodeRunner, WorkflowExecutor

USAGE = {"input_tokens": 10, "output_tokens": 5}


class Recorder:
    def __init__(self, *types):
        self.events = []
        self.bus = EventBus()
        for event_type in types:
            self.bus.on(event_type, self)

    async def on_event(self, event_type, data):
        self.events.append((event_type, data))

    def of(self, event_type):
        return [data for kind, data in self.events if kind == event_type]


def tool_turn(call_id="c1"):
    call = ToolCall(id=call_id, name="lookup", input={"q": "x"})
    return AgentResponse(text="", tool_calls=[call], stop_reason="tool_use", usage=dict(USAGE))


def answer(text="done"):
    return AgentResponse(text=text, usage=dict(USAGE))


def registry(fail=False):
    async def lookup(q):
        if fail:
            raise RuntimeError("no luck")
        return "found"

    tools = ToolRegistry()
    tools.add_tool("lookup", lookup)
    return tools


def workflow(nodes, bus=None, responses=None, handlers=None, tools=None):
    """`responses` maps a node's ID to the replies its model gives, in order."""
    config = WorkflowConfig(name="w", nodes=nodes)
    by_id = {node.id: node for node in config.nodes}
    llms = {node_id: MockLLMProvider(replies) for node_id, replies in (responses or {}).items()}

    def factory(node_id):
        executor = AgentExecutor(
            AgentConfig(name=f"{node_id}-agent"), "sys", llms[node_id], tools, event_bus=bus
        )
        return NodeRunner(by_id[node_id], executor)

    return WorkflowExecutor(config, factory, bus, handlers), llms


# ── Tool events ──────────────────────────────────────────────────────────────


async def test_tool_events_name_their_agent_and_node():
    seen = Recorder(TOOL_CALLED, TOOL_RESULT)
    executor, _ = workflow(
        [{"id": "a", "agent": "a", "mode": "parallel"}, {"id": "b", "agent": "b", "mode": "parallel"}],
        seen.bus,
        {"a": [tool_turn("a1"), answer()], "b": [tool_turn("b1"), answer()]},
        tools=registry(),
    )
    await executor.run("go", session_id="s1")
    for event_type in (TOOL_CALLED, TOOL_RESULT):
        found = {(e["id"], e["agent"], e["node"], e["session_id"]) for e in seen.of(event_type)}
        assert found == {("a1", "a-agent", "a", "s1"), ("b1", "b-agent", "b", "s1")}


async def test_approval_event_names_its_call_agent_and_node():
    seen = Recorder(TOOL_APPROVAL)

    async def approve(request):
        return True

    config = AgentConfig(name="a", require_approval=["lookup"])
    llm = MockLLMProvider([tool_turn(), answer()])
    executor = AgentExecutor(
        config, "sys", llm, registry(), event_bus=seen.bus, approve_tool=approve
    )
    await executor.run("go", session_id="s1", node_id="n")
    [event] = seen.of(TOOL_APPROVAL)
    assert (event["id"], event["agent"], event["node"], event["session_id"]) == ("c1", "a", "n", "s1")


async def test_tool_errors_do_not_name_a_node():
    # Listeners treat an error that names a node as that whole node failing.
    seen = Recorder(ERROR)
    executor = AgentExecutor(
        AgentConfig(name="a"), "sys", MockLLMProvider([tool_turn(), answer()]),
        registry(fail=True), event_bus=seen.bus,
    )
    await executor.run("go", node_id="n")
    assert seen.of(ERROR) == [{"tool": "lookup", "error": "no luck"}]


# ── Model replies ────────────────────────────────────────────────────────────


async def test_model_event_carries_reply_and_thinking():
    seen = Recorder(LLM_CALL_COMPLETED)
    replies = [
        AgentResponse(text="First", metadata={"thinking": "Hmm"}),
        AgentResponse(text="Second"),
    ]
    executor = AgentExecutor(AgentConfig(name="a"), "s", MockLLMProvider(replies), event_bus=seen.bus)
    await executor.run("one")
    await executor.run("two")
    assert [(e["text"], e["thinking"]) for e in seen.of(LLM_CALL_COMPLETED)] == [
        ("First", "Hmm"), ("Second", ""),
    ]


def test_anthropic_thinking_is_reported():
    with patch("agentflow.providers.anthropic.anthropic"):
        provider = AnthropicProvider(api_key="k", model="m")
    reply = provider._from_api_response(NS(
        content=[
            NS(type="thinking", thinking="Let me see. "),
            NS(type="redacted_thinking", data="zzz"),
            NS(type="thinking", thinking="Got it."),
            NS(type="text", text="Yes"),
        ],
        stop_reason="end_turn", usage=NS(input_tokens=1, output_tokens=1),
    ))
    assert reply.metadata["thinking"] == "Let me see. Got it."
    assert reply.text == "Yes"


def test_openai_responses_reasoning_summary_is_reported():
    with patch("agentflow.providers.openai_responses.openai"):
        provider = OpenAIResponsesProvider(api_key="k", model="m")
    reply = provider._from_api_response(NS(
        output=[
            NS(type="reasoning", summary=[NS(type="summary_text", text="One"),
                                          NS(type="summary_text", text="Two")]),
            NS(type="message", content=[NS(type="output_text", text="Yes")]),
        ],
        status="completed", incomplete_details=None, error=None, usage=None,
    ))
    assert reply.metadata["thinking"] == "One\n\nTwo"


def test_compatible_servers_reasoning_is_reported():
    with patch("agentflow.providers.openai_compat.openai"):
        provider = OpenAICompatProvider(api_key="k", model="m")

    def reply(**message):
        choice = NS(message=NS(tool_calls=None, content="Yes", **message), finish_reason="stop")
        return provider._from_api_response(NS(choices=[choice], usage=None))

    assert reply(reasoning_content="Hmm").metadata["thinking"] == "Hmm"
    assert "thinking" not in reply(reasoning_content=None).metadata
    assert "thinking" not in reply().metadata


async def test_gemini_thinking_is_not_cut_short_in_the_model_event():
    seen = Recorder(LLM_CALL_COMPLETED, "thinking")
    long_thought = "x" * 3000
    with patch("agentflow.providers.google_genai.genai"):
        provider = GoogleGenAIProvider(api_key="k", model="m")
    raw = NS(
        candidates=[NS(
            finish_reason=None,
            content=NS(parts=[NS(text=long_thought, thought=True), NS(text="Yes", thought=False)]),
        )],
        usage_metadata=None,
    )

    class LLM:
        async def chat(self, **kwargs):
            return provider._from_api_response(raw)

    await AgentExecutor(AgentConfig(name="a"), "s", LLM(), event_bus=seen.bus).run("go")
    assert seen.of(LLM_CALL_COMPLETED)[0]["thinking"] == long_thought
    # The older event is unchanged
    assert seen.of("thinking") == [{"agent": "a", "round": 0, "thinking": long_thought[:1000]}]


# ── Steps ────────────────────────────────────────────────────────────────────


async def test_step_event_carries_the_input_the_step_receives():
    seen = Recorder(NODE_STARTED)
    received = []

    async def shout(message, prior):
        received.append(message)
        return NodeOutput(node_id="", agent_id="", text=message.upper())

    executor, llms = workflow(
        [
            {"id": "a", "handler": "shout", "next": "b"},
            {"id": "b", "agent": "b", "inputs": {"notes": "a.text"}},
        ],
        seen.bus, {"b": [answer()]}, {"shout": shout},
    )
    await executor.run("hi")
    assert received == ["hi"]
    assert llms["b"].calls[0]["messages"][0].content == "[notes]\nHI"
    assert seen.of(NODE_STARTED) == [
        {"node": "a", "input": "hi"}, {"node": "b", "input": "[notes]\nHI"},
    ]


async def three_items(message, prior):
    return NodeOutput(node_id="", agent_id="", text="", artifacts={"items": ["x", "y", "z"]})


REPEATED = [
    {"id": "list", "handler": "three_items", "next": "each"},
    {"id": "each", "agent": "each", "foreach": "list.artifacts.items",
     "inputs": {"message": "__loop__.text"}},
]


async def test_repeated_step_reports_its_size_and_each_input_and_output():
    seen = Recorder(NODE_STARTED, FOREACH_ITERATION)
    executor, _ = workflow(
        REPEATED, seen.bus, {"each": [answer("1"), answer("2"), answer("3")]},
        {"three_items": three_items},
    )
    await executor.run("hi")
    assert seen.of(NODE_STARTED)[1] == {"node": "each", "input": "", "total": 3}
    assert [(e["index"], e["total"], e["input"], e["output"]) for e in seen.of(FOREACH_ITERATION)] == [
        (0, 3, "x", "1"), (1, 3, "y", "2"), (2, 3, "z", "3"),
    ]


async def test_repeated_step_keeps_each_repetition():
    executor, _ = workflow(
        REPEATED, None,
        {"each": [tool_turn("c1"), answer("1"), answer("2"), tool_turn("c3"), answer("3")]},
        {"three_items": three_items}, registry(),
    )
    output = (await executor.run("hi"))["each"]
    assert [i.text for i in output.iterations] == ["1", "2", "3"]
    assert [len(i.messages) for i in output.iterations] == [4, 2, 4]
    # Five model calls of 10 + 5 tokens
    assert output.metadata["total_usage"]["input_tokens"] == 50
    assert output.metadata["total_usage"]["output_tokens"] == 25
    assert [call["name"] for call in output.metadata["tool_calls"]] == ["lookup", "lookup"]
    json.dumps(output.metadata)  # Applications save this


async def test_repeated_step_that_fails_keeps_what_finished():
    executor, llms = workflow(
        REPEATED, None, {"each": [answer("1"), answer("2")]}, {"three_items": three_items},
    )
    reply = llms["each"].chat

    async def fail_on_third(**kwargs):
        if len(llms["each"].calls) == 2:
            raise RuntimeError("model unavailable")
        return await reply(**kwargs)

    llms["each"].chat = fail_on_third
    output = (await executor.run("hi"))["each"]
    assert output.metadata["failed_index"] == 2
    assert [i.text for i in output.iterations] == ["1", "2"]
    assert output.metadata["total_usage"]["input_tokens"] == 20


async def test_handler_output_keeps_its_conversation():
    async def ask(message, prior):
        output = await AgentExecutor(AgentConfig(name="a"), "s", MockLLMProvider([answer()])).run("q")
        return output  # Its node_id isn't this step's, so the executor rebuilds it

    executor, _ = workflow([{"id": "n", "handler": "ask"}], handlers={"ask": ask})
    assert len((await executor.run("hi"))["n"].messages) == 2


# ── Telemetry ────────────────────────────────────────────────────────────────


async def test_langfuse_is_sent_no_new_content():
    from agentflow.telemetry import langfuse_handler as module

    with patch.dict("sys.modules", langfuse=MagicMock()):  # Not installed in CI
        handler = module.LangfuseEventHandler(public_key="p", secret_key="s")
    root, node = MagicMock(), MagicMock()
    root.start_observation.return_value = node
    handler._root_spans["w"] = root

    await handler.on_event(NODE_STARTED, {"node": "n", "input": "private prompt", "total": 2})
    await handler.on_event(TOOL_CALLED, {
        "id": "c", "tool": "lookup", "input": {"q": "private input"}, "round": 0,
        "agent": "a", "node": "n", "session_id": "s",
    })
    await handler.on_event(LLM_CALL_COMPLETED, {
        "agent": "a", "node": "n", "round": 0, "text": "private reply", "thinking": "private thought",
    })
    await handler.on_event(NODE_COMPLETED, {"node": "n", "agent": "a"})

    assert root.start_observation.call_args.kwargs["input"] == {"node": "n"}
    names = [call.kwargs["name"] for call in node.start_observation.call_args_list]
    assert names == ["tool:lookup", "a/round-0"]
    assert "private" not in str(root.mock_calls) + str(node.mock_calls)

"""Passing named results from step to step, and what happens when there are none."""
from __future__ import annotations

import json
from typing import Literal, TypedDict

import pytest

from agentflow import (
    AgentConfig,
    AgentExecutor,
    EventBus,
    MockLLMProvider,
    ResultError,
    WorkflowConfig,
    WorkflowExecutor,
    WorkflowNodeError,
    handler,
)
from agentflow.events import ERROR, NODE_STARTED
from agentflow.tools.decorators import HANDLER_ATTRIBUTE
from agentflow.types import AgentResponse, NodeOutput
from agentflow.workflow.node import NodeRunner
from tests.test_results import GOOD, PLAN


class Section(TypedDict):
    heading: str
    words: int


PROMISED = {"title": str, "verdict": Literal["publish", "rewrite"], "ready": bool, "score": int,
            "sections": list[Section], "warning": str | None}


def made(name, returns, give):
    def fn(message, prior_outputs):
        if isinstance(give, Exception):
            raise give
        return give
    fn.__name__ = name
    return getattr(handler(fn, returns=returns), HANDLER_ATTRIBUTE).call


async def run(steps, answers=(), *, mode="sync", bus=None, returns=PLAN, **handlers):
    """Run steps. Those with a ``takes`` keep what they were given. Return their outputs."""
    calls: list[tuple[str, str]] = []

    def keeps(step):
        async def fn(message, prior_outputs):
            calls.append((step, message))
            return NodeOutput(node_id=step, agent_id=step, text=message)
        return fn

    nodes = []
    for step in steps:
        step = {"mode": mode, **step}
        if "agent" not in step and "handler" not in step:
            step["handler"] = f"keep_{step['id']}"
            handlers[step["handler"]] = keeps(step["id"])
        nodes.append(step)
    config = WorkflowConfig(name="w", nodes=nodes)
    llm = MockLLMProvider([AgentResponse(text=text) for text in answers])
    by_id = {node.id: node for node in config.nodes}

    def runner(step):
        calls.append((step, "agent"))
        return NodeRunner(by_id[step], AgentExecutor(
            AgentConfig(name="planner", returns=returns), "Plan.", llm))

    outputs = await WorkflowExecutor(config, runner, bus, handlers).run("Tea")
    return outputs, calls


async def received(artifacts, name, returns=None):
    async def plan(message, prior_outputs):
        return NodeOutput(node_id="plan", agent_id="plan", text="", artifacts=artifacts)

    _, calls = await run([
        {"id": "plan", "handler": "plan", "next": "take"},
        {"id": "take", "inputs": {"message": f"plan.artifacts.{name}"}},
    ], plan=plan if returns is None else made("plan", returns, artifacts))
    return dict(calls)["take"]


@pytest.mark.parametrize("name, text", [
    ("title", "Tea"), ("ready", "yes"), ("score", "3"),
    ("sections", "- heading: Leaves, words: 120"), ("warning", ""),
])
async def test_passed_in_words(name, text):
    assert await received(GOOD, name, PROMISED) == text
    outputs, calls = await run([
        {"id": "plan", "agent": "planner", "next": "take"},
        {"id": "take", "inputs": {"message": f"plan.artifacts.{name}"}},
    ], [json.dumps(GOOD)])
    assert dict(calls)["take"] == text and outputs["plan"].artifacts == GOOD


async def test_from_a_function_that_promises_nothing():  # As in 0.21.0
    assert await received({"items": ["x", "it's"], "ok": True}, "items") == """['x', "it's"]"""
    assert await received({"items": [], "ok": True}, "ok") == "True"
    assert await received({"ok": True}, "nothing") == ""


@pytest.mark.parametrize("mode", ["sync", "parallel", "async"])
@pytest.mark.parametrize("by", ["agent", "function"])
async def test_after_a_failure(mode, by):
    plan = {"agent": "planner"} if by == "agent" else {"handler": "plan"}
    started, failed = [], []

    class Seen:
        async def on_event(self, event_type, data):
            (started if event_type == NODE_STARTED else failed).append(data["node"])

    bus = EventBus()
    bus.on(NODE_STARTED, Seen())
    bus.on(ERROR, Seen())
    outputs, calls = await run([
        {"id": "plan", **plan, "next": ["output", "title", "sections", "named", "both"]},
        {"id": "output", "inputs": {"message": "plan.text"}},
        {"id": "title", "inputs": {"message": "plan.artifacts.title"}},
        {"id": "sections", "foreach": "plan.artifacts.sections", "inputs": {"message": "__loop__.text"}},
        {"id": "named", "inputs": {"a": "plan.text", "b": "plan.artifacts.ready"}},
        # With a message, other inputs aren't used
        {"id": "both", "inputs": {"message": "plan.text", "b": "plan.artifacts.ready"}},
    ], ["No.", "No."], mode=mode, bus=bus, plan=made("plan", PROMISED, ValueError("No.")))
    assert outputs["plan"].returns == tuple(PLAN) and outputs["plan"].artifacts == {}
    assert outputs["output"].text == outputs["plan"].text
    assert outputs["plan"].text.startswith("Error: ")
    for step, name in [("title", "title"), ("sections", "sections"), ("named", "ready")]:
        assert outputs[step].text == f"Error: The step 'plan' failed, so it has no '{name}'."
        assert outputs[step].metadata["error"] is True
    assert {step for step, _ in calls} - {"plan"} == {"output", "both"}
    assert set(started) == {"plan", "output", "both"}
    assert set(failed) == {"plan", "title", "sections", "named"}


async def test_a_failure_goes_on_down_the_line():
    """A step that never began promised something too."""
    outputs, calls = await run([
        {"id": "plan", "handler": "plan", "next": ["write", "each"]},
        {"id": "write", "agent": "planner", "inputs": {"message": "plan.artifacts.title"}, "next": "check"},
        {"id": "check", "inputs": {"message": "write.artifacts.title"}},
        {"id": "each", "agent": "planner", "foreach": "plan.artifacts.sections", "next": ["join", "more"]},
        {"id": "join", "inputs": {"message": "each.artifacts.results"}},
        {"id": "more", "foreach": "each.artifacts.results", "inputs": {"message": "__loop__.text"}},
    ], plan=made("plan", PROMISED, ValueError("No.")))
    assert outputs["check"].text == "Error: The step 'write' failed, so it has no 'title'."
    for step in ("join", "more"):
        assert outputs[step].text == "Error: The step 'each' failed, so it has no 'results'."


async def test_a_step_that_ends_the_run():
    with pytest.raises(WorkflowNodeError, match="The step 'plan' failed, so it has no 'title'"):
        await run([
            {"id": "plan", "handler": "plan", "next": "take"},
            {"id": "take", "inputs": {"message": "plan.artifacts.title"}, "on_error": "abort"},
        ], plan=made("plan", PROMISED, ValueError("No.")))


async def test_after_a_failure_of_one_that_promises_nothing():  # As in 0.21.0
    async def plan(message, prior_outputs):
        raise ValueError("No.")

    outputs, calls = await run([
        {"id": "plan", "handler": "plan", "next": ["take", "each"]},
        {"id": "take", "inputs": {"message": "plan.artifacts.title"}},
        {"id": "each", "foreach": "plan.artifacts.sections"},
    ], plan=plan)
    assert calls == [("take", "")] and outputs["plan"].returns is None
    assert outputs["each"].artifacts == {"results": []}


async def test_repeating_for_a_named_list():
    steps = [
        {"id": "plan", "handler": "plan", "next": "each"},
        {"id": "each", "foreach": "plan.artifacts.sections", "inputs": {"message": "__loop__.text"}},
    ]
    _, calls = await run(steps, plan=made("plan", PROMISED, GOOD))
    assert [json.loads(message) for _, message in calls] == GOOD["sections"]
    left_out = made("plan", {"sections": list[str] | None}, {"sections": None})
    outputs, calls = await run(steps, plan=left_out)
    assert calls == [] and outputs["each"].artifacts == {"results": []}


async def test_a_repeated_agent_with_named_results():
    async def plan(message, prior_outputs):
        return NodeOutput(node_id="plan", agent_id="", text="", artifacts={"items": ["a", "b"]})

    outputs, _ = await run([
        {"id": "plan", "handler": "plan", "next": "each"},
        {"id": "each", "agent": "planner", "foreach": "plan.artifacts.items", "next": "take",
         "inputs": {"message": "__loop__.text"}},
        {"id": "take", "inputs": {"message": "each.artifacts.results"}},
    ], [json.dumps(GOOD)] * 2, plan=plan)
    each = outputs["each"]
    assert each.returns is None and list(each.artifacts) == ["results"]
    assert each.artifacts["results"] == [each.iterations[0].text] * 2
    assert each.iterations[0].text.startswith("title: Tea") and each.iterations[1].artifacts == GOOD


async def test_what_a_function_promised_is_kept():
    outputs, _ = await run([{"id": "plan", "handler": "plan"}], plan=made("plan", PROMISED, GOOD))
    assert outputs["plan"].returns == tuple(PROMISED)


async def test_a_decorated_function_given_as_it_is():
    """Without a project, an application gives the function itself."""
    @handler(returns={"title": str})
    def plan(message, prior_outputs):
        return {"title": "Tea"}

    outputs, calls = await run([
        {"id": "plan", "handler": "plan", "next": "take"},
        {"id": "take", "inputs": {"message": "plan.artifacts.title"}},
    ], plan=plan)
    assert calls == [("take", "Tea")] and outputs["plan"].returns == ("title",)


async def test_a_result_error_is_one_to_catch():
    with pytest.raises(ResultError):
        await made("plan", {"title": str}, {})("", {})

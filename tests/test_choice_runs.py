"""Running a workflow that has a choice: only the steps on a chosen path run."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from agentflow import NODE_SKIPPED, PATH_CHOSEN, EventBus, WorkflowConfig, WorkflowExecutor, WorkflowNodeError
from agentflow.events import ALL_EVENTS, ERROR, NODE_COMPLETED, NODE_STARTED, WORKFLOW_COMPLETED
from agentflow.types import NodeOutput
from tests import random_workflows

RECORDED = json.loads((Path(__file__).parent / "data/runs_0_24.json").read_text())


class Ran:
    """What happened in a run."""

    def __init__(self):
        self.calls, self.given, self.events, self.outputs = [], {}, [], {}

    @property
    def messages(self):
        return dict(self.calls)

    @property
    def order(self):
        return [step for step, _ in self.calls]

    def of(self, event):
        return [data for kind, data in self.events if kind == event]

    async def on_event(self, kind, data):
        self.events.append((kind, data))


async def run(nodes, message="hello", mode="sync", **gives):
    """Run steps. Each answers with what ``gives`` has under its name, or with its own name."""
    ran = Ran()

    def handler(step):
        async def call(message, prior):
            ran.calls.append((step, message))
            ran.given[step] = prior
            await asyncio.sleep(0)
            give = gives.get(step, step)
            if callable(give):
                give = await give()
            if isinstance(give, Exception):
                raise give
            return NodeOutput("", "", give, artifacts={"items": ["x", "y"]}) if isinstance(give, str) else give
        return call

    bus = EventBus()
    for event in ALL_EVENTS:
        bus.on(event, ran)
    steps = [node if "choose" in node else {"handler": node["id"], "mode": mode, **node} for node in nodes]
    engine = WorkflowExecutor(WorkflowConfig(name="w", nodes=steps), None, bus,
                              {node["id"]: handler(node["id"]) for node in steps if "handler" in node})
    try:
        ran.outputs = await asyncio.wait_for(engine.run(message), 5)
    finally:
        ran.left = asyncio.all_tasks() - {asyncio.current_task()}
    return ran


def when(value, to, by="sort"):
    return {"when": {"value": f"{by}.text", "is": value}, "to": to}


def support(**which):
    return [
        {"id": "sort", "next": "which"},
        {"id": "which", "choose": "first", "paths": [when("billing", "refund"), when("technical", "fix")],
         "otherwise": "ask", **which},
        {"id": "refund", "next": "reply", "inputs": {"message": "sort.text"}},
        {"id": "fix", "next": "reply"}, {"id": "ask", "next": "reply"},
        {"id": "reply", "inputs": {"refund": "refund.text", "fix": "fix.text", "ask": "ask.text"}},
    ]


@pytest.mark.parametrize("mode", ["sync", "parallel", "async"])
@pytest.mark.parametrize("answer, step", [("billing", "refund"), ("technical", "fix"), ("other", "ask")])
async def test_only_the_chosen_path_runs(mode, answer, step):
    ran = await run(support(), mode=mode, sort=answer)
    others = sorted({"refund", "fix", "ask"} - {step})
    chosen = {"paths": [answer] if step != "ask" else [], "to": [step],
              "why": f"the output of sort was {answer}"}
    if step == "ask":
        chosen["why"] = f"No path fits: {chosen['why']}"
    assert ran.order == ["sort", step, "reply"]
    assert ran.messages["reply"] == f"[{step}]\n{step}"  # Nothing about the others, not even a name
    assert ran.of(PATH_CHOSEN) == [{"node": "which", **chosen}]
    assert ran.of(NODE_SKIPPED) == [{"node": other} for other in others]
    assert ran.of(WORKFLOW_COMPLETED) == [{"workflow": "w", "nodes_completed": 4}]
    assert set(ran.outputs) == {"sort", "which", step, "reply"} and ran.outputs.skipped == set(others)
    assert ran.outputs["which"].text == f"Took {'otherwise' if step == 'ask' else answer}"
    assert ran.outputs["which"].metadata == {"chose": chosen}
    about = [(kind, data.get("input")) for kind, data in ran.events if data.get("node") == "which"]
    assert about == [(NODE_STARTED, ""), (PATH_CHOSEN, None), (NODE_COMPLETED, None)]


async def test_functions_find_only_steps_that_ran():
    ran = await run(support(), sort="billing")
    assert list(ran.given["reply"]) == ["sort", "which", "refund"]


async def test_a_path_straight_to_the_join():
    nodes = [{"id": "sort", "next": "which"},
             {"id": "which", "choose": "first", "paths": [when("a", "extra")], "otherwise": "end"},
             {"id": "extra", "next": "end"}, {"id": "end"}]
    assert (await run(nodes, sort="a")).order == ["sort", "extra", "end"]
    assert (await run(nodes, sort="b")).order == ["sort", "end"]


async def test_choices_after_choices_and_paths_that_split():
    nodes = [{"id": "sort", "next": "which"},
             {"id": "which", "choose": "first", "paths": [when("a", ["b", "c"])], "otherwise": "inner"},
             {"id": "b", "next": "end"}, {"id": "c", "next": "end"},
             {"id": "inner", "choose": "first", "paths": [when("x", "d")], "otherwise": []},
             {"id": "d", "next": "end"}, {"id": "end"}]
    assert (await run(nodes, sort="a")).order == ["sort", "b", "c", "end"]
    assert (await run(nodes, sort="x")).order == ["sort", "d", "end"]
    nothing = await run(nodes, sort="z")
    assert nothing.order == ["sort"] and nothing.outputs.skipped == {"b", "c", "d", "end"}
    assert nothing.of(WORKFLOW_COMPLETED)[0]["nodes_completed"] == 3


@pytest.mark.parametrize("answer, order", [("none", ["sort", "ask", "end"]), ("one", ["sort", "a", "end"]),
                                          ("both", ["sort", "a", "b", "end"])])
async def test_every_path_that_fits(answer, order):
    nodes = [{"id": "sort", "next": "which"},
             {"id": "which", "choose": "every", "otherwise": "ask",
              "paths": [when(["one", "both"], "a"), when("both", "b")]},
             {"id": "a", "next": "end"}, {"id": "b", "next": "end"}, {"id": "ask", "next": "end"}, {"id": "end"}]
    assert (await run(nodes, sort=answer)).order == order


async def test_an_ordinary_line_is_always_taken():
    nodes = [{"id": "sort", "next": ["which", "a"]},
             {"id": "which", "choose": "first", "paths": [when("x", "a")], "otherwise": []}, {"id": "a"}]
    assert (await run(nodes, sort="other")).order == ["sort", "a"]


@pytest.mark.parametrize("takes, says", [
    ({"inputs": {"message": "refund.text"}}, "'refund' wasn't on the chosen path, so it has no output."),
    ({"inputs": {"message": "refund.artifacts.team"}}, "'refund' wasn't on the chosen path, so it has no output."),
    ({"foreach": "refund.artifacts.items"}, "'refund' wasn't on the chosen path, so it has no output."),
    ({"inputs": {"a": "refund.text", "b": "fix.text"}},
     "'refund' and 'fix' weren't on the chosen path, so they have no output."),
    ({"inputs": {"a": "refund.text", "b": "Be brief."}}, "'refund' wasn't on the chosen path, so it has no output."),
])
async def test_a_step_with_nothing_to_work_with_fails(takes, says):
    nodes = support()
    nodes[-1] = {"id": "reply", **takes}
    ran = await run(nodes, sort="other")
    assert ran.of(ERROR) == [{"node": "reply", "error": says}]
    assert ran.outputs["reply"].text == f"Error: {says}" and ran.order == ["sort", "ask"]
    nodes[-1]["on_error"] = "abort"
    with pytest.raises(WorkflowNodeError, match="chosen path"):
        await run(nodes, sort="other")


async def test_text_stays_beside_the_parts_that_ran():
    nodes = support()
    nodes[-1] = {"id": "reply", "inputs": {"a": "refund.text", "note": "Be brief.", "b": "ask.text"}}
    assert (await run(nodes, sort="x")).messages["reply"] == "[note]\nBe brief.\n\n[b]\nask"


async def test_a_repeated_step_leaves_out_parts_too():
    nodes = support()
    nodes[-1] = {"id": "reply", "foreach": "sort.artifacts.items",
                 "inputs": {"refund": "refund.text", "ask": "ask.text", "item": "__loop__.text"}}
    assert [message for step, message in (await run(nodes, sort="c")).calls if step == "reply"] == [
        "[ask]\nask\n\n[item]\nx", "[ask]\nask\n\n[item]\ny"]


async def test_every_step_can_use_the_runs_message():
    nodes = [{"id": "a", "next": ["b", "c", "d"]}, {"id": "b", "inputs": {"message": "__initial__.text"}},
             {"id": "c", "foreach": "a.artifacts.items",
              "inputs": {"asked": "__initial__.text", "item": "__loop__.text"}},
             {"id": "d", "inputs": {"message": "a.text"}}]
    ran = await run(nodes, "the request")
    assert ran.calls == [
        ("a", "the request"), ("b", "the request"), ("c", "[asked]\nthe request\n\n[item]\nx"),
        ("c", "[asked]\nthe request\n\n[item]\ny"), ("d", "a")]
    assert "__initial__" not in ran.given["d"] and "__initial__" not in ran.outputs


async def test_a_choice_by_the_runs_message():
    nodes = [{"id": "which", "choose": "first", "otherwise": "b",
              "paths": [{"when": {"value": "__initial__.text", "contains": "refund"}, "to": "a"}]},
             {"id": "a", "inputs": {"message": "__initial__.text"}}, {"id": "b"}]
    assert (await run(nodes, "A refund, please")).calls == [("a", "A refund, please")]
    assert (await run(nodes, "Hi")).calls == [("b", "")]


async def test_a_choice_that_cannot_be_made_stops_the_run():
    started, stopped = asyncio.Event(), []

    async def slow():
        started.set()
        try:
            await asyncio.sleep(60)
        finally:
            stopped.append(True)

    async def fail():
        await started.wait()
        raise ValueError("no")

    nodes = [{"id": "start", "next": ["slow", "sort"]}, {"id": "slow", "mode": "async"}, *support()]
    with pytest.raises(WorkflowNodeError, match="^Node 'which' failed: 'sort' failed, so") as caught:
        await run(nodes, sort=fail, slow=slow)
    assert caught.value.node_id == "which" and stopped == [True]


async def test_stopping_while_a_path_runs_leaves_nothing_running():
    stopped = []

    async def slow():
        try:
            await asyncio.sleep(60)
        finally:
            stopped.append(True)

    task = asyncio.create_task(run(support(), mode="async", sort="billing", refund=slow))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stopped == [True] and asyncio.all_tasks() == {asyncio.current_task()}


async def test_random_workflows():
    """Compare with a plain model of the rules."""
    skipped = stopped = 0
    for seed in range(1500):
        nodes, does = random_workflows.workflow(seed, choices=True)
        ran = await random_workflows.run(nodes, does, NODE_SKIPPED)
        became, stops = random_workflows.expected(nodes, does)
        if stops:
            stopped += 1
            assert ran["stopped"] in stops, seed
            continue
        assert ran["stopped"] is None, seed
        left_out = {name for name, what in became.items() if what == "skipped"}
        skipped += bool(left_out)
        events = [node for kind, node, _ in ran["events"] if kind == NODE_SKIPPED]
        assert sorted(events) == sorted(left_out), seed
        assert {name: text for name, text in ran["outputs"].items() if name in does and not text.startswith("Error")} == {
            name: what for name, what in became.items() if name in does and what not in ("skipped", "failed")}, seed
        assert {name for name, text in ran["outputs"].items() if text.startswith("Error")} == {
            name for name, what in became.items() if what == "failed"}, seed
        assert not left_out & {name for name, *_ in ran["calls"]}, seed
    assert skipped > 200 and stopped > 20


async def test_without_a_choice_nothing_differs():
    """The recording is from 0.24.0. See random_workflows."""
    for seed, recorded in enumerate(RECORDED):
        nodes, does = random_workflows.workflow(seed, choices=False)
        assert random_workflows.digest(nodes, await random_workflows.run(nodes, does)) == recorded, seed

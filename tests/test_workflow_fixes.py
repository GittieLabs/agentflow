"""Workflow steps that start together, fail while repeating, or are cancelled."""
from __future__ import annotations

import asyncio

import pytest

from agentflow.config.schemas import WorkflowConfig
from agentflow.events import ERROR, NODE_COMPLETED, EventBus
from agentflow.types import NodeOutput
from agentflow.workflow import WorkflowExecutor, WorkflowNodeError


def executor(nodes, handlers, bus=None):
    return WorkflowExecutor(WorkflowConfig(name="w", nodes=nodes), None, bus, handlers)


async def echo(message, prior):
    return NodeOutput(node_id="", agent_id="", text=message)


async def test_every_starting_step_gets_the_message():
    outputs = await executor(
        [{"id": "a", "handler": "echo"}, {"id": "b", "handler": "echo"}], {"echo": echo}
    ).run("hi")
    assert {name: output.text for name, output in outputs.items()} == {"a": "hi", "b": "hi"}


async def test_starting_steps_get_the_message_when_a_background_step_finishes_first():
    async def slow(message, prior):
        await asyncio.sleep(0.05)
        return await echo(message, prior)

    outputs = await executor(
        [
            {"id": "a", "handler": "echo", "mode": "async"},
            {"id": "b", "handler": "slow"},
            {"id": "c", "handler": "echo"},
        ],
        {"echo": echo, "slow": slow},
    ).run("hi")
    assert {name: output.text for name, output in outputs.items()} == {"a": "hi", "b": "hi", "c": "hi"}


class Recorder:
    def __init__(self, *types):
        self.events, self.bus = [], EventBus()
        for event_type in types:
            self.bus.on(event_type, self)

    async def on_event(self, event_type, data):
        self.events.append((event_type, data))


async def items(message, prior):
    return NodeOutput(node_id="", agent_id="", text="", artifacts={"items": [1]})


async def broken(message, prior):
    raise RuntimeError("no luck")


async def test_failed_repeated_step_is_reported_as_failed():
    seen = Recorder(ERROR, NODE_COMPLETED)
    await executor(
        [
            {"id": "list", "handler": "items", "next": "each"},
            {"id": "each", "handler": "broken", "foreach": "list.artifacts.items"},
        ],
        {"items": items, "broken": broken}, seen.bus,
    ).run("hi")
    assert seen.events == [
        (NODE_COMPLETED, {"node": "list", "agent": "items", "error": False}),
        (ERROR, {"node": "each", "error": "no luck"}),
        (NODE_COMPLETED, {"node": "each", "agent": "broken", "error": True}),
    ]


async def test_repeated_step_that_aborts_reports_one_error():
    seen = Recorder(ERROR)
    with pytest.raises(WorkflowNodeError):
        await executor(
            [
                {"id": "list", "handler": "items", "next": "each"},
                {"id": "each", "handler": "broken", "foreach": "list.artifacts.items",
                 "onError": "abort"},
            ],
            {"items": items, "broken": broken}, seen.bus,
        ).run("hi")
    assert len(seen.events) == 1


@pytest.mark.parametrize("mode", ["parallel", "async"])
async def test_a_failure_is_reported_before_other_steps_end(mode):
    seen = []
    reported = asyncio.Event()

    class Watch:
        async def on_event(self, event_type, data):
            seen.append(f"{event_type} {data['node']}")
            if event_type == ERROR:
                reported.set()

    bus = EventBus()
    for event_type in (ERROR, NODE_COMPLETED):
        bus.on(event_type, Watch())

    async def good(message, prior):
        try:
            await asyncio.wait_for(reported.wait(), 1)
        except TimeoutError:
            pass
        return await echo(message, prior)

    await executor(
        [{"id": "bad", "handler": "broken", "mode": mode}, {"id": "good", "handler": "good", "mode": mode}],
        {"broken": broken, "good": good}, bus,
    ).run("hi")
    assert seen == ["error bad", "node_completed good"]


@pytest.mark.parametrize("mode", ["sync", "parallel", "async"])
@pytest.mark.parametrize("on_error", ["continue", "abort"])
@pytest.mark.parametrize("repeated", [False, True])
async def test_a_failure_is_reported_once(mode, on_error, repeated):
    async def items(message, prior):
        return NodeOutput(node_id="list", agent_id="", text="", artifacts={"items": ["a"]})

    seen = Recorder(ERROR)
    nodes = [{"id": "bad", "handler": "broken", "mode": mode, "on_error": on_error}]
    if repeated:
        nodes = [{"id": "list", "handler": "items", "next": ["bad"]}, {**nodes[0], "foreach": "list.artifacts.items"}]
    try:
        await executor(nodes, {"broken": broken, "items": items}, seen.bus).run("hi")
    except WorkflowNodeError:
        assert on_error == "abort"
    assert seen.events == [(ERROR, {"node": "bad", "error": "no luck"})]


@pytest.fixture
def background():
    """A slow handler that records whether it finished or was stopped."""
    state = []

    async def slow(message, prior):
        try:
            await asyncio.sleep(0.3)
            state.append("finished")
        except asyncio.CancelledError:
            await asyncio.sleep(0.01)  # Cleaning up takes a moment
            state.append("stopped")
            raise
        return await echo(message, prior)

    return state, slow


async def test_cancelling_a_workflow_stops_its_background_steps(background):
    state, slow = background

    async def forever(message, prior):
        await asyncio.sleep(60)

    task = asyncio.create_task(executor(
        [{"id": "a", "handler": "slow", "mode": "async"}, {"id": "b", "handler": "forever"}],
        {"slow": slow, "forever": forever},
    ).run("hi"))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert state == ["stopped"]


@pytest.mark.parametrize("mode", ["sync", "parallel", "async"])
async def test_aborting_a_workflow_waits_for_its_background_steps_to_stop(background, mode):
    state, slow = background

    async def fails(message, prior):
        await asyncio.sleep(0.05)
        raise RuntimeError("no luck")

    with pytest.raises(WorkflowNodeError):
        await executor(
            [
                {"id": "a", "handler": "slow", "mode": "async"},
                {"id": "b", "handler": "fails", "mode": mode, "onError": "abort"},
            ],
            {"slow": slow, "fails": fails},
        ).run("hi")
    assert state == ["stopped"]

"""Running the tools a model asks for: allowlist, approval and parallel calls."""
from __future__ import annotations

import asyncio
import json

import pytest

from agentflow import ToolApproval, ToolApprovalRequest
from agentflow.agent.runtime import AgentExecutor
from agentflow.config.schemas import AgentConfig
from agentflow.events import TOOL_APPROVAL, TOOL_CALLED, TOOL_RESULT, EventBus
from agentflow.providers.mock import MockLLMProvider
from agentflow.tools.local_dispatcher import LocalToolDispatcher
from agentflow.types import AgentResponse, ToolCall


class Recorder:
    def __init__(self):
        self.events = []
        self.bus = EventBus()
        for event in (TOOL_APPROVAL, TOOL_CALLED, TOOL_RESULT):
            self.bus.on(event, self)

    async def on_event(self, event_type, data):
        self.events.append((event_type, data))

    def of(self, event_type):
        return [data for kind, data in self.events if kind == event_type]


def _executor(handlers, calls, *, approve=None, bus=None, **config):
    tools = LocalToolDispatcher()
    for name, handler in handlers.items():
        tools.register(name, handler)
    tool_calls = [
        ToolCall(id=f"c{i}", name=name, input=args) for i, (name, args) in enumerate(calls)
    ]
    llm = MockLLMProvider([
        AgentResponse(text="", tool_calls=tool_calls, stop_reason="tool_use"),
        AgentResponse(text="done"),
    ])
    executor = AgentExecutor(
        AgentConfig(name="a", **config), "p", llm, tools, event_bus=bus, approve_tool=approve
    )
    return executor, llm


def _results(llm):
    return llm.calls[1]["messages"][2].tool_results


def _tool(ran, name="delete"):
    async def handler(**kwargs):
        ran.append(name)
        return f"{name} ok"

    return handler


async def _approval_run(approve, bus=None):
    ran = []
    executor, llm = _executor(
        {"delete": _tool(ran)}, [("delete", {"id": 1})],
        approve=approve, bus=bus, require_approval=["delete"],
    )
    output = await executor.run("go", session_id="s", node_id="n")
    assert output.text == "done"
    return ran, _results(llm)[0]


@pytest.mark.parametrize("answer", [True, ToolApproval(True)])
async def test_approved_call_runs(answer):
    seen = []

    async def approve(request):
        seen.append(request)
        return answer

    ran, result = await _approval_run(approve)
    assert ran == ["delete"]
    assert result.content == "delete ok"
    call = ToolCall(id="c0", name="delete", input={"id": 1})
    assert seen == [ToolApprovalRequest(call=call, agent="a", node_id="n", session_id="s")]


@pytest.mark.parametrize(("answer", "message"), [
    (False, "Tool error: Denied"),
    (ToolApproval(False), "Tool error: Denied"),
    (ToolApproval(False, "too risky"), "Tool error: Denied: too risky"),
    (None, "Tool error: Denied"),
    ("no", "Tool error: Denied"),
    (1, "Tool error: Denied"),
    (ToolApproval("no"), "Tool error: Denied"),
])
async def test_anything_but_a_clear_yes_is_a_denial(answer, message):
    async def approve(request):
        return answer

    ran, result = await _approval_run(approve)
    assert ran == []
    assert result.is_error and result.content == message


async def test_failed_approval_is_a_denial():
    async def approve(request):
        raise RuntimeError("no connection")

    ran, result = await _approval_run(approve)
    assert ran == []
    assert result.is_error and result.content.startswith("Tool error: Denied")


async def test_approval_event_and_no_called_event_for_a_denied_tool():
    async def approve(request):
        return ToolApproval(False, "why")

    recorder = Recorder()
    await _approval_run(approve, recorder.bus)
    assert recorder.of(TOOL_APPROVAL) == [
        {"tool": "delete", "input": {"id": 1}, "approved": False, "reason": "why"}
    ]
    assert recorder.of(TOOL_CALLED) == []
    assert recorder.of(TOOL_RESULT)[0]["is_error"] is True


def test_requiring_approval_without_an_approver_fails_at_startup():
    with pytest.raises(ValueError, match="approve_tool"):
        _executor({"delete": _tool([])}, [], require_approval=["delete"])


async def test_misspelled_approval_name_fails_before_any_model_call():
    async def approve(request):
        return True

    executor, llm = _executor(
        {"delete": _tool([])}, [("delete", {})], approve=approve, require_approval=["delte"]
    )
    with pytest.raises(ValueError, match="delte"):
        await executor.run("go")
    assert llm.calls == []


async def test_unlisted_tool_is_refused():
    ran = []
    executor, llm = _executor(
        {"read": _tool(ran, "read"), "delete": _tool(ran)},
        [("delete", {}), ("read", {})], tools=["read"],
    )
    await executor.run("go")
    assert ran == ["read"]
    refused, allowed = _results(llm)
    assert refused.is_error and "not available" in refused.content
    assert allowed.content == "read ok"


async def test_calls_run_one_at_a_time_by_default():
    log = []

    async def step(n):
        log.append(f"start {n}")
        await asyncio.sleep(0)
        log.append(f"end {n}")
        return "ok"

    executor, _ = _executor({"step": step}, [("step", {"n": 1}), ("step", {"n": 2})])
    await executor.run("go")
    assert log == ["start 1", "end 1", "start 2", "end 2"]


async def test_parallel_calls_overlap_and_stay_matched():
    second_done = asyncio.Event()

    async def step(n):
        if n == 1:
            await second_done.wait()  # Finishes last; hangs if calls don't overlap
        else:
            second_done.set()
        return json.dumps({"n": n})

    recorder = Recorder()
    executor, llm = _executor(
        {"step": step}, [("step", {"n": 1}), ("step", {"n": 2})],
        bus=recorder.bus, parallel_tool_calls=True,
    )
    output = await asyncio.wait_for(executor.run("go"), timeout=2)
    assert [(r.tool_call_id, json.loads(r.content)["n"]) for r in _results(llm)] == [("c0", 1), ("c1", 2)]
    assert [c["input"]["n"] for c in output.metadata["tool_calls"]] == [1, 2]
    events = recorder.of(TOOL_RESULT)
    assert [e["id"] for e in events] == ["c1", "c0"]
    assert all(e["raw_result"] == e["input"] for e in events)


async def test_parallel_approvals_are_asked_in_order_before_anything_runs():
    log = []

    async def approve(request):
        log.append(f"ask {request.call.input['n']}")
        await asyncio.sleep(0)
        log.append(f"answer {request.call.input['n']}")
        return True

    async def step(n):
        log.append(f"run {n}")
        return "ok"

    executor, _ = _executor(
        {"step": step}, [("step", {"n": 1}), ("step", {"n": 2})],
        approve=approve, parallel_tool_calls=True, require_approval=["step"],
    )
    await executor.run("go")
    assert log == ["ask 1", "answer 1", "ask 2", "answer 2", "run 1", "run 2"]

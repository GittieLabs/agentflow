"""Following a run from the page."""
from __future__ import annotations

import asyncio
import contextlib
import json
import socket
import subprocess
import sys
import time

import httpx
import pytest

pytest.importorskip("uvicorn")
import uvicorn  # noqa: E402

from agentflow.project.runs import RunRecord  # noqa: E402
from agentflow.types import ToolCall  # noqa: E402
from tests.serving import SECRET, TOKEN, Page, make, outside, workflow  # noqa: E402, F401


@contextlib.asynccontextmanager
async def serving(project):
    """Run a real server, since pretend ones don't stream."""
    async with Page(project) as page:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config(page.app, log_level="warning"))
            task = asyncio.create_task(server.serve(sockets=[listener]))
            home = f"http://127.0.0.1:{port}"
            async with httpx.AsyncClient(base_url=home, headers={"Origin": home}, timeout=5) as real:
                while not server.started:
                    await asyncio.sleep(0.01)
                await real.post("/api/session", json={"token": TOKEN})
                page.real = real
                try:
                    yield page
                finally:
                    page.app.state.closing = True
                    server.should_exit = True
                    started = time.monotonic()
                    await task
                    page.took_to_stop = time.monotonic() - started


@contextlib.asynccontextmanager
async def following(page, run_id, after=None, last=None):
    """Yield an iterator of (type, id, data)."""
    params = {} if after is None else {"after": after}
    headers = {} if last is None else {"Last-Event-ID": str(last)}
    async with page.real.stream(
        "GET", f"/api/runs/{run_id}/stream", params=params, headers=headers
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")

        async def messages():
            message = {}
            async for line in response.aiter_lines():
                if line.startswith(":"):
                    continue
                if line:
                    name, _, value = line.partition(": ")
                    message[name] = value
                elif message:
                    yield message["event"], message.get("id"), json.loads(message["data"])
                    message = {}

        yield messages()


async def everything(page, run_id, **options):
    events, states = [], []
    async with following(page, run_id, **options) as messages:
        async for kind, last, data in messages:
            if kind == "events":
                assert last == str(data[-1]["seq"])
                events += data
            else:
                states.append(data)
    return events, states


async def test_finished_run_is_sent_whole_and_then_ends(make):
    async with serving(make()) as page:
        run_id = await page.start()
        await page.ended(run_id)
        events, states = await everything(page, run_id)
        assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
        assert events[-1]["type"] == "workflow_completed"
        [state] = states
        assert state["mine"] is False and state["approvals"] == []
        assert state["run"]["answer"] == "checker(writer(hi))"
        assert "messages" not in state["run"]["steps"]["draft"]


async def test_reconnecting_misses_and_repeats_nothing(make):
    carry_on = asyncio.Event()

    async def reply(system, message, rounds):
        if system.startswith("CHECKER"):
            await carry_on.wait()
        return "ok"

    async with serving(make(reply=reply)) as page:
        run_id = await page.start()
        seen = []
        async with following(page, run_id) as messages:
            async for kind, _, data in messages:
                if kind == "events":
                    seen += [event["seq"] for event in data]
                if len(seen) >= 3:
                    break
        carry_on.set()
        await page.ended(run_id)
        whole = [e["seq"] for e in (await everything(page, run_id))[0]]
        rest = [e["seq"] for e in (await everything(page, run_id, last=seen[-1], after=1))[0]]
        assert seen + rest == whole
        assert [e["seq"] for e in (await everything(page, run_id, after=4))[0]] == whole[4:]
        assert len((await everything(page, run_id, after="x"))[0]) == len(whole)


async def test_output_arrives_while_the_next_step_runs(make):
    async def reply(system, message, rounds):
        if system.startswith("CHECKER"):
            await asyncio.sleep(60)
        return "first draft"

    async with serving(make(reply=reply)) as page:
        run_id = await page.start()
        async with asyncio.timeout(5), following(page, run_id) as messages:
            async for kind, _, data in messages:
                if kind == "state" and data["run"]["steps"].get("check"):
                    assert data["run"]["steps"]["draft"]["output"] == "first draft"
                    assert data["mine"] is True and data["run"]["status"] == "running"
                    break
        await asyncio.sleep(0.5)
        assert page.project.runs.get(run_id).status == "running"  # Leaving didn't stop it


async def test_named_results_arrive_while_the_next_step_runs(make):
    carry_on = asyncio.Event()

    async def reply(system, message, rounds):
        if system.startswith("CHECKER"):
            await carry_on.wait()
        return '{"title": "Tea", "parts": ["a"]}' if system.startswith("WRITER") else "ok"

    agent = "---\nname: writer\nreturns: {title: text, parts: list}\n---\nWRITER"
    async with serving(make({"context/agents/writer.prompt.md": agent}, reply=reply)) as page:
        run_id = await page.start()
        async with following(page, run_id) as messages:
            async for kind, _, data in messages:
                if kind != "events" and data["run"]["steps"].get("draft", {}).get("results"):
                    assert data["run"]["status"] == "running"
                    assert data["run"]["steps"]["draft"]["results"] == [
                        {"name": "title", "value": "Tea"}, {"name": "parts", "value": ["a"]}]
                    break
        carry_on.set()
        await page.ended(run_id)


async def test_approvals_are_sent_whole_and_as_they_change(make):
    def reply(system, message, rounds):
        return ToolCall("c", "send", {"to": "x" * 100_000}) if rounds == 0 else "done"

    async with serving(make(workflow("one", "id: a, agent: sender"), reply)) as page:
        run_id = await page.start("one")
        async with asyncio.timeout(5), following(page, run_id) as messages:
            async for kind, _, data in messages:
                if kind == "state" and data["approvals"]:
                    [asked] = data["approvals"]
                    assert asked["input"] == {"to": "x" * 100_000}
                    await page.answer(run_id, asked["id"], approved=True)
                last = (kind, data)
        assert last[0] == "state" and last[1]["approvals"] == []
        assert last[1]["run"]["status"] == "completed"


async def test_huge_results_are_cut_but_kept_on_disk(make, tmp_path):
    files = {"tools/big.py": '''
from agentflow import tool

@tool
def big() -> str:
    """Big."""
    return "y" * 5_000_000
''', "context/agents/sender.prompt.md": "---\nname: sender\ntools: [big]\n---\nSENDER"}

    def reply(system, message, rounds):
        return ToolCall("c", "big", {}) if rounds == 0 else "z" * 50_000

    async with serving(make(files, reply)) as page:
        run_id = await page.start("sender", kind="agent")
        await page.ended(run_id)
        events, [state] = await everything(page, run_id)
        [result] = [event["data"] for event in events if event["type"] == "tool_result"]
        assert result["result"] == "y" * 20_000 + "… (4980000 more characters are in the run's folder)"
        assert "raw_result" not in result
        assert state["run"]["answer"] == "z" * 50_000  # What the person asked for is whole
        saved = tmp_path / ".agentflow" / "runs" / run_id / "events.jsonl"
        assert saved.stat().st_size > 5_000_000


async def test_many_events_come_in_batches(make):
    async with serving(make()) as page:
        record = RunRecord.new(kind="agent", target="writer", message="", variables={})
        page.project.runs.create(record)
        for number in range(450):
            page.project.runs.append_event(record.id, "x", {"number": number})
        record.status = "completed"
        page.project.runs.save(record)
        async with following(page, record.id) as messages:
            sizes = [len(data) async for kind, _, data in messages if kind == "events"]
        assert sizes == [200, 200, 50]


async def test_run_from_another_program_can_be_watched(make, tmp_path):
    code = f'''
import sys, time
from pathlib import Path
from agentflow.project.runs import RunRecord, RunStore
store = RunStore(Path({str(tmp_path / ".agentflow" / "runs")!r}), ())
record = RunRecord.new(kind="agent", target="writer", message="", variables={{}})
store.create(record)
print(record.id, flush=True)
for number in range(3):
    time.sleep(0.3)
    store.append_event(record.id, "x", {{}})
record.status = "completed"
store.save(record)
'''
    async with serving(make()) as page:
        other = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
        run_id = (await asyncio.to_thread(other.stdout.readline)).strip()
        assert (await page.post(f"/api/runs/{run_id}/stop")).status_code == 409
        async with asyncio.timeout(10):
            events, states = await everything(page, run_id)
        assert [event["seq"] for event in events] == [1, 2, 3]
        assert states[0]["run"]["status"] == "running" and not states[0]["mine"]
        assert states[-1]["run"]["status"] == "completed"
        assert other.wait(5) == 0


async def test_open_streams_do_not_hold_up_stopping(make):
    async def reply(system, message, rounds):
        await asyncio.sleep(60)

    async with serving(make(reply=reply)) as page:
        run_id = await page.start()
        follower = asyncio.create_task(everything(page, run_id))
        await asyncio.sleep(0.3)
        assert not follower.done()
    assert page.took_to_stop < 3
    follower.cancel()


async def test_secrets_are_hidden(make):
    async with serving(make(reply=lambda *args: f"key {SECRET}")) as page:
        run_id = await page.start("writer", kind="agent")
        await page.ended(run_id)
        assert SECRET not in json.dumps(await everything(page, run_id))

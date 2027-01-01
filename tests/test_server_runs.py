"""Starting, stopping and approving from the page."""
from __future__ import annotations

import asyncio
import importlib

import pytest

pytest.importorskip("starlette")

from agentflow.types import ToolCall  # noqa: E402
from tests.serving import SECRET, Page, make, outside, workflow  # noqa: E402, F401

BOTH_SEND = workflow("both", "id: a, agent: sender, mode: parallel", "id: b, agent: sender, mode: parallel")
ONE_SENDS = workflow("one", "id: a, agent: sender")


def sends(to="x@example.com"):
    def reply(system, message, rounds):
        return ToolCall("same-id", "send", {"to": to}) if rounds == 0 else "done"
    return reply


def sent(project):
    return importlib.import_module("tools.work").SENT


async def test_starting_a_run(make):
    async with Page(make()) as page:
        run_id = await page.start("report", "tea", topic="x")
        record = await page.ended(run_id)
        assert (record.status, record.message, record.variables) == (
            "completed", "tea", {"topic": "x"})
        [listed] = await page.listed()
        assert listed == {
            "id": run_id, "kind": "workflow", "target": "report", "message": "tea",
            "status": "completed", "started_at": record.started_at,
            "finished_at": record.finished_at, "waiting": 0, "unsaved": False,
        }
        agent = await page.ended(await page.start("writer", kind="agent"))
        assert agent.kind == "agent"


async def test_long_messages_are_cut_in_the_list(make):
    async with Page(make()) as page:
        await page.ended(await page.start(message="m" * 500))
        [listed] = await page.listed()
        assert listed["message"] == "m" * 199 + "…"


@pytest.mark.parametrize("change", [
    {"kind": "other"}, {"target": 1}, {"message": 1}, {"message": " \n"}, {"variables": []},
    {"variables": {"a": 1}}, {"message": None},
])
async def test_requests_that_make_no_sense(make, change):
    async with Page(make()) as page:
        body = {"kind": "workflow", "target": "report", "message": "hi", "variables": {}, **change}
        response = await page.post("/api/runs", **body)
        assert response.status_code == 422 and response.json()["message"]
        assert await page.listed() == []


async def test_problems_are_returned(make):
    async with Page(make()) as page:
        response = await page.post(
            "/api/runs", kind="workflow", target="reprot", message="hi", variables={})
        assert response.status_code == 422
        [problem] = response.json()["problems"]
        assert "reprot" in problem["message"] and "report" in problem["fix"]


async def test_two_steps_can_wait_at_once(make):
    async with Page(make(BOTH_SEND, sends())) as page:
        run_id = await page.start("both")
        first, second = await page.waiting(run_id, 2)
        assert first["id"] != second["id"] and {first["node"], second["node"]} == {"a", "b"}
        assert (first["tool"], first["label"], first["agent"], first["input"]) == (
            "send", "Send", "sender", {"to": "x@example.com"})
        assert (await page.listed())[0]["waiting"] == 2
        assert (await page.answer(run_id, first["id"], approved=True)).status_code == 204
        [left] = await page.waiting(run_id)
        assert left == second
        assert (await page.answer(run_id, second["id"], approved=False)).status_code == 204
        assert (await page.ended(run_id)).status == "completed"
        assert sent(page.project) == ["x@example.com"]


async def test_reason_for_denying_reaches_the_model(make):
    async with Page(make(ONE_SENDS, sends())) as page:
        run_id = await page.start("one")
        [asked] = await page.waiting(run_id)
        await page.answer(run_id, asked["id"], approved=False, reason="wrong person")
        await page.ended(run_id)
        [result] = page.project.fake.calls[-1]["messages"][-1].tool_results
        assert "wrong person" in result.content
        assert sent(page.project) == []


@pytest.mark.parametrize("body", [
    {"approved": "false"}, {"approved": "true"}, {"approved": 1}, {"approved": None}, {},
    {"approved": True, "reason": 1},
])
async def test_unclear_answers_are_refused(make, body):
    async with Page(make(ONE_SENDS, sends())) as page:
        run_id = await page.start("one")
        [asked] = await page.waiting(run_id)
        assert (await page.answer(run_id, asked["id"], **body)).status_code == 422
        await asyncio.sleep(0.05)
        assert await page.waiting(run_id) == [asked] and sent(page.project) == []


async def test_only_the_first_answer_counts(make):
    async with Page(make(ONE_SENDS, sends())) as page:
        run_id = await page.start("one")
        [asked] = await page.waiting(run_id)
        answers = await asyncio.gather(*(
            page.answer(run_id, asked["id"], approved=approved) for approved in (True, False)))
        assert sorted(answer.status_code for answer in answers) == [204, 409]
        await page.ended(run_id)
        assert len(sent(page.project)) == (1 if answers[0].status_code == 204 else 0)
        assert (await page.answer(run_id, asked["id"], approved=True)).status_code == 409


@pytest.mark.parametrize("how, status", [("stop", "cancelled"), ("close", "interrupted")])
async def test_ending_a_run_that_is_waiting(make, how, status):
    async with Page(make(ONE_SENDS, sends())) as page:
        run_id = await page.start("one")
        [asked] = await page.waiting(run_id)
        if how == "stop":
            assert (await page.post(f"/api/runs/{run_id}/stop")).status_code == 202
        else:
            await page.runs.close()
        assert (await page.ended(run_id)).status == status
        assert (await page.answer(run_id, asked["id"], approved=True)).status_code == 409
        assert (await page.listed())[0]["waiting"] == 0
        assert (await page.post(f"/api/runs/{run_id}/stop")).status_code == 409
        assert sent(page.project) == []


async def test_nothing_starts_once_closed(make):
    async with Page(make()) as page:
        await page.runs.close()
        response = await page.post(
            "/api/runs", kind="workflow", target="report", message="hi", variables={})
        assert response.status_code == 409


async def test_secrets_in_approvals_are_hidden_but_still_used(make):
    async with Page(make(ONE_SENDS, sends(to=SECRET))) as page:
        run_id = await page.start("one")
        [asked] = await page.waiting(run_id)
        assert asked["input"] == {"to": "[hidden]"}
        await page.answer(run_id, asked["id"], approved=True)
        await page.ended(run_id)
        assert sent(page.project) == [SECRET]


async def test_only_so_many_runs_at_once(make):
    async with Page(make(ONE_SENDS, sends())) as page:
        body = {"kind": "workflow", "target": "one", "message": "hi", "variables": {}}
        answers = await asyncio.gather(*(page.post("/api/runs", **body) for _ in range(11)))
        assert sorted(a.status_code for a in answers) == [201] * 10 + [409]
        assert "Stop one" in next(a for a in answers if a.status_code == 409).json()["message"]
        ids = [a.json()["id"] for a in answers if a.status_code == 201]
        await page.post(f"/api/runs/{ids[0]}/stop")
        await page.ended(ids[0])
        await page.start("one")


@pytest.mark.parametrize("run_id", ["20260101-000000-abcdef", "..%2F..%2Fetc", "x"])
async def test_unknown_runs(make, run_id):
    async with Page(make()) as page:
        assert (await page.post(f"/api/runs/{run_id}/stop")).status_code == 404
        assert (await page.answer(run_id, "x", approved=True)).status_code == 404
        assert (await page.client.get(f"/api/runs/{run_id}/stream")).status_code == 404

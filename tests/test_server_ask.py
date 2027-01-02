"""Asking the project from the page, and from the terminal."""
from __future__ import annotations

import asyncio
import json

import pytest

pytest.importorskip("starlette")

from agentflow import cli  # noqa: E402
from agentflow.project import Project, project as project_module  # noqa: E402
from agentflow.project.tools import MOST_TRIES  # noqa: E402
from tests.asking_example import ROUTER, SALES, SUPPORT, write  # noqa: E402
from tests.pretend import FakeModel  # noqa: E402
from tests.serving import Page, outside  # noqa: E402, F401


def goes_to(name, because="It fits."):
    return json.dumps({"because": because, "goes_to": name})


@pytest.fixture
def make(tmp_path, monkeypatch):
    def build(*answers, changes=None):
        waiting = list(answers)
        fake = FakeModel(lambda *sent: waiting.pop(0) if len(waiting) > 1 else waiting[0])
        monkeypatch.setattr(project_module, "create_provider", lambda *args: fake)
        project = Project(write(tmp_path, changes))
        project.fake = fake
        return project

    return build


# ── The page's server ────────────────────────────────────────────────────────


async def test_asking_from_the_page(make):
    async with Page(make(goes_to("support"), goes_to("refund"), "Done")) as page:
        response = await page.post("/api/runs", kind="ask", message="I was charged twice")
        assert response.status_code == 201
        record = await page.ended(response.json()["id"])
        assert (record.kind, record.target, record.answer) == ("agent", "refund", "Done")
        stream = (await page.client.get(f"/api/runs/{record.id}/stream")).text
        assert '"place_chosen"' in stream and '"asked"' in stream


async def test_stopping_while_it_chooses(make):
    project = make("x")

    async def forever():
        await asyncio.Event().wait()

    project.fake.reply = lambda *sent: forever()
    async with Page(project) as page:
        run_id = (await page.post("/api/runs", kind="ask", message="hi")).json()["id"]
        [listed] = await page.listed()
        assert (listed["kind"], listed["target"], listed["status"]) == ("ask", "", "running")
        assert (await page.post(f"/api/runs/{run_id}/stop")).status_code == 202
        assert (await page.ended(run_id)).status == "cancelled"


async def test_what_cannot_be_asked(make):
    async with Page(make(goes_to("support"))) as page:
        for wrong in ({"message": " "}, {}, {"message": "hi", "variables": {"a": 1}}):
            assert (await page.post("/api/runs", kind="ask", **wrong)).status_code == 422
        for wrong in ({"message": " "}, {}, {"message": 1}):
            assert (await page.post("/api/where", **wrong)).status_code == 422
        page.runs._limit = 0
        assert (await page.post("/api/runs", kind="ask", message="hi")).status_code == 409
        page.project._tries = MOST_TRIES
        assert (await page.post("/api/where", message="hi")).status_code == 409
        assert await page.listed() == []


async def test_where_it_goes(make):
    async with Page(make(goes_to("support"), goes_to("refund"))) as page:
        where = (await page.post("/api/where", message="hi")).json()
        assert where["to"] == {"kind": "agent", "name": "refund"}
        assert [step["name"] for step in where["steps"]] == ["support", "refund"]
        start = {"source": "file", "name": "router"}
        now = (await page.post("/api/edit/open", kind="router", start=start)).json()
        edit = {"kind": "router", "start": start, "hash": now["hash"], "changes": {
            "rules": [{"was": None, "words": ["hi"], "goes_to": "support", "written": None}]}}
        where = (await page.post("/api/where", message="hi", edit=edit)).json()
        assert where["steps"][0]["how"] == "rule"


async def test_read_only(make):
    async with Page(make(goes_to("support"), goes_to("refund")), read_only=True) as page:
        edit = {"kind": "router", "start": {"source": "file", "name": "router"}, "hash": "x", "changes": {}}
        assert (await page.post("/api/where", message="hi", edit=edit)).status_code == 403
        assert (await page.post("/api/where", message="hi")).status_code == 200


async def test_the_pages_of_domains(make):
    async with Page(make("x")) as page:
        shown = (await page.client.get("/api/config/domain/support")).json()
        assert shown["values"]["fallback"] == "answer" and shown["file"] == SUPPORT
        assert (await page.client.get(f"/api/config/domain/{SUPPORT}")).json() == shown
        assert (await page.client.get("/api/config/router/router")).json()["file"] == ROUTER
        for missing in ("domain/nothing", "router/other"):
            assert (await page.client.get(f"/api/config/{missing}")).status_code == 404
        described = (await page.client.get("/api/project")).json()
        assert [each["name"] for each in described["domains"]] == ["sales", "support"]


async def test_signing_in_is_needed(make):
    async with Page(make("x")) as page:
        page.client.cookies.clear()
        assert (await page.post("/api/where", message="hi")).status_code == 401
        assert (await page.post("/api/runs", kind="ask", message="hi")).status_code == 401
        assert (await page.client.get("/api/config/domain/support")).status_code == 401


# ── The terminal ─────────────────────────────────────────────────────────────


@pytest.fixture
def terminal(make, tmp_path, monkeypatch, capsys):
    def run(arguments, *answers, changes=None):
        make(*answers, changes=changes)
        monkeypatch.chdir(tmp_path)
        code = cli.main(arguments)
        return (code, *capsys.readouterr())

    return run


def test_asking_in_the_terminal(terminal):
    code, out, err = terminal(
        ["ask", "I was charged twice"], goes_to("support", "It's about a charge."),
        goes_to("refund", "They want\nit back \x1b[2K."), "Done")
    assert (code, out) == (0, "Done\n")
    lines = err.splitlines()
    assert lines[0] == 'Went to support: "It\'s about a charge."'
    assert lines[1] == 'Then to refund: "They want it back \\u001b[2K."'
    assert lines[2] == "refund: started"


def test_only_where_it_goes(terminal, tmp_path):
    code, out, err = terminal(
        ["ask", "--where", "hi"], goes_to("support", "A charge."), goes_to("refund", ""))
    assert (code, err) == (0, "") and not (tmp_path / ".agentflow").exists()
    assert out == 'Went to support: "A charge."\nThen to refund\n'


def test_how_each_choice_is_told(terminal):
    rule = "---\nfallback: answer\nroutingRules: [{if: \"'hi' in message\", routeTo: sales}]\n---\n"
    one = {ROUTER: rule, SALES: "---\nname: sales\ndescription: x\nagents: [answer]\n---\n"}
    assert terminal(["ask", "--where", "hi"], "x", changes=one)[1] == (
        "Went to sales: The message contains “hi”\nThen to answer, the only choice\n")
    assert terminal(["ask", "--where", "ho"], goes_to("None of these", "It's odd."), changes=one)[1] == (
        'Nothing fits, so to answer: "It\'s odd."\n')


def test_nobody_is_found(terminal):
    code, out, err = terminal(["ask", "--where", "hi"], goes_to("None of these"), changes={ROUTER: None})
    assert (code, out) == (1, 'Nothing fits: "It fits."\n')
    assert err == "Nothing here answers this message.\n"
    code, out, err = terminal(
        ["ask", "hi"], goes_to("None of these"), changes={ROUTER: "---\nname: r\n---\n"})
    assert (code, out) == (1, "") and "Nothing here answers this message." in err


def test_values_it_lacks(terminal):
    code, _, err = terminal(["ask", "hi"], goes_to("sales"), goes_to("quote"), "Done")
    assert code == 1 and "To run 'quote', fill in: currency." in err and "--var currency=" in err
    code, out, _ = terminal(
        ["ask", "hi", "--var", "currency=EUR"], goes_to("sales"), goes_to("quote"), "Done")
    assert (code, out) == (0, "Done\n")


def test_values_that_it_would_lack(terminal):
    quote = goes_to("sales"), goes_to("quote")
    code, out, err = terminal(["ask", "--where", "hi"], *quote)
    assert code == 1 and "Then to quote" in out
    assert err == "To run, it also needs currency. Give it with --var currency=...\n"
    code, _, err = terminal(["ask", "--where", "hi", "--var", "currency=EUR"], *quote)
    assert (code, err) == (0, "")


def test_without_domains(terminal):
    code, out, err = terminal(["ask", "hi"], "x", changes={SALES: None, SUPPORT: None})
    assert (code, out) == (2, "") and "This project has no domains. Make one first." in " ".join(err.split())

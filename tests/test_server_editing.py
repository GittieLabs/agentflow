"""Editing agents and shared text from the page."""
from __future__ import annotations

import pytest

pytest.importorskip("starlette")

from tests.serving import SECRET, Page, make, outside  # noqa: E402, F401

WRITER = "context/agents/writer.prompt.md"
FILE = {"source": "file", "name": "writer"}


async def opened(page, kind="agent", **start):
    return (await page.post("/api/edit/open", kind=kind, start=start or FILE)).json()


async def body(page, **changes):
    return {"kind": "agent", "start": FILE, "hash": (await opened(page))["hash"], "changes": changes}


async def test_changing_an_agent(make, tmp_path):
    async with Page(make()) as page:
        found = await opened(page)
        assert found["values"]["tools"] == ["search"] and found["used_by"][0]["name"] == "report"
        change = await body(page, description="Writes")
        preview = (await page.post("/api/edit/preview", **change)).json()
        assert ["added", "description: Writes"] in preview["files"][0]["lines"]
        assert not preview["blocked"] and preview["tries"][0]["name"] == "writer"
        assert (await page.post("/api/edit/save", **change)).json() == {"name": "writer"}
        assert "description: Writes" in (tmp_path / WRITER).read_text()
        again = await page.post("/api/edit/save", **change)
        assert again.status_code == 409 and "changed" in again.json()["message"]
        [version] = (await page.post("/api/edit/versions", kind="agent", name="writer")).json()["versions"]
        old = await opened(page, source="version", version=version["id"])
        assert "description" not in old["values"]


async def test_deleting_and_what_was_deleted(make):
    async with Page(make({"context/agents/spare.prompt.md": "---\nname: spare\n---\nHi"})) as page:
        used = await page.post("/api/edit/delete", kind="agent", name="writer",
                               hash=(await opened(page))["hash"])
        assert used.status_code == 422 and "report" in used.json()["message"]
        found = await opened(page, source="file", name="spare")
        gone = await page.post("/api/edit/delete", kind="agent", name="spare", hash=found["hash"])
        assert gone.status_code == 204
        [version] = (await page.post("/api/edit/versions")).json()["versions"]
        assert version["name"] == "spare"
        assert (await page.client.get("/api/project")).json()["deleted"] == [version]


async def test_choices_and_the_list_of_texts(make):
    async with Page(make()) as page:
        found = (await page.client.get("/api/edit/choices")).json()
        assert {tool["name"]: tool["always_asks"] for tool in found["tools"]} == {
            "search": False, "send": True}
        project = (await page.client.get("/api/project")).json()
        assert project["editing"] is None
        assert {"name": "shared/style.context.md", "label": "style", "used_by": ["writer"],
                "editable": True, "file": "context/shared/style.context.md", "git": None} in project["texts"]


async def test_mistakes(make):
    async with Page(make()) as page:
        blocked = await page.post("/api/edit/save", **await body(page, tools=["nothing"]))
        assert blocked.status_code == 422 and blocked.json()["problems"][0]["setting"] == "tools"
        for path, sent in (("open", {"kind": "agent", "start": {"source": "file", "name": "no"}}),
                           ("open", {"kind": "text", "start": {"source": "version", "version": "../.env"}}),
                           ("versions", {"kind": "agent", "name": "no"})):
            assert (await page.post(f"/api/edit/{path}", **sent)).status_code == 404


@pytest.mark.parametrize("wrong", [
    {"kind": "router"}, {"kind": ["agent"]}, {"start": None}, {"start": {"source": "x"}},
    {"start": {"source": "file", "name": 5}}, {"start": {"source": "file"}}, {"hash": 5},
    {"changes": None}, {"changes": []},
])
async def test_requests_that_make_no_sense(make, wrong):
    async with Page(make()) as page:
        sent = {**await body(page), **wrong}
        for path in ("preview", "save"):
            assert (await page.post(f"/api/edit/{path}", **sent)).status_code == 422
        run = await page.post("/api/runs", kind="agent", target="writer", message="hi",
                              variables={}, edit=sent)
        assert run.status_code == 422


@pytest.mark.parametrize("value", [None, 5, ["a", 1], {"a": 1}, "x", True, 1e999])
async def test_values_of_any_type_are_answered(make, value):
    async with Page(make()) as page:
        for field in ("name", "tools", "max_tokens", "max_seconds", "returns", "body", "model",
                      "other"):
            sent = await body(page)
            sent["changes"] = {field: value if value != 1e999 else 10**400}
            assert (await page.post("/api/edit/preview", **sent)).status_code == 200


async def test_secrets_never_leave(make):
    async with Page(make({WRITER: f"---\nname: writer\nnote: {SECRET}\n---\nUse {SECRET}"})) as page:
        change = await body(page, description="new")
        answers = [await page.post("/api/edit/open", kind="agent", start=FILE),
                   await page.post("/api/edit/preview", **change),
                   await page.client.get("/api/edit/choices")]
        assert all(a.status_code == 200 and SECRET not in a.text for a in answers)
    told = f"---\nname: writer\ndescription: Say {SECRET}\nmodel: {SECRET}\n---\nHi"
    async with Page(make({WRITER: told})) as page:
        answers = [await page.client.get("/api/project"), await page.client.get("/api/edit/choices")]
        assert all(a.status_code == 200 and SECRET not in a.text for a in answers)
        assert "[hidden]" not in str(answers[1].json()["models"])  # Nobody could choose it


async def test_trying_without_saving(make, tmp_path):
    async with Page(make()) as page:
        before = (tmp_path / WRITER).read_text()
        change = await body(page, body="TRIED {{topic}}")
        answer = await page.post("/api/runs", kind="agent", target="writer", message="hi",
                                 variables={"topic": "tea"}, edit=change)
        assert answer.status_code == 201
        record = await page.ended(answer.json()["id"])
        assert (record.answer, record.unsaved) == ("tried(hi)", True)
        assert (await page.listed())[0]["unsaved"] is True
        assert (tmp_path / WRITER).read_text() == before
        (tmp_path / WRITER).write_text("---\nname: writer\n---\nOther")
        late = await page.post("/api/runs", kind="agent", target="writer", message="hi",
                               variables={}, edit=change)
        assert late.status_code == 409


async def test_changing_what_an_agent_gives_back(make, tmp_path):
    row = {"name": "title", "was": None, "kind": "text", "about": "Short", "choices": [],
           "each": None, "optional": False}
    async with Page(make()) as page:
        wrong = await page.post("/api/edit/preview", **await body(page, returns=[{**row, "kind": "x"}]))
        assert wrong.json()["problems"][0]["setting"] == "returns.0.kind"
        saved = await page.post("/api/edit/save", **await body(page, returns=[row]))
        assert saved.status_code == 200 and "about: Short" in (tmp_path / WRITER).read_text()
        assert (await opened(page))["values"]["returns"] == [{**row, "was": "title"}]
        choices = (await page.client.get("/api/edit/choices")).json()
        assert choices["results"]["writer"] == [{"name": "title", "kind": "text", "choices": []}]
        assert choices["results"]["checker"] == []
        assert {each["name"]: each["results"] for each in choices["handlers"]} == dict.fromkeys(
            [each["name"] for each in choices["handlers"]])


async def test_when_editing_is_off(make, tmp_path):
    async with Page(make(), read_only=True) as page:
        assert (await page.client.get("/api/project")).json()["editing"] == "read-only"
        change = await body(page, description="new")
        for path, sent in (("preview", change), ("save", change),
                           ("delete", {"kind": "agent", "name": "writer", "hash": change["hash"]})):
            assert (await page.post(f"/api/edit/{path}", **sent)).status_code == 403
        tried = await page.post("/api/runs", kind="agent", target="writer", message="hi",
                                variables={}, edit=change)
        assert tried.status_code == 403
        assert await page.start("writer", kind="agent")


@pytest.mark.parametrize("path", ["open", "preview", "save", "delete", "versions"])
async def test_signing_in_and_this_page_are_needed(make, path):
    async with Page(make()) as page:
        other = await page.client.post(
            f"/api/edit/{path}", json={}, headers={"Origin": "http://evil.example"})
        assert other.status_code == 403
        page.client.cookies.clear()
        assert (await page.post(f"/api/edit/{path}")).status_code == 401


async def test_changing_a_workflow(make, tmp_path):
    async with Page(make()) as page:
        found = await opened(page, "workflow", source="file", name="report")
        assert [step["id"] for step in found["values"]["steps"]] == ["draft", "check"]
        change = {"kind": "workflow", "start": {"source": "file", "name": "report"},
                  "hash": found["hash"], "changes": {"steps": {"changed": {"check": {"when": "group"}}}}}
        preview = (await page.post("/api/edit/preview", **change)).json()
        assert not preview["blocked"] and preview["tries"][0]["name"] == "report"
        assert (await page.post("/api/edit/save", **change)).json() == {"name": "report"}
        [version] = (await page.post("/api/edit/versions", kind="workflow", name="report")).json()["versions"]
        now = await opened(page, "workflow", source="file", name="report")
        gone = await page.post("/api/edit/delete", kind="workflow", name="report", hash=now["hash"])
        assert gone.status_code == 204
        old = await opened(page, "workflow", source="version", version=version["id"])
        assert old["values"]["steps"][1]["when"] == "turn"


@pytest.mark.parametrize("value", [None, 5, "x", [], [[1]], {"a": 1}, {"added": [{"id": {}}]},
                                   {"changed": {"check": {"inputs": [{"name": [], "value": 1}]}}}])
async def test_steps_of_any_type_are_answered(make, value):
    async with Page(make()) as page:
        found = await opened(page, "workflow", source="file", name="report")
        answer = await page.post(
            "/api/edit/preview", kind="workflow", start={"source": "file", "name": "report"},
            hash=found["hash"], changes={"steps": value})
        assert answer.status_code == 200


async def test_one_of_two_with_the_same_name(make, tmp_path):
    second = "context/agents/second.prompt.md"
    async with Page(make({second: "---\nname: writer\ndescription: Another\n---\nHi"})) as page:
        found = (await page.client.get("/api/project")).json()["agents"]
        assert [each["address"] for each in found if each["name"] == "writer"] == [second, WRITER]
        details = await page.client.get(f"/api/config/agent/{second}")
        assert details.json()["description"] == "Another"
        assert (await page.client.get("/api/config/agent/agentflow.yaml")).status_code == 404
        one = await opened(page, source="file", name=second)
        assert (one["file"], one["same_name"]) == (second, [WRITER])
        gone = await page.post("/api/edit/delete", kind="agent", name=second, hash=one["hash"])
        assert gone.status_code == 204 and (tmp_path / WRITER).exists() and not (tmp_path / second).exists()

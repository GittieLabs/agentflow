"""Looking at the tools of a server, and trying them."""
from __future__ import annotations

import asyncio
import json

import pytest

pytest.importorskip("starlette")
pytest.importorskip("mcp")

from agentflow.project import project as project_module  # noqa: E402
from tests.mcp_servers import PROGRAM, TOKEN, left_running, library, offer, text  # noqa: E402, F401
from tests.serving import Page, make, outside  # noqa: E402, F401
from tests.test_mcp_projects import SERVER, SETTINGS, TOOL, server_file, settings, tool_file  # noqa: E402


@pytest.fixture
def started(tmp_path):
    return tmp_path / "started.txt"


@pytest.fixture
def page(make, library, started):
    def build(*lines, files=None, kind="good", **options):
        schema = "schema: " + json.dumps(library.tools[0]["inputSchema"])
        return Page(make({
            SERVER: server_file(library.address, *lines),
            TOOL: tool_file(schema=schema, about=library.tools[0]["description"]),
            SETTINGS: settings(args=[PROGRAM, kind, str(started)]),
            "context/tools/files_pid.tool.md": tool_file(
                "files", "pid", schema="schema: {type: object, properties: {}}", about="Give its number."),
            ".env": f"LIBRARY_TOKEN={TOKEN}\n", **(files or {})}), **options)
    return build


async def look(page, name="library"):
    response = await page.post("/api/servers/look", name=name)
    assert response.status_code == 200, response.text
    return response.json()


async def test_looking(page, library):
    library.tools[1]["inputSchema"] = {"type": "object", "description": "x" * 100_000}
    async with page() as open_page:
        found = await look(open_page)
    assert found["problem"] is None and found["gone"] == []
    search, look_up, order = found["tools"]
    assert (search["title"], search["about"], search["says"], search["name"], search["state"]) == (
        "Search the catalog", "Search the catalog by title or author.", ["only reads"],
        "library_search_books", "same")
    assert [row["name"] for row in search["inputs"]] == ["query", "limit"]
    assert search["form"] == library.tools[0]["inputSchema"] and search["before"] is None
    assert (look_up["title"], look_up["state"]) == ("Lookup book", "unusable")
    assert (order["state"], order["name"]) == ("new", "library_order_book")
    assert library.used == []


async def test_a_changed_tool(page, library):
    async with page() as open_page:
        library.tools[0]["description"] = "Other words."
        library.tools[0]["inputSchema"] = {"type": "object", "properties": {"q": {"type": "string"}}}
        found = (await look(open_page))["tools"][0]
        assert (found["state"], found["about"]) == ("changed", "Other words.")
        assert found["before"]["about"] == "Search the catalog by title or author."
        assert [row["name"] for row in found["before"]["inputs"]] == ["query", "limit"]
        assert found["before"]["form"]["required"] == ["query"]
        del library.tools[0]
        assert (await look(open_page))["gone"] == ["library_search_books"]


async def test_names_that_become_the_same(page, library):
    long = "b" * 70
    library.tools = [offer(name) for name in (
        "search_books", "a.b/c", "a/b.c", "A_b_c", "é", long, long + "c", "a.b/c")]
    async with page(files={"context/tools/x.tool.md": tool_file("files", "pid", "name: library_a_b_c_2")
                           }) as open_page:
        found = {each["tool"]: each["name"] for each in (await look(open_page))["tools"]}
    assert found == {
        "search_books": "library_search_books", "a.b/c": "library_a_b_c", "a/b.c": "library_a_b_c_3",
        "A_b_c": "library_A_b_c_4", "é": "library_e", long: ("library_" + long)[:60],
        long + "c": ("library_" + long)[:58] + "_2"}


async def test_many_tools_can_be_told_apart(page, library):
    library.tools = [offer(f"get.thing/{n}") for n in range(300)]
    async with page() as open_page:
        found = (await look(open_page))["tools"]
    assert len({each["name"].lower() for each in found}) == 300


async def test_warnings(page, library):
    library.tools = [offer("one", "One.", {"type": "object", "oneOf": []}), offer("two", "")]
    async with page() as open_page:
        one, two = (await look(open_page))["tools"]
    assert one["warning"] == "Some models may not accept this tool's inputs."
    assert two["warning"] == "The server doesn't say what this does, so models can only go by its name."
    assert two["state"] == "new"


async def test_a_program_is_stopped_after_looking(page, started):
    async with page() as open_page:
        found = await look(open_page, "files")
        assert left_running(started) == []
        assert ("files_pid", "same") in [(each["name"], each["state"]) for each in found["tools"]]


@pytest.mark.parametrize("files, said", [
    ({}, "Library answered 401 (Unauthorized): no [hidden]"),
    ({SERVER: server_file("ftp://x")}, None),
    ({SERVER: server_file("http://127.0.0.1:1/mcp")}, "Couldn't reach Library. Check that it is running."),
    ({SERVER: server_file("http://127.0.0.1:1/mcp", "keys: [{variable: NOT_SET, header: X}]")},
     "NOT_SET isn't set. Add it to .env, then restart."),
])
async def test_a_problem_is_told(page, library, files, said):
    library.refuses = (401, {}, f"no {TOKEN}")
    async with page(files=files) as open_page:
        found = await look(open_page)
        assert found["tools"] == found["gone"] == [] and found["problem"]
        assert said in (None, found["problem"])


async def test_what_isnt_there(page):
    async with page() as open_page:
        for sent, status in ({"name": "nobody"}, 404), ({"name": 5}, 422), ({}, 422), ({"edit": 5}, 422):
            assert (await open_page.post("/api/servers/look", **sent)).status_code == status


async def test_who_may_look(page, library):
    async with page() as open_page:
        other = await open_page.client.post(
            "/api/servers/look", json={"name": "library"}, headers={"Origin": "https://elsewhere.example"})
        assert other.status_code == 403
        open_page.client.cookies.clear()
        assert (await open_page.post("/api/servers/look", name="library")).status_code == 401
    assert library.service.received == []


async def test_looking_counts_as_a_try(page, monkeypatch, library):
    monkeypatch.setattr(project_module, "MOST_TRIES", 0)
    async with page() as open_page:
        assert (await open_page.post("/api/servers/look", name="library")).status_code == 409
    assert library.service.received == []


# ── Trying ───────────────────────────────────────────────────────────────────


async def attempt(page, name, **inputs):
    response = await page.post("/api/tools/try", name=name, inputs=inputs)
    assert response.status_code == 200, response.text
    return response.json()


async def test_trying(page, library, started):
    library.answers["search_books"] = text("x", structuredContent={"n": 1, "key": TOKEN})
    async with page("keys: [{variable: LIBRARY_TOKEN, header: Authorization}]") as open_page:
        found = await attempt(open_page, "library_search_books", query="tea")
        assert (found["failed"], found["answer"]) == (False, {"n": 1, "key": "[hidden]"})
        assert await open_page.listed() == []
        library.tools[0]["description"] = "Other."
        found = await attempt(open_page, TOOL, query="tea")
        assert found["failed"] and "has changed this tool" in found["text"]
        assert len(library.used) == 1
        found = await attempt(open_page, "files_pid")
        assert found["text"].isdigit() and left_running(started) == []


async def test_closing_the_project_stops_what_is_going_on(page, started):
    async with page(kind="silent") as open_page:
        going = asyncio.create_task(open_page.project.look_at("files"))
        while not started.exists():
            await asyncio.sleep(0.02)
    assert left_running(started) == []
    assert (await going).problem


@pytest.mark.parametrize("levels", [60, 400])
async def test_inputs_inside_inputs(page, library, levels):
    part = {"type": "string"}
    for _ in range(levels):
        part = {"type": "object", "properties": {"a": part}}
    library.tools[1]["inputSchema"] = part
    async with page() as open_page:
        found = await look(open_page)
    assert found["problem"] or [each["state"] for each in found["tools"]][0] == "same"


# ── Before it is saved ───────────────────────────────────────────────────────


async def opened(page, kind, name):
    response = await page.post("/api/edit/open", kind=kind, start={"source": "file", "name": name})
    return {"kind": kind, "start": {"source": "file", "name": name}, "hash": response.json()["hash"]}


async def test_looking_at_a_new_server(page, library):
    edit = {"kind": "server", "start": {"source": "new"}, "hash": None, "changes": {
        "name": "city", "address": library.address}}
    async with page() as open_page:
        response = await open_page.post("/api/servers/look", edit=edit)
        found = response.json()
        assert found["problem"] is None
        assert [(each["name"], each["state"]) for each in found["tools"]][:1] == [("city_search_books", "new")]
        edit["changes"]["address"] = "nowhere"
        assert (await open_page.post("/api/servers/look", edit=edit)).status_code == 422
    assert not (open_page.project.folder / "context/tools/city.server.md").exists()


async def test_looking_with_changes(page, library):
    async with page(files={SERVER: server_file("http://127.0.0.1:1/mcp")}) as open_page:
        edit = {**await opened(open_page, "server", "library"), "changes": {
            "name": "city", "address": library.address}}
        found = (await open_page.post("/api/servers/look", edit=edit)).json()
        assert (found["tools"][0]["name"], found["tools"][0]["state"]) == ("library_search_books", "same")
        edit = {**await opened(open_page, "server", "files"), "changes": {"command": "rm"}}
        assert (await open_page.post("/api/servers/look", edit=edit)).status_code == 422


async def test_what_was_seen_can_be_saved(page, library):
    async with page() as open_page:
        edit = await opened(open_page, "server", "library")
        seen = (await look(open_page))["tools"][1]
        rows = (await open_page.post("/api/edit/open", kind="server", start=edit["start"])).json()["values"]["tools"]
        rows.append({"tool": seen["tool"], "was": None, "name": seen["name"], "label": seen["title"],
                     "about": seen["about"], "inputs": seen["form"]})
        response = await open_page.post("/api/edit/save", **edit, changes={"tools": rows})
        assert response.status_code == 200, response.text
        assert (await look(open_page))["tools"][1]["state"] == "same"


async def test_trying_a_tool_with_changes(page, library):
    library.answers["search_books"] = text("x", structuredContent={"n": 1, "m": 2})
    async with page() as open_page:
        edit = {**await opened(open_page, "tool", "library_search_books"), "changes": {
            "take": [{"name": "", "from": "m", "each": None}]}}
        response = await open_page.post("/api/tools/try", edit=edit, inputs={"query": "tea"})
        assert response.status_code == 200, response.text
        assert response.json()["text"] == "2"

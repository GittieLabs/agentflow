"""What the page shows about servers and their tools, without connecting to them."""
from __future__ import annotations

import json
import sys

import pytest

pytest.importorskip("starlette")

from agentflow.project import checks, servers  # noqa: E402
from agentflow.project.editing import Edit, Start  # noqa: E402
from agentflow.project.tools import rows_in  # noqa: E402
from agentflow.tools._connect import Connections  # noqa: E402
from tests.serving import Page, make, outside  # noqa: E402, F401
from tests.test_mcp_projects import AGENT, KEY, SERVER, SETTINGS, TOOL, server_file, settings, tool_file  # noqa: E402
from tests.test_project_tools import agent  # noqa: E402

ADDRESS = "https://library.example/mcp"


@pytest.fixture(autouse=True)
def installed(monkeypatch):
    for module in checks, servers:
        monkeypatch.setattr(module, "mcp_problem", lambda: None)


@pytest.fixture
def ready(make):
    def build(files=None, *lines):
        return make({
            SERVER: server_file(ADDRESS, *lines) + "Notes for people.\n", TOOL: tool_file(),
            SETTINGS: settings(args=["--folder", "my files", f"--x={KEY}"]),
            "context/tools/read.tool.md": tool_file("files", "read_file", "approval: false"),
            AGENT: agent("library_search_books"), ".env": f"LIBRARY_TOKEN={KEY}\n", **(files or {})})
    return build


def test_every_server(ready):
    found = ready().describe().servers
    assert [(s.label, s.name, s.kind, s.address, s.file, s.tools, s.used_by) for s in found] == [
        ("Files", "files", "program", "files", SETTINGS, ["read"], []),
        ("Library", "library", "address", "library", SERVER, ["library_search_books"], ["finder"])]
    program, library = found
    assert library.place == ADDRESS and library.problems == []
    assert program.place == f"{sys.executable} --folder 'my files' --x=[hidden]"
    assert {p.setting for p in program.problems} == {"servers.files.args"}


def test_servers_with_mistakes_are_listed(ready):
    again = "context/tools/again.server.md"
    found = ready({again: "---\nname: library\n---\n"}).describe().servers
    both = [s for s in found if s.name == "library"]
    assert {(s.address, tuple(s.same_name), s.place) for s in both} == {
        (again, (SERVER,), ""), (SERVER, (again,), ADDRESS)}
    assert all(s.problems for s in both)


def test_a_servers_page(ready):
    page = ready(None, "keys: [{variable: LIBRARY_TOKEN, header: Authorization}, {variable: NOT_SET, query: k}]"
                 ).server_page("library")
    assert page.target.name == "library" and page.notes == "Notes for people." and page.install is None
    assert page.keys == [
        {"variable": "LIBRARY_TOKEN", "place": "header", "name": "Authorization", "problem": None},
        {"variable": "NOT_SET", "place": "query", "name": "k", "problem": "NOT_SET isn't set."}]
    assert page.tools == [{"name": "library_search_books", "label": "Library search books",
                           "tool": "search_books", "asks": True, "used_by": ["finder"],
                           "address": "library_search_books"}]


def test_a_programs_page(ready):
    page = ready({SETTINGS: settings(env=["LIBRARY_TOKEN", "NOT_SET"])}).server_page("files")
    assert page.keys == [
        {"variable": "LIBRARY_TOKEN", "place": "program", "name": "", "problem": None},
        {"variable": "NOT_SET", "place": "program", "name": "", "problem": "NOT_SET isn't set."}]
    assert [(t["name"], t["asks"]) for t in page.tools] == [("read", False)]


def test_a_tool_with_a_mistake_is_on_its_servers_page(ready):
    page = ready({TOOL: tool_file("library", "search_books", "approval: 'no'")}).server_page("library")
    assert [(t["name"], t["tool"], t["asks"]) for t in page.tools] == [
        ("library_search_books", "search_books", True)]


def test_a_tools_page_says_where_it_is_from(ready):
    page = ready().tool_page(TOOL)
    assert page.server == {"name": "library", "label": "Library", "address": "library"}
    assert page.calls == f"search_books at {ADDRESS}"
    assert [(row["name"], row["kind"]) for row in page.inputs] == [("query", "text")]
    assert ready().tool_page("search").server is None


DOCKER = 'FROM x\nRUN pip install "gittielabs-agentflow{}>=0.23.0" -r /tmp/r.txt\n'


@pytest.mark.parametrize("docker, line", [
    (None, "pip install 'gittielabs-agentflow[mcp]'"),
    ("FROM x\n", "pip install 'gittielabs-agentflow[mcp]'"),
    (DOCKER.format("[serve]"), 'RUN pip install "gittielabs-agentflow[serve,mcp]>=0.23.0" -r /tmp/r.txt'),
    (DOCKER.format(""), 'RUN pip install "gittielabs-agentflow[mcp]>=0.23.0" -r /tmp/r.txt'),
    (DOCKER.format("[serve, mcp]"), 'RUN pip install "gittielabs-agentflow[serve, mcp]>=0.23.0" -r /tmp/r.txt'),
])
def test_how_to_install_the_package(ready, docker, line, monkeypatch):
    monkeypatch.setattr(servers, "mcp_problem", lambda: ("No.", "Run: pip"))
    assert ready({"Dockerfile": docker} if docker else None).server_page("library").install == line


async def test_looking_without_the_package_says_the_same(ready, monkeypatch):
    missing = ("The mcp package isn't installed.", "Run: pip")
    monkeypatch.setattr(servers, "mcp_problem", lambda: missing)
    docker = {"Dockerfile": DOCKER.format("[serve]")}
    edit = Edit("server", Start("new"), None, {"name": "other", "label": "Other", "address": ADDRESS})
    async with ready(docker) as project:
        looked = [(await project.look_at("library")).problem, (await project.look_at("", edit)).problem]
        tried = await project.try_tool("library_search_books", {"query": "a"})
        assert tried.failed
        for problem in *looked, tried.text:
            assert problem == (
                "The mcp package isn't installed. Make this line in your Dockerfile say this, "
                "then run docker compose up --build: "
                'RUN pip install "gittielabs-agentflow[serve,mcp]>=0.23.0" -r /tmp/r.txt')
    async with ready({"Dockerfile": "FROM x\n"}) as project:
        assert (await project.look_at("library")).problem == (
            "The mcp package isn't installed. Run: pip install 'gittielabs-agentflow[mcp]'")


async def test_programs_that_each_share_a_name_with_a_file(ready, monkeypatch):
    """Each has its own page, and looking starts the one that is shown."""
    asked = []

    async def offered(self, server):
        asked.append((server.name, server.command))
        return []

    monkeypatch.setattr(Connections, "offered", offered)
    command = json.dumps(sys.executable)
    files = {f"context/tools/{name}.server.md": server_file(ADDRESS).replace("library", name, 1)
             for name in ("first", "second")}
    async with ready({**files, SETTINGS: "name: Helper\nprovider: google\nmodel: gemini-x\nservers:\n"
                      f"  first: {{command: {command}}}\n  second: {{command: {command}}}\n"}) as project:
        programs = [s for s in project.describe().servers if s.kind == "program"]
        assert [(s.name, s.address, len(s.same_name)) for s in programs] == [
            ("first", "first", 1), ("second", "second", 1)]
        for name in "first", "second":
            target = project.server_page(name).target
            assert (target.name, target.kind) == (name, "program")
            await project.look_at(name)
            assert project.server_page(f"context/tools/{name}.server.md").target.kind == "address"
    assert asked == [("first", sys.executable), ("second", sys.executable)]


async def test_over_the_web(ready):
    async with Page(ready()) as page:
        assert [s["name"] for s in (await page.client.get("/api/project")).json()["servers"]] == [
            "files", "library"]
        found = await page.client.get("/api/config/server/library")
        assert found.status_code == 200 and found.json()["target"]["place"] == ADDRESS
        assert (await page.client.get(f"/api/config/server/{SERVER}")).status_code == 200
        assert (await page.client.get("/api/config/server/nobody")).status_code == 404


def deep(levels):
    part = {"type": "string"}
    for _ in range(levels):
        part = {"type": "object", "properties": {"a": part}}
    return part


@pytest.mark.parametrize("part, kind", [
    (True, None), ({"type": ["string", "integer"]}, None), ({"type": ["string", "null"]}, "text"),
    ({"$ref": "#/$defs/A"}, None), ({"enum": [1, None]}, None), ({"enum": True}, None),
    ({"enum": ["a", "b"]}, "choice"), ({"anyOf": [True]}, None), ({"anyOf": True}, None),
    ({"type": {"a": 1}}, None), ({"type": "array", "items": True}, None), (deep(100), None),
    ({"description": ["x"], "type": "string"}, "text"),
])
def test_inputs_of_any_kind(part, kind, ready):
    row, = rows_in({"type": "object", "properties": {"a": part}, "required": True})
    assert (row["name"], row["kind"], row["optional"]) == ("a", kind, True)
    schema = "schema: " + json.dumps({"type": "object", "properties": {"a": part}})
    assert ready({TOOL: tool_file(schema=schema)}).tool_page(TOOL).inputs[0]["kind"] == kind

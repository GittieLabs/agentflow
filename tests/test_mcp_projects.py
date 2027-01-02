"""MCP servers and their tools in a project: checking and describing them, without connecting."""
from __future__ import annotations

import json
import sys

import pytest

pytest.importorskip("starlette")

from agentflow.project import checks  # noqa: E402
from tests.mcp_servers import PROGRAM  # noqa: E402
from tests.serving import make, outside  # noqa: E402, F401
from tests.test_project_tools import agent, problems  # noqa: E402

KEY = "long-library-key-1"
SERVER = "context/tools/library.server.md"
TOOL = "context/tools/library_search_books.tool.md"
AGENT = "context/agents/finder.prompt.md"
SETTINGS = "agentflow.yaml"
SCHEMA = "schema: {type: object, properties: {query: {type: string}}}"


def server_file(address="http://127.0.0.1:1/mcp", *lines):
    return "\n".join(["---", "label: Library", f"address: {address}", *lines, "---", ""])


def tool_file(server="library", tool="search_books", *lines, schema=SCHEMA, about="Search."):
    return "\n".join(["---", f"server: {server}", f"tool: {tool}", schema, *lines, "---", about, ""])


def settings(**program):
    return json.dumps({"name": "Helper", "provider": "google", "model": "gemini-x",
                       "servers": {"files": {"command": sys.executable, **program}}})


@pytest.fixture(autouse=True)
def installed(monkeypatch):
    monkeypatch.setattr(checks, "mcp_problem", lambda: None)


@pytest.fixture
def ready(make):
    def build(*lines, files=None, env=f"LIBRARY_TOKEN={KEY}\n", tools="library_search_books"):
        return make({SERVER: server_file("http://127.0.0.1:1/mcp", *lines), TOOL: tool_file(),
                     AGENT: agent(tools), ".env": env, **(files or {})})
    return build


WITH_KEY = "keys: [{variable: LIBRARY_TOKEN, header: Authorization}]"


def test_nothing_is_wrong(ready):
    project = ready(WITH_KEY, tools="library_search_books, files_read", files={
        SETTINGS: settings(args=["x"], env=["LIBRARY_TOKEN"]),
        "context/tools/files_read.tool.md": tool_file("files", "read")})
    assert problems(project) == problems(project, running=True) == []


@pytest.mark.parametrize("name, message, fix", [
    ("libary", "There is no server 'libary'.", "Did you mean 'library'?"),
    ("other", "There is no server 'other'.", "Use library."),
])
def test_a_server_that_doesnt_exist(ready, name, message, fix):
    found = ready(files={TOOL: tool_file(name)}).describe().problems
    assert (message, TOOL, "server", fix) in [(p.message, p.file, p.setting, p.fix) for p in found]


@pytest.mark.parametrize("text, setting, message", [
    ("---\nlabel: Library\n---\n", "address", "This setting is required."),
    ("---\naddress: https://x.example\ncommand: rm\n---\n", "command",
     "A program can only be set in agentflow.yaml."),
    (server_file("https://x.example/mcp", "keys: [{variable: LIBRARY_TOKEN}]"), "keys.0",
     "Say where the key goes."),
    (server_file() + f"Use {KEY}.", None, "This file has the value of a key in it."),
    ("---\na: [\n---\n", None, None),
])
def test_a_mistake_in_a_server(ready, text, setting, message):
    found = problems(ready(files={SERVER: text}))
    assert [p for p in found if p[0] == "error" and p[2] == SERVER and p[3] == setting
            and message in (None, p[1])], found
    assert KEY not in str(found)
    if message and setting:  # Its tools say where to look, rather than that there is no server
        assert ("error", f"The server 'library' has a mistake in {SERVER}.", TOOL, "server") in found
        assert "There is no server" not in str(found)


@pytest.mark.parametrize("text, setting", [
    ("---\nserver: library\n" + SCHEMA + "\n---\nA\n", "tool"),
    ("---\nserver: library\ntool: a\n---\nA\n", "schema"),
    (tool_file(schema="schema: [a]"), "schema"),
    (tool_file("library", "a", "approval: 'no'"), "approval"),
])
def test_a_mistake_in_a_tool(ready, text, setting):
    found = problems(ready(files={TOOL: text}))
    assert [p for p in found if (p[0], p[2], p[3]) == ("error", TOOL, setting)], found
    assert ("error", f"The tool 'library_search_books' has a mistake in {TOOL}.", AGENT, "tools") in found


def test_a_key_in_a_tools_description(ready):
    found = problems(ready(files={TOOL: tool_file(about=f"Say {KEY}.")}))
    assert ("error", "This file has the value of a key in it.", TOOL, None) in found


@pytest.mark.parametrize("files, where, setting", [
    ({"context/tools/b.server.md": "---\nname: library\naddress: https://x.example\n---\n"}, SERVER, "name"),
    ({"context/tools/b.server.md": "---\nname: Library\naddress: https://x.example\n---\n"}, SERVER, "name"),
    ({"context/tools/b.server.md": "---\nname: files\naddress: https://x.example\n---\n",
      SETTINGS: settings()}, "context/tools/b.server.md", "name"),
])
def test_two_servers_with_one_name(ready, files, where, setting):
    found = problems(ready(files=files))
    assert [p for p in found if (p[0], p[2], p[3]) == ("error", where, setting)
            and ("is also defined in" in p[1] or "same name as" in p[1])], found


def test_a_key_that_isnt_set(ready):
    project = ready(WITH_KEY, env="", tools="library_search_books, files_read", files={
        SETTINGS: settings(env=["FILES_TOKEN"]),
        "context/tools/files_read.tool.md": tool_file("files", "read")})
    expected = [("LIBRARY_TOKEN isn't set.", SERVER, "keys.0.variable"),
                ("FILES_TOKEN isn't set.", SETTINGS, "servers.files.env.0")]
    for running, severity in (False, "warning"), (True, "error"):
        assert sorted(problems(project, running)) == sorted((severity, *each) for each in expected)


@pytest.mark.parametrize("args, message", [
    (["--token", "sk-aaaaaaaaaaaaaaaaaaaaaaaa"], "looks like a key"), ([f"x{KEY}x"], "value of a key")])
def test_a_key_in_what_a_program_is_started_with(ready, args, message):
    found = problems(ready(files={SETTINGS: settings(args=args)}))
    assert [p for p in found if p[0] == "error" and message in p[1]
            and p[2:] == (SETTINGS, "servers.files.args")], found


async def test_without_the_package_only_its_agents_stop(ready, monkeypatch):
    monkeypatch.setattr(checks, "mcp_problem", lambda: ("It isn't installed.", "Run: pip"))
    async with ready() as project:
        found = project.describe()
        assert [(p.severity, p.file, p.fix) for p in found.problems if p.message == "It isn't installed."
                ] == [("error", SERVER, "Run: pip")]
        stopped = {each.name for each in found.agents if any(p.severity == "error" for p in each.problems)}
        assert stopped == {"finder"}


async def test_one_programs_mistake_stops_only_those_that_use_it(make):
    project = make({
        SETTINGS: json.dumps({"name": "H", "provider": "google", "model": "gemini-x", "servers": {
            "files": {"command": "a", "env": ["MISSING"]}, "other": {"command": "b"}}}),
        "context/tools/one.tool.md": tool_file("files", "read"),
        "context/tools/two.tool.md": tool_file("other", "read"),
        "context/agents/a.prompt.md": agent("one", name="a"),
        "context/agents/b.prompt.md": agent("two", name="b")})
    async with project:
        stopped = {each.name for each in project.describe().agents
                   if any(p.severity == "error" for p in each.problems)}
    assert stopped == {"a"}


async def test_looking_at_a_project_starts_nothing(ready, tmp_path):
    started = tmp_path / "started.txt"
    project = ready(tools="library_search_books, files_pid", files={
        SETTINGS: settings(args=[PROGRAM, "good", str(started)]),
        "context/tools/files_pid.tool.md": tool_file("files", "pid")})
    async with project:
        await project.check(setup=True)
        found = project.describe()
        page = project.tool_page("files_pid")
    assert not started.exists()
    assert [(t.label, t.name, t.kind, t.used_by, t.asks) for t in found.tools if t.kind == "server"] == [
        ("Files pid", "files_pid", "server", ["finder"], True),
        ("Library search books", "library_search_books", "server", ["finder"], True)]
    assert page.calls == "pid in a program on this computer (files)"
    assert found.tool_labels["files_pid"] == "Files pid"


def test_a_broken_tool_is_still_a_servers(ready):
    found = ready(files={TOOL: tool_file("nobody")}).describe()
    assert [t.kind for t in found.tools if t.file == TOOL] == ["server"]


def test_finding_a_server(ready):
    found = ready(files={SETTINGS: settings()})._inspect(running=False, variables=None)[2]
    assert found.files_for("server", "library") == ("library", [SERVER])
    assert found.files_for("server", SERVER) == ("library", [SERVER])
    assert found.files_for("server", "files") == ("files", [SETTINGS])
    with pytest.raises(KeyError):
        found.files_for("server", "nobody")
    assert SERVER in {each.file for each in found.files_used("agent", "finder") if each.kind == "server"}

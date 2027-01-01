"""Web service tools in a project: checking, running and describing them."""
from __future__ import annotations

import asyncio
import json
from dataclasses import asdict

import pytest

pytest.importorskip("starlette")

from agentflow import ProjectError, ToolApproval  # noqa: E402
from agentflow.types import ToolCall  # noqa: E402
from tests.service import service  # noqa: E402, F401
from tests.serving import Page, make, outside  # noqa: E402, F401

FILE = "context/tools/look_up.tool.md"
KEY = "demo-key-12345678"
AGENT = "context/agents/finder.prompt.md"


def tool_file(address, *lines, about="Looks it up."):
    return "\n".join(["---", "label: Look it up", f"address: {address}", *lines, "---", about, ""])


def agent(tools="look_up", *lines, name="finder"):
    return "\n".join(["---", f"name: {name}", f"tools: [{tools}]", *lines, "---", "FINDER", ""])


def using(call):
    """A model that uses a tool once, then says what it read."""
    def reply(system, message, rounds):
        return call if rounds == 0 else "done"
    return reply


CALL = ToolCall(id="1", name="look_up", input={"q": "tea"})
INPUT = ("inputs: {q: text}",)


@pytest.fixture
def ready(make, service):
    """Create a project where ``finder`` uses ``look_up`` once."""
    def build(*lines, files=None, agent_lines=(), env=f"WEATHER={KEY}\n", call=CALL, path="/find"):
        return make({
            FILE: tool_file(service.address + path, *INPUT, *lines),
            AGENT: agent("look_up", *agent_lines), ".env": env, **(files or {}),
        }, using(call))
    return build


async def run(project, approve=None, **options):
    async with project:
        started = await project.start("finder", "hi", kind="agent", approve=approve, **options)
        return await started.wait()


def read_by_model(project):
    """What the model was told that the tool gave back."""
    return [result.content for m in project.fake.calls[-1]["messages"]
            for result in m.tool_results or ()]


def problems(project, running=False):
    found = asyncio.run(project.check(running=running))
    return [(p.severity, p.message, p.file, p.setting) for p in found if "{{topic}}" not in p.message]


async def allow(request):
    allow.asked.append(request)
    return True


@pytest.fixture(autouse=True)
def nobody_asked_yet():
    allow.asked = []


# ── Checking ─────────────────────────────────────────────────────────────────


def test_a_good_tool(ready):
    assert problems(ready("keys: [{variable: WEATHER, header: X-Key}]")) == []


@pytest.mark.parametrize("lines, setting, message", [
    (["approval: 'no'"], "approval", "This has to be true or false."),
    (["keys: [{variable: WEATHER}]"], "keys.0", "Say where the key goes."),
    (["aproval: false"], "aproval", "There is no setting 'aproval'."),
    ([f"always: {{query: {{q2: {KEY}}}}}"], None, "This file has the value of a key in it."),
])
def test_a_mistake_in_a_tool(lines, setting, message, ready):
    found = problems(ready(*lines, env=f"SOME_KEY={KEY}\nWEATHER={KEY}\n"))
    assert ("error", message, FILE, setting) in found
    assert KEY not in str(found)


def test_an_agent_that_uses_a_tool_with_a_mistake(ready):
    found = problems(ready("seconds: 0"))
    assert ("error", f"The tool 'look_up' has a mistake in {FILE}.", AGENT, "tools") in found
    assert "There is no tool" not in str(found)


def test_an_unreadable_tool(ready):
    found = problems(ready(files={FILE: "---\na: [\n---\n"}))
    assert {(severity, file) for severity, _, file, _ in found} == {("error", FILE), ("error", AGENT)}


def test_a_key_that_isnt_set(ready):
    project = ready("keys: [{variable: WEATHER, header: X-Key}]", env="")
    assert problems(project) == [("warning", "WEATHER isn't set.", FILE, "keys.0.variable")]
    assert problems(project, running=True) == [("error", "WEATHER isn't set.", FILE, "keys.0.variable")]


@pytest.mark.parametrize("file, text, other, message", [
    ("context/tools/again.tool.md", "name: look_up", "context/tools/again.tool.md", "is also defined in"),
    ("context/tools/Look_Up.tool.md", "name: Look_Up2", None, None),
    ("context/tools/a.tool.md", "name: LOOK_UP", "context/tools/look_up.tool.md",
     "has the same name as 'LOOK_UP'"),
    ("context/tools/work.tool.md", "name: search", "context/tools/work.tool.md",
     "'search' is also defined in tools/work.py."),
    ("context/tools/work.tool.md", "name: Search", "context/tools/work.tool.md",
     "has the same name as 'search' in tools/work.py"),
])
def test_two_with_one_name(file, text, other, message, ready):
    path = file.replace("Look_Up", "other")
    found = problems(ready(files={path: tool_file("https://x.example", text)}))
    if message is None:
        assert found == []
    else:
        assert any(p[2] in (other, FILE) and message in p[1] and p[3] == "name" for p in found), found


async def test_the_name_of_a_tool_from_setup(ready):
    setup = ("from contextlib import asynccontextmanager\nfrom agentflow import ToolRegistry\n"
             "@asynccontextmanager\nasync def setup(project):\n    tools = ToolRegistry()\n"
             "    async def call(**values): return 'x'\n"
             "    tools.add_tool('look_up', call, 'From setup.')\n"
             "    project.add_tools(tools)\n    yield\n")
    async with ready(files={"project.py": setup}) as project:
        found = [p.message for p in project.describe().problems]
        assert "The tool 'look_up' is also defined in project.py." in found
        with pytest.raises(ProjectError):
            await project.start("finder", "hi", kind="agent")


# ── Running ──────────────────────────────────────────────────────────────────


async def test_an_agent_uses_it(ready, service):
    service.answer = {"a": {"b": "green"}}
    project = ready("take: a.b", "approval: false")
    record = await run(project)
    assert (record.status, record.answer) == ("completed", "done")
    assert read_by_model(project) == ["green"]
    assert service.last.query == [("q", "tea")]


@pytest.mark.parametrize("line", [[], ["approval: true"]])
async def test_it_asks_unless_told_otherwise(line, ready, service):
    project = ready(*line)
    record = await run(project)
    assert "nobody was there to give it" in read_by_model(project)[0]
    assert service.received == [] and record.status == "completed"
    await run(project, approve=allow)
    assert len(service.received) == 1
    request, = allow.asked
    assert (request.label, request.calls) == ("Look it up", f"GET {service.address}/find")


async def test_an_agent_can_ask_for_more(ready, service):
    await run(ready("approval: false", agent_lines=["require_approval: [look_up]"]))
    assert service.received == []


@pytest.mark.parametrize("line", ["approval: 'no'", "approval: 0", "approval: null", "aproval: false"])
async def test_a_mistaken_approval_stops_the_run(line, ready, service):
    with pytest.raises(ProjectError):
        await run(ready(line), approve=allow)
    assert service.received == []


@pytest.mark.parametrize("change", ["edited", "deleted", "renamed"])
async def test_a_run_keeps_the_tool_it_started_with(change, ready, service, tmp_path):
    path = tmp_path / FILE

    async def approve(request):
        seen.append(request.calls)
        if change == "renamed":
            path.rename(path.with_name("other.tool.md"))
        elif change == "deleted":
            path.unlink()
        else:
            path.write_text(tool_file("http://127.0.0.1:1/wrong", *INPUT))
        return ToolApproval(True)

    seen = []
    project = ready()
    await run(project, approve=approve)
    assert seen == [f"GET {service.address}/find"]
    assert service.last.path == "/find?q=tea"


async def test_the_next_run_uses_the_new_file(ready, service, tmp_path):
    project = ready("approval: false")
    async with project:
        for path in ("/find", "/new"):
            (tmp_path / FILE).write_text(tool_file(service.address + path, *INPUT, "approval: false"))
            await (await project.start("finder", "hi", kind="agent")).wait()
    assert [each.path for each in service.received] == ["/find?q=tea", "/new?q=tea"]


async def test_a_key_is_in_nothing_that_is_kept(ready, service, tmp_path, caplog):
    caplog.set_level("DEBUG")
    service.answer = (403, {}, f"{KEY} is wrong")
    project = ready("keys: [{variable: WEATHER, query: key}]", "approval: false")
    record = await run(project)
    assert service.last.query == [("q", "tea"), ("key", KEY)]
    assert "answered 403 (Forbidden): [hidden] is wrong" in read_by_model(project)[0]
    assert KEY not in json.dumps(asdict(record)) + caplog.text + str(project.fake.calls)
    for path in (tmp_path / ".agentflow").rglob("*"):
        assert path.is_dir() or KEY not in path.read_text()


async def test_a_missing_key_stops_only_agents_that_use_it(ready):
    project = ready("keys: [{variable: NOT_SET, header: X-Key}]")
    with pytest.raises(ProjectError) as caught:
        await run(project)
    assert [p.message for p in caught.value.problems] == ["NOT_SET isn't set."]
    async with project:
        assert (await (await project.start("checker", "hi", kind="agent")).wait()).status == "completed"


async def test_a_wrong_input_is_told_to_the_model(ready, service):
    project = ready("approval: false", call=ToolCall(id="1", name="look_up", input={"x": 1}))
    await run(project)
    assert read_by_model(project) == ["Tool error: `x` isn't one of its inputs. It takes q."]


async def test_beside_python_tools(ready):
    project = ready(files={AGENT: agent("look_up, search")}, call=ToolCall(
        id="1", name="search", input={"query": "x"}))
    await run(project)
    assert read_by_model(project) == ["found x"]
    assert sorted(project.fake.calls[0]["tools"]) == ["look_up", "search"]


async def test_without_tool_files_nothing_is_different(make):
    project = make()
    async with project:
        found = project._inspect(running=True, variables=None)[2]
        assert project._registry_for(found) is project._setup.registry


async def test_the_card_on_the_page(ready, service):
    async with Page(ready()) as page:
        run_id = await page.start("finder", kind="agent")
        approval, = await page.waiting(run_id)
        assert (approval["label"], approval["calls"]) == (
            "Look it up", f"GET {service.address}/find")
        await page.post(f"/api/runs/{run_id}/approvals/{approval['id']}", approved=True)
        await page.runs.get(run_id).run.wait()
    assert len(service.received) == 1


# ── Describing ───────────────────────────────────────────────────────────────


def test_every_tool_and_who_uses_it(ready):
    found = ready(files={
        "context/tools/bad.tool.md": "---\nlabel: Bad one\n---\n",
        "context/agents/two.prompt.md": agent("look_up, search", name="two"),
    }).describe()
    assert [(t.label, t.name, t.kind, t.used_by, t.asks) for t in found.tools] == [
        ("Bad one", "bad", "web", [], True),
        ("Look it up", "look_up", "web", ["finder", "two"], True),
        ("Search", "search", "python", ["sender", "two", "writer"], False),
        ("Send", "send", "python", ["sender"], True),
    ]
    bad, look_up, search, _ = found.tools
    assert (look_up.file, look_up.address, search.file) == (FILE, "look_up", "tools/work.py")
    assert look_up.description == "Looks it up." and look_up.problems == []
    assert {p.setting for p in bad.problems} == {"address", None}
    assert found.tool_labels["look_up"] == "Look it up"


def test_two_files_with_one_name_are_both_listed(ready):
    again = "context/tools/again.tool.md"
    found = ready(files={again: tool_file("https://x.example", "name: look_up")}).describe()
    both = [t for t in found.tools if t.name == "look_up"]
    assert [(t.address, t.same_name) for t in both] == [(again, [FILE]), (FILE, [again])]


def test_a_tools_page(ready, service):
    project = ready(
        "always: {query: {units: metric}, headers: {X-A: b}}",
        "keys: [{variable: WEATHER, header: X-Key, before: 'Token '}, {variable: NONE, query: k}]",
        "take: {temp: current.t, all: {from: rows, each: {title: t}}}")
    page = project.tool_page("look_up")
    assert page.target.name == "look_up"
    assert page.inputs == [{"name": "q", "kind": "text", "about": "", "choices": [], "optional": False,
                            "each": None, "to": "query", "sent_as": "q"}]
    assert page.calls == f"GET {service.address}/find"
    assert page.always == [{"place": "query", "name": "units", "value": "metric"},
                           {"place": "header", "name": "X-A", "value": "b"}]
    assert page.keys == [
        {"variable": "WEATHER", "place": "header", "name": "X-Key", "problem": None},
        {"variable": "NONE", "place": "query", "name": "k", "problem": "NONE isn't set."}]
    assert page.gives_back == [
        {"name": "temp", "from": "current.t", "each": None},
        {"name": "all", "from": "rows", "each": [{"name": "title", "from": "t"}]}]
    assert page.form["required"] == ["q"]
    assert KEY not in repr(page)


def test_a_python_tools_page(ready):
    page = ready(files={"tools/more.py": '''
from typing import Annotated, Literal
from agentflow import tool

@tool
def more(a: Annotated[str, "What"], b: int = 3, c: Literal["x", "y"] = "x", d: bool = False,
         e: list[str] | None = None, f: dict | None = None) -> str:
    """More."""
'''}).tool_page("more")
    assert page.target.file == "tools/more.py"
    assert [(i["name"], i["kind"], i["about"], i["optional"], i["choices"]) for i in page.inputs] == [
        ("a", "text", "What", False, []), ("b", "number", "", True, []),
        ("c", "choice", "", True, ["x", "y"]), ("d", "yes or no", "", True, []),
        ("e", "list", "", True, []), ("f", None, "", True, [])]
    assert (page.calls, page.keys, page.gives_back, page.always) == (None, [], None, [])


def test_a_page_of_a_tool_with_a_mistake(ready):
    page = ready("seconds: 0").tool_page("look_up")
    assert page.target.problems[0].setting == "seconds"
    assert (page.inputs, page.calls) == (None, None)


def test_a_page_that_isnt_there(ready):
    with pytest.raises(KeyError):
        ready().tool_page("nope")


async def test_pages_from_the_server(ready):
    async with Page(ready()) as page:
        found = (await page.client.get("/api/config/tool/look_up")).json()
        assert found["target"]["used_by"] == ["finder"]
        assert (await page.client.get(f"/api/config/tool/{FILE}")).json()["target"]["name"] == "look_up"
        assert (await page.client.get("/api/config/tool/nope")).status_code == 404
        listed = (await page.client.get("/api/project")).json()["tools"]
        assert [each["name"] for each in listed] == ["look_up", "search", "send"]


def test_an_agents_page_shows_it(ready):
    tool, = ready().details("agent", "finder").tools
    assert (tool.label, tool.description, tool.needs_approval, tool.found) == (
        "Look it up", "Looks it up.", True, True)
    tool, = ready("approval: false").details("agent", "finder").tools
    assert tool.needs_approval is False

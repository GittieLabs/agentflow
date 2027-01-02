"""Running projects."""
from __future__ import annotations

import asyncio
import json
import re
from datetime import date

import pytest

import agentflow
from agentflow import Project, ProjectError, events
from agentflow.project import models, project as project_module
from agentflow.agent.tool_runner import ToolApproval
from agentflow.project.editing import Edit, Start
from agentflow.project.runs import RunRecord
from agentflow.transcript import messages_from_json
from agentflow.types import AgentResponse, ToolCall
from tests.pretend import FILES, REPORT, SECRET, FakeModel, plainly, workflow

@pytest.fixture(autouse=True)
def outside(monkeypatch):
    monkeypatch.setattr(models, "is_installed", lambda provider_type: True)
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)


@pytest.fixture
def make(tmp_path, monkeypatch):
    """Create a project whose models all reply with a function."""
    def build(files=None, reply=plainly):
        for name, text in {**FILES, **REPORT, **(files or {})}.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        fake = FakeModel(reply)
        fake.created = []

        def create(provider, model, settings, env):
            fake.created.append((provider, model))
            return fake

        monkeypatch.setattr(project_module, "create_provider", create)
        project = Project(tmp_path)
        project.fake = fake
        return project

    return build


async def run(project, target="report", message="hi", **options):
    async with project:
        return await (await project.start(target, message, **options)).wait()


# ── A whole run ──────────────────────────────────────────────────────────────


async def test_workflow_runs_and_is_recorded(make):
    def reply(system, message, rounds):
        if system.startswith("WRITER") and rounds == 0:
            return ToolCall("c1", "search", {"query": "x"})
        return plainly(system, message, rounds)

    project = make(reply=reply)
    record = await run(project)
    assert (record.status, record.answer, record.error) == ("completed", "checker(writer(hi))", None)
    assert record.tokens == {"input_tokens": 30, "output_tokens": 6, "thinking_tokens": 3}
    assert record.finished_at

    saved = project.runs.get(record.id)
    assert saved.answer == record.answer
    draft = saved.steps["draft"]
    assert (draft["status"], draft["input"], draft["output"]) == ("completed", "hi", "writer(hi)")
    assert draft["tokens"]["input_tokens"] == 20
    assert messages_from_json(draft["messages"])[2].tool_results[0].content == "found x"


async def test_several_final_steps_are_each_given_a_heading(make):
    project = make(workflow("two", "id: a, agent: writer, next: [b, c]",
                            "id: b, agent: checker, inputs: {message: a.text}",
                            "id: c, agent: sender, inputs: {message: a.text}"))
    answer = (await run(project, "two")).answer
    assert answer == "## b\n\nchecker(writer(hi))\n\n## c\n\nsender(writer(hi))"


async def test_one_agent_by_itself(make):
    record = await run(make(), "writer", kind="agent")
    assert (record.kind, record.status, record.answer) == ("agent", "completed", "writer(hi)")
    assert list(record.steps) == ["writer"]


async def test_repeated_steps_are_recorded(make):
    project = make(workflow(
        "each", "id: list, handler: split, next: go",
        "id: go, agent: checker, foreach: list.artifacts.items, inputs: {message: __loop__.text}",
    ))
    record = await run(project, "each", "a,b")
    step = record.steps["go"]
    assert [(i["input"], i["output"]) for i in step["iterations"]] == [
        ("a", "checker(a)"), ("b", "checker(b)"),
    ]
    assert messages_from_json(step["iterations"][1]["messages"])[0].content == "b"
    assert step["tokens"]["input_tokens"] == 20
    assert record.steps["list"]["output"] == "a,b"


PLANNER = {"context/agents/writer.prompt.md": """---
name: writer
returns:
  title: text
  verdict: {kind: choice, choices: [ready, not yet]}
  short: {kind: yes or no}
  words: number
  tags: list
  sections: {kind: list, each: {heading: text, words: number}}
  note: {kind: text, optional: true}
---
WRITER
"""}
PLANNED = {
    "title": "Tea", "verdict": "ready", "short": False, "words": 1.5, "tags": ["a", "b"],
    "sections": [{"heading": "Leaves", "words": 3}], "note": None,
}


def planning(system, message, rounds):
    return json.dumps(PLANNED) if system.startswith("WRITER") else plainly(system, message, rounds)


async def test_named_results_are_kept_with_the_run(make):
    project = make(PLANNER, reply=planning)
    record = await run(project)
    rows = [{"name": name, "value": value} for name, value in PLANNED.items()]
    for steps in (record.steps, project.runs.get(record.id).steps):
        assert steps["draft"]["results"] == rows
        assert steps["draft"]["lists"] == ["sections", "tags"]
        assert steps["check"]["results"] == []
    assert record.steps["draft"]["output"].startswith("title: Tea\n\nverdict: ready")


async def test_a_functions_named_results_are_kept(make):
    project = make({**workflow("made", "id: a, handler: count"), "tools/count.py": """
from agentflow import NodeOutput, handler

@handler(returns={"parts": list[str]})
def count(message, prior_outputs):
    return NodeOutput("a", "", "done", artifacts={"parts": ["x"], "other": [1]})
"""})
    record = await run(project, "made")
    assert record.steps["a"]["results"] == [{"name": "parts", "value": ["x"]}]
    assert record.steps["a"]["lists"] == ["other", "parts"]


async def test_steps_without_named_results(make):
    project = make({**PLANNER, **workflow(
        "each", "id: list, handler: split, next: go",
        "id: go, agent: writer, foreach: list.artifacts.items, inputs: {message: __loop__.text}")},
        reply=planning)
    record = await run(project, "each", "a,b")
    assert record.status == "completed"
    assert [step["results"] for step in record.steps.values()] == [[], []]  # One says nothing

    project.fake.reply = lambda system, message, rounds: "no"
    record = await run(project)
    assert record.steps["draft"]["status"] == "failed" and record.steps["draft"]["results"] == []


async def test_secrets_in_named_results_are_hidden(make, tmp_path):
    values = {**PLANNED, "title": f"x {SECRET}", "verdict": SECRET, "tags": [SECRET],
              "sections": [{"heading": SECRET, "words": 1}]}
    agent = PLANNER["context/agents/writer.prompt.md"].replace("not yet", SECRET)
    project = make({"context/agents/writer.prompt.md": agent}, reply=lambda system, message, rounds: (
        json.dumps(values) if system.startswith("WRITER") else plainly(system, message, rounds)))
    record = await run(project)
    kept = {row["name"]: row["value"] for row in project.runs.get(record.id).steps["draft"]["results"]}
    assert (kept["title"], kept["verdict"], kept["tags"]) == ("x [hidden]", "[hidden]", ["[hidden]"])
    assert kept["sections"] == [{"heading": "[hidden]", "words": 1}]
    files = [path for path in (tmp_path / ".agentflow").rglob("*") if path.is_file()]
    assert not [path for path in files if SECRET in path.read_text()]


# ── What agents are given ────────────────────────────────────────────────────


async def test_agents_get_only_the_tools_they_list(make):
    project = make()
    await run(project)
    assert project.fake.sent_to("WRITER")[0]["tools"] == ["search"]
    assert project.fake.sent_to("CHECKER")[0]["tools"] == []


async def test_names_are_filled_in_everywhere(make):
    project = make()
    await run(project, variables={"topic": "tea"})
    today = date.today().isoformat()
    system = project.fake.sent_to("WRITER")[0]["system"]
    assert system == f"WRITER on {today} about tea.\n\n---\nSTYLE tea {today}"


async def test_conditional_context_sees_the_original_message_and_variables(make):
    project = make(reply=lambda system, message, rounds: "unrelated")
    await run(project, message="write a blog post", variables={"tone": "formal"})
    system = project.fake.sent_to("CHECKER")[0]["system"]
    assert "BLOG RULES" in system and "FORMAL RULES" in system


async def test_later_steps_see_earlier_summaries(make):
    project = make()
    await run(project)
    assert "## Session Context\nwriter(hi)" in project.fake.sent_to("CHECKER")[0]["system"]


async def test_one_connection_per_model(make):
    project = make({
        "context/agents/checker.prompt.md": "---\nname: checker\nmodel: gemini-y\n---\nCHECKER",
    })
    async with project:
        for _ in range(2):
            await (await project.start("report", "hi")).wait()
        await (await project.start("sender", "hi", kind="agent")).wait()
    assert sorted(project.fake.created) == [("google", "gemini-x"), ("google", "gemini-y")]


# ── Approval ─────────────────────────────────────────────────────────────────


def send_once(system, message, rounds):
    return ToolCall("c1", "send", {"to": "me"}) if rounds == 0 else "done"


async def test_tool_that_needs_approval_always_asks(make):
    asked = []

    async def approve(request):
        asked.append((request.call.name, request.call.input))
        return True

    project = make(reply=send_once)
    record = await run(project, "sender", kind="agent", approve=approve)
    assert asked == [("send", {"to": "me"})]
    assert messages_from_json(record.steps["sender"]["messages"])[2].tool_results[0].content == "sent"


async def test_without_anyone_to_ask_the_tool_is_denied(make):
    record = await run(make(reply=send_once), "sender", kind="agent")
    result = messages_from_json(record.steps["sender"]["messages"])[2].tool_results[0]
    assert result.is_error and "Denied" in result.content
    assert record.status == "completed"


# ── Secrets ──────────────────────────────────────────────────────────────────


async def test_secrets_reach_the_next_step_but_not_the_disk(make, tmp_path):
    def reply(system, message, rounds):
        return f"key {SECRET}" if system.startswith("WRITER") else "ok"

    project = make(reply=reply)
    record = await run(project)
    assert project.fake.sent_to("CHECKER")[0]["message"] == f"key {SECRET}"
    files = [path for path in (tmp_path / ".agentflow").rglob("*") if path.is_file()]
    assert any(path.name.endswith("_summary.md") for path in files)
    assert not [path for path in files if SECRET in path.read_text()]
    assert project.runs.get(record.id).steps["draft"]["output"] == "key [hidden]"


async def test_key_with_an_unusual_name_is_hidden(make, monkeypatch):
    monkeypatch.setenv("ODD", "another-secret")
    project = make({"agentflow.yaml": FILES["agentflow.yaml"]
                    + "providers:\n  x: {type: openai, api_key_env: ODD}\n"},
                   reply=lambda *_: "another-secret")
    record = await run(project)
    assert project.runs.get(record.id).answer == "[hidden]"


# ── How runs end ─────────────────────────────────────────────────────────────


async def test_failed_step_that_does_not_stop_the_workflow(make):
    project = make(workflow("w", "id: a, handler: broken, next: b",
                            "id: b, agent: checker, inputs: {message: a.text}"))
    record = await run(project, "w")
    assert record.status == "completed_with_errors"
    assert (record.steps["a"]["status"], record.steps["a"]["error"]) == ("failed", "it broke")
    assert record.steps["b"]["status"] == "completed"


async def test_failed_step_that_stops_the_workflow(make):
    project = make(workflow("w", "id: a, agent: writer, next: b",
                            "id: b, handler: broken, on_error: abort, inputs: {message: a.text}"))
    record = await run(project, "w")
    assert (record.status, record.answer) == ("failed", "")
    assert record.error == "The step 'b' failed: it broke"
    # What finished before it is kept
    assert record.steps["a"]["output"] == "writer(hi)"


async def test_repeated_step_that_stops_the_workflow(make):
    project = make(workflow("w", "id: a, handler: split, next: b",
                            "id: b, handler: broken, on_error: abort, foreach: a.artifacts.items"))
    record = await run(project, "w")
    assert record.error == "The step 'b' failed: it broke"
    assert record.steps["b"]["error"] == "it broke"


async def test_failed_agent(make):
    def reply(system, message, rounds):
        raise RuntimeError("no such model")

    record = await run(make(reply=reply), "writer", kind="agent")
    assert (record.status, record.error) == ("failed", "no such model")
    assert record.steps["writer"]["status"] == "failed"


async def test_cancelled_run(make):
    started = asyncio.Event()

    async def wait_forever():
        started.set()
        await asyncio.Event().wait()

    def reply(system, message, rounds):
        return wait_forever() if system.startswith("CHECKER") else "text"

    project = make(reply=reply)
    async with project:
        current = await project.start("report", "hi")
        await started.wait()
        record = await current.cancel()
        assert (await current.wait()) is record
        assert (await current.cancel()) is record
    assert record.status == "cancelled" and record.finished_at
    assert (record.steps["draft"]["output"], record.steps["check"]["status"]) == ("text", "cancelled")
    assert project.runs.get(record.id).status == "cancelled"


async def test_run_cancelled_before_it_begins(make):
    project = make()
    async with project:
        record = await (await project.start("report", "hi")).cancel()
    assert record.status == "cancelled"
    assert project.runs.get(record.id).status == "cancelled"


async def test_giving_up_waiting_does_not_stop_the_run(make):
    release = asyncio.Event()

    async def slow():
        await release.wait()
        return "late"

    project = make(reply=lambda *_: slow())
    async with project:
        current = await project.start("report", "hi")
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(current.wait(), 0.01)
        release.set()
        assert (await current.wait()).answer == "late"


async def test_long_run_keeps_its_record_fresh(make, monkeypatch):
    monkeypatch.setattr(project_module, "UPDATE_EVERY", 0.01)
    release = asyncio.Event()

    async def slow():
        await release.wait()
        return "x"

    project = make(reply=lambda *_: slow())
    async with project:
        current = await project.start("writer", "hi", kind="agent")
        await asyncio.sleep(0.05)
        first = project.runs.get(current.id).updated_at
        await asyncio.sleep(0.05)
        assert project.runs.get(current.id).updated_at > first
        release.set()
        await current.wait()


# ── Events ───────────────────────────────────────────────────────────────────


async def test_events_are_saved_before_they_are_announced(make):
    project = make()
    seen = []

    async def on_event(event):
        [run_id] = [run.id for run in project.runs.list()]
        assert project.runs.events(run_id)[-1] == event
        seen.append(event)

    record = await run(project, on_event=on_event)
    assert [event.seq for event in seen] == list(range(1, len(seen) + 1))
    assert seen == project.runs.events(record.id)
    types = [event.type for event in seen]
    assert types[0] == "workflow_started" and types[-1] == "workflow_completed"
    assert types.count("node_completed") == 2


async def test_failing_listener_does_not_stop_the_run(make):
    async def on_event(event):
        raise RuntimeError("listener")

    assert (await run(make(), on_event=on_event)).status == "completed"


def test_every_event_is_listed():
    names = {value for name, value in vars(events).items()
             if re.fullmatch(r"[A-Z_]+", name) and isinstance(value, str)}
    assert set(events.ALL_EVENTS) == names | {"thinking"}


async def test_two_runs_at_once_are_separate(make):
    async def pause(text):
        await asyncio.sleep(0.01)
        return text

    project = make(reply=lambda system, message, rounds: pause(plainly(system, message, rounds)))
    async with project:
        runs = [await project.start("report", text) for text in ("one", "two")]
        records = [await current.wait() for current in runs]
    assert [record.answer for record in records] == ["checker(writer(one))", "checker(writer(two))"]
    for record, other in zip(records, ("two", "one")):
        assert other not in json.dumps([event.data for event in project.runs.events(record.id)])
    for call in project.fake.sent_to("CHECKER"):
        assert ("one" in call["system"]) != ("two" in call["system"])


# ── Files that change ────────────────────────────────────────────────────────


async def test_edits_apply_to_the_next_run(make, tmp_path):
    release = asyncio.Event()

    async def slow(text):
        await release.wait()
        return text

    project = make(reply=lambda system, message, rounds: slow(system.split()[0]))
    async with project:
        first = await project.start("report", "hi")
        (tmp_path / "context/agents/checker.prompt.md").write_text("---\nname: checker\n---\nEDITED")
        release.set()
        assert (await first.wait()).answer == "CHECKER"
        assert (await (await project.start("report", "hi")).wait()).answer == "EDITED"


# ── Problems ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("target, kind, named", [
    ("reprt", "workflow", "'report'"), ("writr", "agent", "'writer'"),
])
async def test_unknown_target(make, target, kind, named):
    async with make() as project:
        with pytest.raises(ProjectError) as caught:
            await project.start(target, "hi", kind=kind)
    assert target in str(caught.value) and named in str(caught.value)


async def test_broken_project_can_be_opened_but_not_run(make):
    project = make({"context/agents/writer.prompt.md": "---\nname: [z\n---\n"})
    assert [p.severity for p in await project.check()][0] == "error"
    async with project:
        with pytest.raises(ProjectError) as caught:
            await project.start("report", "hi")
    assert {p.severity for p in caught.value.problems} == {"error"}
    assert project.runs.list() == []


async def test_folder_that_is_not_a_project(tmp_path):
    [problem] = await Project(tmp_path / "nowhere").check()
    assert problem.file == "agentflow.yaml"


async def test_unused_files_cannot_stop_a_run(make):
    project = make({"context/router.prompt.md": "---\nrules: 7\n---\n",
                    "context/domains/x.domain.md": "---\nbad: [\n---\n"})
    assert (await run(project)).status == "completed"


async def test_warnings_do_not_stop_a_run(make):
    project = make()
    assert "{{topic}}" in (await project.check())[0].message
    assert (await run(project)).status == "completed"


# ── project.py ───────────────────────────────────────────────────────────────

SETUP = '''
from contextlib import asynccontextmanager
from agentflow import ToolRegistry

LOG = []

async def ping() -> str:
    return "pong"

@asynccontextmanager
async def setup(project):
    LOG.append("open")
    tools = ToolRegistry()
    tools.add_tool("ping", ping)
    project.add_tools(tools)
    project.add_handler("added", lambda message, prior: "added " + message)
    yield
    LOG.append("closed")
'''
WITH_SETUP = {
    "project.py": SETUP,
    "context/agents/sender.prompt.md": "---\nname: sender\ntools: [ping]\n---\nSENDER",
    **workflow("w", "id: a, agent: sender, next: b", "id: b, handler: added, inputs: {message: a.text}"),
}


def log():
    import project
    return project.LOG


async def test_setup_adds_to_the_project(make):
    record = await run(make(WITH_SETUP), "w")
    assert (record.status, record.answer) == ("completed", "added sender(hi)")
    assert log() == ["open", "closed"]


async def test_check_runs_setup_only_when_asked(make):
    project = make(WITH_SETUP)
    assert "project.py" in str(await project.check())
    assert log() == []
    assert "project.py" not in str(await project.check(setup=True))
    assert log() == ["open", "closed"]


async def test_shutdown_happens_after_an_error_and_after_cancelling(make):
    project = make(WITH_SETUP)
    with pytest.raises(ZeroDivisionError):
        async with project:
            1 / 0
    assert log() == ["open", "closed"]


async def test_closing_the_project_stops_its_runs_first(make):
    async def wait_forever():
        await asyncio.Event().wait()

    project = make(WITH_SETUP, reply=lambda *_: wait_forever())
    async with project:
        current = await project.start("w", "hi")
        await asyncio.sleep(0)
    assert (await current.wait()).status == "cancelled"
    assert log() == ["open", "closed"]


async def test_setup_that_fails_is_a_problem(make):
    project = make({"project.py": SETUP.replace('LOG.append("open")', "1 / 0")})
    [problem] = [p for p in await project.check(setup=True) if p.severity == "error"]
    assert problem.file == "project.py" and "division by zero" in problem.message
    with pytest.raises(ProjectError, match="division by zero"):
        async with project:
            pass


async def test_starting_needs_an_open_project(make):
    with pytest.raises(RuntimeError, match="async with"):
        await make().start("report", "hi")


def test_exports():
    assert {"Project", "ProjectError"} <= set(agentflow.__all__)


# ── Found in review ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("source", ["model", "handler", "tool"])
async def test_text_that_is_not_valid_unicode_does_not_stop_a_run(make, source):
    """Such as a file name from ``os.listdir`` that isn't UTF-8."""
    bad = "caf\udce9"
    files = {"tools/odd.py": f'''
from agentflow import handler, tool

@handler
def odd(message, prior_outputs):
    return {bad!r}

@tool
def names() -> str:
    """Names."""
    return {bad!r}
''', "context/agents/sender.prompt.md": "---\nname: sender\ntools: [names]\n---\nSENDER"}

    def reply(system, message, rounds):
        if source == "tool" and rounds == 0:
            return ToolCall("c", "names", {})
        return bad if source == "model" else "ok"

    step = "handler: odd" if source == "handler" else "agent: sender"
    project = make({**files, **workflow("w", f"id: a, {step}")}, reply=reply)
    record = await run(project, "w")
    assert record.status == "completed"
    saved = project.runs.get(record.id)
    assert saved.status == "completed"
    if source == "tool":
        assert "tool_result" in [event.type for event in project.runs.events(record.id)]
    else:
        assert saved.answer == "caf\\udce9"


async def test_errors_given_to_the_caller_have_no_keys(make):
    def reply(system, message, rounds):
        raise RuntimeError(f"401 for ?key={SECRET}")

    record = await run(make(reply=reply), "writer", kind="agent")
    assert record.error == "401 for ?key=[hidden]"
    assert SECRET not in str(record.steps)


async def test_problems_have_no_keys(make):
    project = make({
        "project.py": SETUP.replace('LOG.append("open")', f"raise OSError({SECRET!r})"),
        "tools/bad.py": f"raise ValueError({SECRET!r})\n",
    })
    text = str(await project.check(setup=True))
    assert text.count("[hidden]") >= 2 and SECRET not in text


# ── For the page ─────────────────────────────────────────────────────────────


async def test_run_keeps_the_workflow_it_started_with(make, tmp_path):
    started, carry_on = asyncio.Event(), asyncio.Event()

    async def reply(system, message, rounds):
        started.set()
        await carry_on.wait()
        return "ok"

    project = make(workflow(
        "w", "id: a, handler: split, next: [b, c]", "id: b, agent: writer, foreach: a.artifacts.items",
        "id: c, agent: checker, inputs: {message: a.text}",
    ), reply=reply)
    async with project:
        current = await project.start("w", "x")
        await started.wait()
        (tmp_path / "context/workflows/w.workflow.md").write_text(
            "---\nname: w\nnodes:\n  - {id: other, agent: writer}\n---\n")
        carry_on.set()
        await current.wait()
    graph = project.runs.get(current.id).graph
    assert [(step["id"], step["agent"], step["handler"], step["repeats"], step["next"]) for step in graph] == [
        ("a", None, "split", False, ["b", "c"]),
        ("b", "writer", None, True, []),
        ("c", "checker", None, False, []),
    ]
    assert graph[2]["inputs"] == [{"name": "message", "step": "a", "artifact": None}]


async def test_a_key_used_as_a_step_is_hidden_in_what_others_receive(make, monkeypatch):
    monkeypatch.setenv("ODD_TOKEN", "abcdefgh1234")
    project = make(workflow(
        "w", "id: abcdefgh1234, agent: writer, next: b",
        "id: b, agent: checker, inputs: {message: abcdefgh1234.text}"))
    record = await run(project, "w")
    saved = (project.runs.folder / record.id / "run.json").read_text()
    assert '"inputs"' in saved and "abcdefgh1234" not in saved


async def test_graph_of_a_single_agent(make):
    record = await run(make(), "writer", kind="agent")
    assert [step["id"] for step in record.graph] == ["writer"]


async def test_run_can_be_ended_as_interrupted(make):
    async def reply(system, message, rounds):
        await asyncio.sleep(60)

    project = make(reply=reply)
    async with project:
        current = await project.start("report", "hi")
        await asyncio.sleep(0.05)
        await current.cancel(as_status="interrupted")
        unstarted = await project.start("report", "hi")
        await unstarted.cancel(as_status="interrupted")
    assert project.runs.get(current.id).status == "interrupted"
    assert project.runs.get(unstarted.id).status == "interrupted"


async def test_version_rises_with_every_change(make):
    seen = []
    project = make()

    async def on_event(event):
        seen.append((current.version, event.type))

    async with project:
        current = await project.start("report", "hi", on_event=on_event)
        keep = current._keep_output

        def kept(output):
            before = current.version
            keep(output)
            assert current.version > before
            seen.append((current.version, "output"))

        current._keep_output = kept  # Before it has begun
        await current.wait()
    versions = [version for version, _ in seen]
    assert versions == sorted(set(versions))
    assert current.version > versions[-1]  # The run ended
    assert current.record.status == "completed"


# ── Mistakes stop only what uses them ────────────────────────────────────────

CHECKER = "context/agents/checker.prompt.md"


@pytest.mark.parametrize("text", [
    "---\nname: [\n---\n", "---\nname: checker\nmax_tokens: lots\n---\n",
    "---\nname: checker\ntools: [nothing]\n---\n", "---\nname: checker\nprovider: other\n---\n",
    "---\nname: checker\ncontext_files: [none.context.md]\n---\n",
], ids=["unreadable", "value", "tool", "provider", "context"])
async def test_a_broken_agent_does_not_stop_others(make, text):
    project = make({CHECKER: text})
    async with project:
        assert (await (await project.start("writer", "hi", kind="agent")).wait()).status == "completed"
        for target, kind in (("checker", "agent"), ("report", "workflow")):
            with pytest.raises(ProjectError) as caught:
                await project.start(target, "hi", kind=kind)
            assert {problem.file for problem in caught.value.problems} == {CHECKER}


@pytest.mark.parametrize("files", [
    {"agentflow.yaml": "name: Helper\nprovider: google\nmodel: x\nunknown: 1\n"},
    {"tools/bad.py": "import nothing_like_this\n"},
])
async def test_shared_mistakes_stop_everything(make, files):
    async with make(files) as project:
        for target, kind in (("writer", "agent"), ("report", "workflow")):
            with pytest.raises(ProjectError) as caught:
                await project.start(target, "hi", kind=kind)
            assert {problem.file for problem in caught.value.problems} == set(files)


async def test_a_duplicate_name_stops_both(make):
    async with make({"context/agents/again.prompt.md": "---\nname: writer\n---\nAgain"}) as project:
        with pytest.raises(ProjectError, match="also defined"):
            await project.start("writer", "hi", kind="agent")
        assert await project.start("checker", "hi", kind="agent")


async def test_a_missing_key_stops_only_agents_that_need_it(make, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    checker = "---\nname: checker\nprovider: anthropic\nmodel: m\n---\nCHECKER"
    async with make({CHECKER: checker}) as project:
        assert await project.start("writer", "hi", kind="agent")
        with pytest.raises(ProjectError, match="ANTHROPIC_API_KEY"):
            await project.start("report", "hi")


async def test_mistakes_in_included_files_count(make):
    async with make({"context/shared/blog.context.md": "---\na: [\n---\n"}) as project:
        assert await project.start("writer", "hi", kind="agent")
        with pytest.raises(ProjectError) as caught:
            await project.start("checker", "hi", kind="agent")
        assert {p.file for p in caught.value.problems} == {"context/shared/blog.context.md"}


# ── Trying without saving ────────────────────────────────────────────────────


def change(project, kind, name, **changes):
    start = Start("file", name)
    return Edit(kind, start, project.editor.open(kind, start).hash, changes)


async def test_edited_shared_text_reaches_the_agent_that_uses_it(make):
    async with make() as project:
        edit = change(project, "text", "shared/style.context.md", body="TRIED STYLE")
        await (await project.start("writer", "hi", kind="agent", edit=edit)).wait()
        assert "TRIED STYLE" in project.fake.sent_to("WRITER")[0]["system"]
        again = await (await project.start("writer", "hi", kind="agent")).wait()
        assert not again.unsaved and "TRIED" not in project.fake.calls[-1]["system"]


async def test_a_new_agent_can_be_tried(make):
    async with make() as project:
        edit = Edit("agent", Start("new"), None, {"name": "Poet", "body": "POET"})
        record = await (await project.start("Poet", "hi", kind="agent", edit=edit)).wait()
        assert (record.answer, record.unsaved) == ("poet(hi)", True)
        with pytest.raises(ProjectError, match="no agent called 'Poet'"):
            await project.start("Poet", "hi", kind="agent")


async def test_mistakes_stop_a_try(make):
    async with make() as project:
        with pytest.raises(ProjectError, match="nothing"):
            await project.start("writer", "hi", kind="agent",
                                edit=change(project, "agent", "writer", tools=["nothing"]))


async def test_an_edit_cannot_take_away_an_approval_the_code_requires(make):
    def reply(system, message, rounds):
        return plainly(system, message, rounds) if rounds else ToolCall("c1", "send", {"to": "x"})

    asked = []

    async def approve(request):
        asked.append(request.call.name)
        return ToolApproval(False)

    async with make(reply=reply) as project:
        edit = change(project, "agent", "sender", require_approval=[], body="SENDER2")
        await (await project.start("sender", "hi", kind="agent", edit=edit, approve=approve)).wait()
    assert asked == ["send"]


def test_runs_saved_by_earlier_versions(make, tmp_path):
    project = make()
    record = RunRecord.new(kind="agent", target="writer", message="hi", variables={})
    project.runs.create(record)
    path = project.runs.folder / record.id / "run.json"
    saved = json.loads(path.read_text())
    del saved["unsaved"]
    path.write_text(json.dumps(saved))
    assert project.runs.get(record.id).unsaved is False

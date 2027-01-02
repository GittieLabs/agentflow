"""Creating and changing workflows, and checking them before they are saved."""
from __future__ import annotations

import pytest

from agentflow import Project
from agentflow.project.editing import Changed, Edit, Start
from agentflow.project.saving import NotSaved
from tests.pretend import SECRET, workflow
from tests.test_project_editing import (  # noqa: F401  (fixtures)
    REPORT_FILE, WRITER, edit, errors, make, outside, preview, shown,
)
from tests.test_project_saving import everything

COMMENTED = """---
name: report
# Used by the team
trigger: api
nodes:
  - {id: draft, agent: writer, next: check}  # first
  # About the check
  - {id: check, agent: checker, inputs: {message: draft.text}}
---
Notes for developers
"""
OUTPUT = {"name": "message", "value": "draft.text", "step": "draft"}


def open_report(editor):
    return editor.open("workflow", Start("file", "report"))


def steps(**changes):
    return {"steps": changes}


def change(editor, **changes):
    return preview(editor, "workflow", "report", **changes)


def new(name="news", *added):
    added = added or ({"after": None, "id": "write", "agent": "writer"},)
    return Edit("workflow", Start("new"), None, {"name": name, "steps": {"added": list(added)}})


# ── Opening ──────────────────────────────────────────────────────────────────


def test_a_workflows_values(make):
    found = open_report(make({REPORT_FILE: COMMENTED}))
    assert (found.values["name"], found.values["body"]) == ("report", "Notes for developers")
    assert [step["id"] for step in found.values["steps"]] == ["draft", "check"]
    assert found.others == {"trigger": "api"}
    assert (found.file, found.locked, found.unreadable, found.used_by) == (REPORT_FILE, {}, None, [])


@pytest.mark.parametrize("nodes, setting", [
    (["id: a, agent: writer, next: b", "id: b, agent: writer, next: a"], "nodes"),
    (["id: a, agent: gone"], "nodes.a.agent"),
    (["id: a, agent: writer, inputs: 5"], "nodes.a.inputs"),
    (["id: a, agent: writer, inputs: {message: [1]}"], "nodes.a.inputs.message"),
    (["id: a"], "nodes.a"),
    (["id: a, agent: writer, mode: fast"], "nodes.a"),
])
def test_broken_workflows_can_be_opened(make, nodes, setting):
    found = open_report(make(workflow("report", *nodes)))
    assert [(p.setting, p.severity) for p in found.problems] == [(setting, "error")]
    assert found.values["steps"][0]["id"] == "a" and not found.locked
    assert "Node" not in found.problems[0].message


def test_steps_that_cannot_be_told_apart_are_locked(make):
    editor = make(workflow("report", "id: a, agent: writer", "id: a, agent: checker"))
    found = open_report(editor)
    assert "Two steps are called 'a'" in found.locked["steps"] and found.values["steps"] == []
    assert not change(editor, description="Still fine").blocked
    assert change(editor, **steps(removed=["a"])).blocked


def test_a_step_holding_a_key_is_locked_and_hidden(make):
    editor = make(workflow(
        "report", f"id: a, agent: writer, inputs: {{message: 'Use {SECRET} here'}}, next: b",
        "id: b, agent: checker, inputs: {message: a.text}"))
    found = open_report(editor)
    assert SECRET not in str(found) and list(found.locked) == ["steps.a.inputs"]
    sent = [{"name": "message", "value": "Use [hidden] here", "step": None}]
    assert [s for s, _ in errors(change(editor, **steps(changed={"a": {"inputs": sent}})))] == [
        "nodes.a.inputs"]
    assert not change(editor, **steps(changed={"b": {"when": "group"}})).blocked
    for value in (f"Use {SECRET}", "Use [hidden]"):
        sent = [{"name": "message", "value": value, "step": None}]
        assert [s for s, _ in errors(change(editor, **steps(changed={"b": {"inputs": sent}})))] == [
            "nodes.b.inputs.message"]


# ── Changing ─────────────────────────────────────────────────────────────────


def test_only_the_changed_step_changes(make, tmp_path):
    editor = make({REPORT_FILE: COMMENTED})
    before = everything(tmp_path)
    found = change(editor, **steps(changed={"check": {"when": "group"}}))
    assert shown(found.files[0]) == [
        ("removed", "  - {id: check, agent: checker, inputs: {message: draft.text}}"),
        ("added", "  - {id: check, agent: checker, inputs: {message: draft.text}, mode: parallel}"),
    ]
    assert not found.blocked and [(t.name, t.variables) for t in found.tries] == [("report", ["topic"])]
    assert everything(tmp_path) == before
    change_it = edit(editor, "workflow", "report", **steps(changed={"check": {"when": "group"}}))
    assert editor.save(change_it) == "report"
    assert (tmp_path / REPORT_FILE).read_text() == COMMENTED.replace(
        "draft.text}}", "draft.text}, mode: parallel}")
    with pytest.raises(Changed):
        editor.save(change_it)


def test_nothing_changed(make):
    editor = make({REPORT_FILE: COMMENTED})
    assert change(editor, name="report", **steps(changed={"check": {"inputs": [OUTPUT]}})).files == []


def test_a_later_step_can_use_the_runs_message(make, tmp_path):
    editor = make({REPORT_FILE: COMMENTED})
    asked = {**OUTPUT, "value": "__initial__.text", "step": "__initial__"}
    editor.save(edit(editor, "workflow", "report", **steps(changed={"check": {"inputs": [asked]}})))
    assert "message: __initial__.text" in (tmp_path / REPORT_FILE).read_text()


@pytest.mark.parametrize("sent, setting", [
    (steps(changed={"check": {"next": ["draft"]}}), "nodes"),
    (steps(changed={"check": {"next": ["gone"]}}), "nodes.check.next"),
    (steps(removed=["draft"]), "nodes.check.inputs.message"),
    (steps(changed={"draft": {"next": []}}), "nodes.check.inputs.message"),
    (steps(changed={"check": {"agent": "gone"}}), "nodes.check.agent"),
    (steps(changed={"check": {"handler": "gone"}}), "nodes.check.handler"),
    (steps(removed=["draft", "check"]), "nodes"),
    (steps(changed={"check": {"id": "a b"}}), "nodes.a b.id"),
    (steps(changed={"gone": {"id": "x"}}), "nodes.gone"),
    ({"steps": 5}, "steps"), ({"steps": {"changed": 5}}, "steps"), ({"trigger": "api"}, "trigger"),
    ({"name": "a/b"}, "name"), ({"name": ""}, "name"), ({"body": "new"}, "body"),
])
def test_mistakes_that_stop_saving(make, tmp_path, sent, setting):
    editor = make({REPORT_FILE: COMMENTED})
    found = change(editor, **sent)
    assert found.blocked and setting in [place for place, _ in errors(found)]
    before = everything(tmp_path)
    with pytest.raises(NotSaved):
        editor.save(edit(editor, "workflow", "report", **sent))
    assert everything(tmp_path) == before


def test_old_mistakes_in_other_steps_do_not(make):
    editor = make(workflow("report", "id: a, agent: gone", "id: b, agent: writer"))
    found = change(editor, **steps(changed={"b": {"when": "group"}}))
    assert not found.blocked and [place for place, _ in errors(found)] == ["nodes.a.agent"]
    assert change(editor, **steps(changed={"a": {"when": "group"}})).blocked
    assert not change(editor, **steps(changed={"a": {"agent": "writer"}})).blocked
    # A mistake that could only be found once another was fixed
    editor = make(workflow("report", "id: a, agent: writer, next: gone",
                           "id: b, agent: writer, inputs: {message: a.text}"))
    found = change(editor, **steps(changed={"a": {"next": []}}))
    assert not found.blocked and [place for place, _ in errors(found)] == ["nodes.b.inputs.message"]


@pytest.mark.parametrize("nodes, sent", [
    (["id: a, agent: writer, next: b", "id: b, agent: writer, next: a"],
     steps(changed={"b": {"next": []}, "a": {"when": "group"}})),
    (["id: a, agent: gone"], steps(changed={"a": {"agent": "writer"}})),
    (["id: a, agent: writer, next: b", "id: b, agent: writer, inputs: 5"],
     steps(changed={"b": {"inputs": [{**OUTPUT, "value": "a.text", "step": "a"}]}})),
    (["id: a"], steps(changed={"a": {"handler": "split"}})),
    (["id: a, agent: writer, mode: fast"], steps(changed={"a": {"when": "group"}})),
])
def test_broken_workflows_can_be_repaired(make, nodes, sent):
    editor = make(workflow("report", *nodes))
    assert editor.save(edit(editor, "workflow", "report", **sent)) == "report"
    assert errors(open_report(editor)) == []


# ── New, copied, renamed, deleted and restored ───────────────────────────────


def test_a_new_workflow(make, tmp_path):
    editor = make({"context/workflows/news-one.workflow.md": "---\nname: taken\n---\n"})
    found = editor.preview(new("News One", {"after": None, "id": "write", "agent": "writer", "next": ["check"]}, {
        "after": "write", "id": "check", "agent": "checker", "stops_run": False,
        "inputs": [{"name": "message", "value": "write.text", "step": "write"}]}))
    assert [place for place, _ in errors(found)] == [] and found.tries[0].name == "News One"
    [file] = found.files
    assert file.file == "context/workflows/news-one-2.workflow.md"
    assert [line for _, line in file.lines if line] == [
        "---", "name: News One", "nodes:", "  - id: write", "    agent: writer", "    next: check", "    on_error: abort",
        "  - id: check", "    agent: checker", "    inputs: {message: write.text}", "---"]
    for wrong in (Edit("workflow", Start("new"), None, {"name": "x"}),
                  Edit("workflow", Start("new"), None, new().changes | {"name": None}), new("Report")):
        assert editor.preview(wrong).blocked


def test_copying(make, tmp_path):
    editor = make({REPORT_FILE: COMMENTED})
    copy = Edit("workflow", Start("copy", "report"), None, {
        "name": "Other", **steps(removed=["check"], changed={"draft": {"next": []}})})
    assert editor.save(copy) == "Other"
    text = (tmp_path / "context/workflows/other.workflow.md").read_text()
    assert "# Used by the team" in text and "checker" not in text and "Notes" in text
    assert editor.preview(Edit("workflow", Start("copy", "report"), None, {})).blocked


def test_renaming_keeps_the_file(make, tmp_path):
    editor = make({REPORT_FILE: COMMENTED})
    assert editor.save(edit(editor, "workflow", "report", name="Weekly")) == "Weekly"
    assert (tmp_path / REPORT_FILE).read_text() == COMMENTED.replace("name: report", "name: Weekly")
    [version] = editor.versions("workflow", "Weekly")
    assert (version.name, version.why) == ("report", "renamed")


def test_files_of_other_applications_stop_renaming_and_deleting(make):
    editor = make({"context/router.prompt.md": "---\nroutes: [report]\n---\n"})
    found = change(editor, name="Weekly")
    assert found.blocked and "router.prompt.md" in errors(found)[0][1]
    with pytest.raises(NotSaved, match=r"router\.prompt\.md"):
        editor.delete("workflow", "report", open_report(editor).hash)


@pytest.mark.parametrize("text", [
    COMMENTED, "---\nname: [\n---\n", "---\nname: report\nnodes:\n  - &a {id: a}\n  - *a\n---\n",
])
def test_deleting_and_restoring_exactly(make, tmp_path, text):
    editor = make({REPORT_FILE: text})
    editor.delete("workflow", "report", open_report(editor).hash)
    assert not (tmp_path / REPORT_FILE).exists()
    [version] = editor.deleted()
    assert (version.kind, version.name) == ("workflow", "report")
    assert editor.save(Edit("workflow", Start("version", version=version.id), None, {})) == "report"
    assert (tmp_path / REPORT_FILE).read_text() == text


def test_renaming_an_agent_still_updates_workflows(make, tmp_path):
    editor = make({REPORT_FILE: COMMENTED})
    editor.save(edit(editor, "agent", "writer", name="author"))
    assert (tmp_path / REPORT_FILE).read_text() == COMMENTED.replace("agent: writer", "agent: author")


# ── Trying ───────────────────────────────────────────────────────────────────


async def test_trying_uses_the_changed_steps(make, tmp_path):
    editor = make({REPORT_FILE: COMMENTED})
    before = (tmp_path / REPORT_FILE).read_text()
    only_split = steps(
        removed=["check"], changed={"draft": {"handler": "split", "next": []}})
    async with Project(tmp_path) as project:
        run = await project.start(
            "report", "a,b", edit=edit(editor, "workflow", "report", **only_split))
        record = await run.wait()
        assert (record.status, record.answer, record.unsaved) == ("completed", "a,b", True)
        assert [step["handler"] for step in record.graph] == ["split"]
    assert (tmp_path / REPORT_FILE).read_text() == before


# ── Choosing ─────────────────────────────────────────────────────────────────


async def test_what_a_step_can_do(make, tmp_path):
    make({
        **workflow("halves", "id: cut, handler: split, next: each",
                   "id: each, handler: split, foreach: cut.artifacts.items, inputs: {message: __loop__.text}"),
        "context/agents/bad.prompt.md": "---\nname: bad\nmax_tokens: lots\n---\nHi",
        "project.py": "from contextlib import asynccontextmanager\n@asynccontextmanager\n"
                      "async def setup(project):\n    project.handlers['added'] = print\n    yield\n",
    })
    async with Project(tmp_path) as project:
        before = project.editor.choices()
        assert before.agents == ["checker", "sender", "writer"]
        assert {h.name: h.lists for h in before.handlers} == {"added": [], "broken": [], "split": []}
        assert before.handlers[2].label == "Split"
        for message in ("a,b", "c"):
            record = await (await project.start("halves", message)).wait()
        assert (record.steps["cut"]["lists"], record.steps["each"]["lists"]) == (["items"], ["results"])
        # Runs from earlier versions, and ones that can't be read
        older = project.runs.get(record.id)
        older.id = "20200101-000000-aaaaaa"
        del older.steps["cut"]["lists"]
        older.steps["each"] = 5
        project.runs.create(older)
        (project.runs.folder / record.id / "run.json").write_text("{")
        # What a repeated step makes doesn't say what its function does by itself
        assert {h.name: h.lists for h in project.editor.choices().handlers}["split"] == ["items"]


async def test_lists_named_after_a_key_are_left_out(make, tmp_path):
    make({
        "tools/more.py": "from agentflow import NodeOutput, handler\n@handler\ndef odd(message, prior_outputs):\n"
                         f"    return NodeOutput('odd', '', '', artifacts={{'{SECRET}': [1], 'a.b': [1], 'text': 'x', 'ok': []}})\n",
        **workflow("odd", "id: odd, handler: odd"),
    })
    async with Project(tmp_path) as project:
        await (await project.start("odd", "hi")).wait()
        found = project.editor.choices()
        assert {h.name: h.lists for h in found.handlers}["odd"] == ["ok"]
        assert SECRET not in str(found)

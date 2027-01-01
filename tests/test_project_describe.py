"""Describing what a project can run."""
from __future__ import annotations

import pytest

from agentflow import Project
from agentflow.config.schemas import WorkflowConfig
from agentflow.project import models
from agentflow.project import project as project_module
from agentflow.project.describe import graph_of

SECRET = "secret-gemini-key"
FILES = {
    "agentflow.yaml": "name: Helper\nprovider: google\nmodel: gemini-x\n",
    ".env": f"GEMINI_API_KEY={SECRET}\n",
    "tools/work.py": '''
from agentflow import handler, tool
from tools._shared import WORD

@tool(label="Search the library")
def search(query: str) -> str:
    """Search."""

@handler
def split(message, prior_outputs):
    return message
''',
    "tools/_shared.py": "WORD = 1\n",
    "context/agents/writer.prompt.md":
        "---\nname: writer\ndescription: Writes things\ncontext_files: [shared/style.context.md]\n"
        "---\nWrite about {{topic}} on {{date}}.",
    "context/agents/checker.prompt.md":
        "---\nname: checker\ncontext_files: [shared/when.context.md]\n---\nCheck {{loop_item}}.",
    "context/shared/style.context.md": "Be {{tone}}.",
    "context/shared/blog.context.md": "For {{blog}}.",
    "context/shared/when.context.md": "---\ntype: profile\nconditionalIncludes:\n"
        "  - {if: \"'blog' in message\", include: shared/blog.context.md}\n---\n",
    "context/workflows/report.workflow.md": """---
name: report
description: Writes a report
nodes:
  - {id: draft, agent: writer, next: check}
  - {id: check, agent: checker, foreach: draft.artifacts.items, inputs: {message: __loop__.text}}
---
""",
    "context/workflows/short.workflow.md":
        "---\nname: short\nnodes:\n  - {id: only, handler: split}\n---\n",
}


@pytest.fixture(autouse=True)
def outside(monkeypatch):
    monkeypatch.setattr(models, "is_installed", lambda provider_type: True)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


@pytest.fixture
def make(tmp_path):
    def build(changes=None):
        for name, text in {**FILES, **(changes or {})}.items():
            if text is not None:
                path = tmp_path / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        return Project(tmp_path)

    return build


def test_what_can_be_run(make):
    found = make().describe()
    assert (found.name, found.problems, found.restart_needed) == ("Helper", [], [])
    assert found.tool_labels == {"search": "Search the library"}
    report, short = found.workflows
    assert (report.name, report.description) == ("report", "Writes a report")
    assert report.variables == ["blog", "tone", "topic"]
    assert [(step["id"], step["repeats"], step["next"]) for step in report.graph] == [
        ("draft", False, ["check"]), ("check", True, []),
    ]
    assert (short.name, short.variables) == ("short", [])
    checker, writer = found.agents
    assert (writer.name, writer.description, writer.variables) == (
        "writer", "Writes things", ["tone", "topic"])
    assert [step["id"] for step in writer.graph] == ["writer"]
    assert checker.variables == ["blog", "loop_item"]  # Nothing repeats it when run alone


def test_loop_names_outside_repeated_steps_are_still_reported(make):
    found = make({
        "context/agents/writer.prompt.md": "---\nname: writer\n---\n{{loop_item}} {{topic}}",
    }).describe()
    [problem] = found.problems
    assert problem.severity == "warning" and "loop_item" in problem.message


def test_one_unreadable_file_does_not_hide_the_rest(make):
    found = make({"context/agents/bad.prompt.md": "---\nname: [\n---\n"}).describe()
    assert [target.name for target in found.workflows] == ["report", "short"]
    assert [target.name for target in found.agents] == ["bad", "checker", "writer"]
    assert [problem.file for problem in found.problems] == ["context/agents/bad.prompt.md"]


def test_folder_that_is_not_a_project(tmp_path):
    found = Project(tmp_path).describe()
    assert found.problems and found.workflows == found.agents == []
    assert found.name == tmp_path.name


def test_missing_key_stops_runs(make):
    project = make({".env": ""})
    [problem] = project.describe().problems
    assert (problem.severity, problem.setting) == ("error", "GEMINI_API_KEY")


async def test_check_can_be_as_strict_as_a_run(make):
    project = make({".env": ""})
    assert [p.severity for p in await project.check(variables=["topic", "tone", "blog"])] == [
        "warning"]
    assert [p.severity for p in await project.check(
        variables=["topic", "tone", "blog"], running=True)] == ["error"]


def test_values_of_keys_are_never_shown(make):
    project = make({"tools/bad.py": f"raise ValueError('{SECRET}')\n"})
    assert SECRET not in repr(project.describe())


async def test_tools_added_by_setup_are_known_once_open(make):
    project = make({
        "context/workflows/short.workflow.md":
            "---\nname: short\nnodes:\n  - {id: only, handler: extra}\n---\n",
        "project.py": "from contextlib import asynccontextmanager\n@asynccontextmanager\n"
                      "async def setup(project):\n"
                      "    project.add_handler('extra', lambda m, p: m)\n    yield\n",
    })
    async with project:
        assert project.describe().problems == []


@pytest.mark.parametrize("name", ["tools/work.py", "tools/_shared.py", "project.py", ".env"])
def test_changed_files_that_are_read_once(make, tmp_path, name):
    project = make({"project.py": "from contextlib import asynccontextmanager\n"
                                  "@asynccontextmanager\nasync def setup(project):\n    yield\n"})
    path = tmp_path / name
    path.write_text(path.read_text())
    assert project.describe().restart_needed == []
    path.write_text(path.read_text() + "\n# changed\n")
    assert project.describe().restart_needed == [name]
    path.unlink()
    assert project.describe().restart_needed == [name]


def test_new_tool_file(make, tmp_path):
    project = make()
    (tmp_path / "tools/new.py").write_text("")
    assert project.describe().restart_needed == ["tools/new.py"]


def test_problems_belong_to_what_they_affect(make):
    found = make({
        "context/agents/checker.prompt.md": "---\nname: checker\nmax_tokens: lots\n---\n",
        "context/agents/odd.prompt.md": "---\nname: [\n---\n",
    }).describe()
    stopped = {target.name: [p.file for p in target.problems]
               for target in [*found.workflows, *found.agents]}
    checker, odd = "context/agents/checker.prompt.md", "context/agents/odd.prompt.md"
    assert stopped == {
        "report": [checker], "short": [], "writer": [], "checker": [checker], "odd": [odd]}
    assert {p.file for p in found.problems} == {checker, odd}


def test_why_editing_is_off(make, tmp_path, monkeypatch):
    project = make()
    assert project.describe().editing is None
    monkeypatch.setattr(project_module.os, "access", lambda path, mode: False)
    monkeypatch.setattr(project_module, "IN_DOCKER", tmp_path / "no")
    assert project.describe().editing == "no permission"
    monkeypatch.setattr(project_module, "IN_DOCKER", tmp_path)
    assert project.describe().editing == "no permission in Docker"


def test_a_graph_says_what_steps_receive_but_not_fixed_text():
    workflow = WorkflowConfig(name="w", nodes=[
        {"id": "cut", "handler": "split", "next": "each"},
        {"id": "each", "agent": "writer", "mode": "async", "foreach": "cut.artifacts.items",
         "inputs": {"text": "__loop__.text", "rules": "Be brief. Our code is 123"}},
    ])
    first, second = graph_of(workflow)
    assert first["inputs"] == [{"name": "message", "step": "__initial__", "artifact": None}]
    assert (first["when"], first["repeats_for"]) == ("turn", None)
    assert second["inputs"] == [
        {"name": "text", "step": "__loop__", "artifact": None},
        {"name": "rules", "step": None, "artifact": None}]
    assert second["repeats_for"] == {"step": "cut", "artifact": "items"}
    assert (second["when"], second["repeats"]) == ("ready", True)
    assert "123" not in str(second)


def test_a_mode_that_the_engine_does_not_know_runs_in_turn():
    [step] = graph_of(WorkflowConfig(name="w", nodes=[{"id": "a", "agent": "w", "mode": "fast"}]))
    assert step["when"] == "turn"

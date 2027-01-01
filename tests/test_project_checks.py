"""Finding a project's mistakes before it runs."""
from __future__ import annotations

import pytest

from agentflow.project import models
from agentflow.project.checks import check_project, inspect_project
from agentflow.project.config_files import ConfigFiles
from agentflow.project.python_files import load_python
from agentflow.project.settings import load_environment, load_settings

EXAMPLE = {
    "agentflow.yaml": "name: Helper\nprovider: google\nmodel: gemini-x\n",
    "tools/search.py": '''
from agentflow import handler, tool

@tool
def search(query: str) -> str:
    """Search."""

@tool
def send() -> str:
    """Send."""

@handler
def save(message, prior_outputs):
    return "saved"
''',
    "context/agents/writer.prompt.md":
        "---\nname: writer\nreturns: {items: list}\ntools: [search]\ncontext_files: [shared/style.context.md]\n---\n"
        "Write. Today is {{date}}.",
    "context/agents/checker.prompt.md": "---\nname: checker\n---\nCheck it.",
    "context/shared/style.context.md": "Be brief.",
    "context/workflows/report.workflow.md": """---
name: report
nodes:
  - {id: draft, agent: writer, next: check}
  - {id: check, agent: checker, foreach: draft.artifacts.items, inputs: {message: __loop__.text}, next: store}
  - {id: store, handler: save, inputs: {message: check.text}}
---
Writes a report.""",
}
WRITER, CHECKER = "context/agents/writer.prompt.md", "context/agents/checker.prompt.md"
WORKFLOW = "context/workflows/report.workflow.md"


@pytest.fixture(autouse=True)
def outside(monkeypatch):
    monkeypatch.setattr(models, "is_installed", lambda provider_type: True)
    monkeypatch.setenv("GEMINI_API_KEY", "secret-gemini-key")


@pytest.fixture
def check(tmp_path):
    def run(changes=None, **options):
        for name, text in {**EXAMPLE, **(changes or {})}.items():
            if text is None:
                continue
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        settings, problems = load_settings(tmp_path)
        assert problems == []
        return check_project(
            tmp_path, settings, load_python(tmp_path), load_environment(tmp_path),
            **{"running": False, "extra_tools": None, "extra_handlers": None, **options},
        )

    return run


def agent(settings="", body="Hi.", name="writer"):
    if name == "writer":
        settings += "\nreturns: {items: list}"  # Which the example repeats for
    return f"---\nname: {name}\n{settings}\n---\n{body}"


def steps(*nodes):
    return "---\nname: report\nnodes:\n" + "".join(f"  - {{{n}}}\n" for n in nodes) + "---\n"


def only(problems, severity, file=None, setting=None):
    [problem] = problems
    assert (problem.severity, problem.file, problem.setting) == (severity, file, setting)
    assert problem.fix
    return problem


def test_a_correct_project_has_no_problems(check):
    assert check() == []
    assert check(running=True, extra_tools=set(), extra_handlers=set()) == []


# ── Setting names ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("setting, value, right", [
    ("maxTokens", 100, "max_tokens"),
    ("require_aproval", "[search]", "require_approval"),
    ("contextFiles", "[]", "context_files"),
])
def test_misspelled_agent_setting(check, setting, value, right):
    problem = only(check({WRITER: agent(f"{setting}: {value}")}), "error", WRITER, setting)
    assert f"'{right}'" in problem.fix


def test_other_spelling_of_require_approval_is_accepted(check):
    assert check({WRITER: agent("tools: [search]\nrequireApproval: [search]")}) == []


def test_unfamiliar_setting_is_only_a_warning(check):
    only(check({WRITER: agent("owner_team: sales")}), "warning", WRITER, "owner_team")


def test_misspelled_workflow_and_step_settings(check):
    problem = only(
        check({WORKFLOW: steps("id: a, agent: writer, input: {message: x}")}),
        "error", WORKFLOW, "nodes.a.input",
    )
    assert "'inputs'" in problem.fix
    text = steps("id: a, agent: writer").replace("name: report", "name: report\ndescripton: x")
    only(check({WORKFLOW: text}), "error", WORKFLOW, "descripton")


# ── Files ────────────────────────────────────────────────────────────────────


def test_unreadable_file_names_its_line_and_does_not_hide_others(check):
    problems = check({
        WRITER: "---\nname: writer\ntools: [search\nmodel: x\n---\nHi",
        CHECKER: agent("maxTokens: 1", name="checker"),
    })
    by_file = {p.file: p for p in problems}
    assert "line" in by_file[WRITER].message
    assert by_file[CHECKER].setting == "maxTokens"
    # The step isn't also blamed for an agent that exists but can't be read
    assert WORKFLOW not in by_file


def test_line_numbers_count_from_the_top_of_the_file(check):
    [problem] = [p for p in check({WRITER: "---\nname: writer\nmodel: 'x\n---\nHi"}) if p.file == WRITER]
    assert "line 3" in problem.message or "line 4" in problem.message


def test_invalid_and_missing_values(check):
    only(check({WRITER: agent("max_tokens: lots")}), "error", WRITER, "max_tokens")
    problems = check({WRITER: "---\nmodel: x\n---\nHi", WORKFLOW: steps("id: a, agent: checker")})
    only([p for p in problems if p.file == WRITER], "error", WRITER, "name")


def test_file_without_settings(check):
    problems = check({WRITER: "Just words", WORKFLOW: steps("id: a, agent: checker")})
    only([p for p in problems if p.file == WRITER], "error", WRITER, "name")


def test_missing_context_folder(check):
    problem = only(
        check({"agentflow.yaml": EXAMPLE["agentflow.yaml"] + "context: elsewhere\n"}),
        "error", "agentflow.yaml", "context",
    )
    assert "elsewhere" in problem.message


def test_context_folder_outside_the_project(check, tmp_path_factory):
    other = tmp_path_factory.mktemp("other")
    (other / "agents").mkdir()
    (other / "agents/a.prompt.md").write_text(agent("maxTokens: 1"))
    [problem] = check({"agentflow.yaml": EXAMPLE["agentflow.yaml"] + f"context: {other}\n"})
    assert problem.file.endswith("agents/a.prompt.md")


# ── Names ────────────────────────────────────────────────────────────────────


def test_duplicate_agents_workflows_and_steps(check):
    problem = only(check({"context/agents/z.prompt.md": agent()}), "error",
                   "context/agents/z.prompt.md", "name")
    assert WRITER in problem.message


def test_duplicate_workflows(check):
    other = "context/workflows/z.workflow.md"
    assert WORKFLOW in only(check({other: EXAMPLE[WORKFLOW]}), "error", other, "name").message


def test_duplicate_steps(check):
    only(check({WORKFLOW: steps("id: a, agent: writer", "id: a, agent: writer")}),
         "error", WORKFLOW, "nodes.a.id")


@pytest.mark.parametrize("node, setting, named", [
    ("id: a, agent: writr", "nodes.a.agent", "writer"),
    ("id: a, handler: sav", "nodes.a.handler", "save"),
    ("id: a, agent: writer, next: gone", "nodes.a.next", "gone"),
    ("id: a, agent: writer, foreach: gone.artifacts.x", "nodes.a.foreach", "gone"),
    ("id: a, agent: writer, inputs: {message: gone.text}", "nodes.a.inputs.message", "gone"),
    ("id: a, agent: writer, inputs: {message: __loop__.text}", "nodes.a.inputs.message", "foreach"),
])
def test_steps_that_use_something_missing(check, node, setting, named):
    problem = only(check({WORKFLOW: steps(node)}), "error", WORKFLOW, setting)
    assert named in str(problem)


def test_step_using_a_step_that_does_not_run_before_it(check):
    problem = only(check({WORKFLOW: steps(
        "id: a, agent: writer, inputs: {message: b.text}", "id: b, agent: writer",
    )}), "error", WORKFLOW, "nodes.a.inputs.message")
    assert "'b'" in problem.message and "next" in problem.fix


@pytest.mark.parametrize("text", ["Hello", "Compare the two. Then stop.", "Summarize. Be brief."])
def test_plain_text_as_an_input_is_fine(check, text):
    assert check({WORKFLOW: steps(f"id: a, agent: writer, inputs: {{task: '{text}'}}")}) == []


def test_plain_text_cannot_be_repeated_over(check):
    problem = only(check({WORKFLOW: steps("id: a, agent: writer, foreach: Compare the two. Then stop")}),
                   "error", WORKFLOW, "nodes.a.foreach")
    assert "no step called" in problem.message


def test_workflow_that_loops_or_is_empty(check):
    loop = steps("id: a, agent: writer, next: b, inputs: {message: b.text}",
                 "id: b, agent: writer, next: a, inputs: {message: a.text}")
    only(check({WORKFLOW: loop}), "error", WORKFLOW, "nodes")
    only(check({WORKFLOW: "---\nname: report\n---\n"}), "error", WORKFLOW, "nodes")


def test_later_step_that_would_get_no_message(check):
    only(check({WORKFLOW: steps("id: a, agent: writer, next: b", "id: b, agent: writer")}),
         "warning", WORKFLOW, "nodes.b.inputs")


# ── Tools ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("setup, options, severity", [
    (False, {}, "error"),
    (True, {}, "warning"),
    (True, {"extra_tools": {"other"}, "extra_handlers": {"other"}}, "error"),
])
def test_tools_and_handlers_that_setup_might_add(check, setup, options, severity):
    changes = {
        WRITER: agent("tools: [serch]"),
        WORKFLOW: steps("id: a, agent: writer, next: b",
                        "id: b, handler: sve, inputs: {message: a.text}"),
    }
    if setup:
        changes["project.py"] = (
            "from contextlib import asynccontextmanager\n"
            "@asynccontextmanager\nasync def setup(project):\n    yield\n"
        )
    problems = check(changes, **options)
    assert {(p.severity, p.file, p.setting) for p in problems} == {
        (severity, WRITER, "tools"), (severity, WORKFLOW, "nodes.b.handler"),
    }
    assert "'search'" in str([p for p in problems if p.setting == "tools"][0])


def test_tools_added_by_setup_are_known(check):
    assert check({WRITER: agent("tools: [added]")}, extra_tools={"added"}, extra_handlers=set()) == []


def test_approval_for_unknown_or_unlisted_tools(check):
    unknown = only(check({WRITER: agent("tools: [search]\nrequire_approval: [serch]")}),
                   "error", WRITER, "require_approval")
    assert "'search'" in unknown.fix
    unlisted = only(check({WRITER: agent("tools: [search]\nrequire_approval: [send]")}),
                    "error", WRITER, "require_approval")
    assert "tools" in unlisted.fix


# ── Context, prompts and unused files ────────────────────────────────────────


def test_missing_context_file_even_inside_a_profile(check):
    only(check({WRITER: agent("context_files: [shared/styl.context.md]")}),
         "error", WRITER, "context_files")
    profile = "context/shared/p.context.md"
    problems = check({
        WRITER: agent("context_files: [shared/p.context.md]"),
        profile: "---\ntype: profile\nincludes: [shared/gone.context.md]\n"
                 "conditionalIncludes:\n  - {if: \"'x' in message\", include: shared/gone2.context.md}\n---\n",
    })
    assert [(p.severity, p.file) for p in problems] == [("error", profile)] * 2


def test_profile_condition_that_cannot_be_read(check):
    profile = "context/shared/p.context.md"
    only(check({
        WRITER: agent("context_files: [shared/p.context.md]"),
        profile: "---\ntype: profile\nconditionalIncludes:\n"
                 "  - {if: \"'x' inn message\", include: shared/style.context.md}\n---\n",
    }), "error", profile, "conditionalIncludes")


def test_names_nothing_fills_in(check):
    problem = only(check({WRITER: agent(body="About {{topic}} on {{date}}.")}), "warning", WRITER)
    assert "{{topic}}" in problem.message and "--var topic=" in problem.fix
    assert check({WRITER: agent(body="About {{topic}}.")}, variables={"topic"}) == []


def test_loop_names_only_work_in_repeated_steps(check):
    assert check({CHECKER: agent(body="{{loop_item}}", name="checker")}) == []
    assert "loop_item" in only(check({WRITER: agent(body="{{loop_item}}")}), "warning", WRITER).message


def test_files_and_settings_the_runner_does_not_use(check):
    problems = check({
        "context/router.prompt.md": "---\nfallback: x\n---\n",
        "context/domains/d.domain.md": "---\nname: d\n---\n",
        "context/agents/writer.memory.md": "---\nagent: writer\n---\n",
        WRITER: agent("tool_definitions: [{name: search}]"),
    })
    assert {(p.severity, p.file) for p in problems} == {
        ("warning", "context/router.prompt.md"), ("warning", "context/domains/d.domain.md"),
        ("warning", "context/agents/writer.memory.md"), ("warning", WRITER),
    }


# ── Models ───────────────────────────────────────────────────────────────────


def test_no_model_chosen(check):
    problems = check({"agentflow.yaml": "name: Helper"})
    assert {(p.severity, p.file, p.setting) for p in problems} == {
        ("error", WRITER, "provider"), ("error", CHECKER, "provider"),
    }


@pytest.mark.parametrize("running, severity", [(False, "warning"), (True, "error")])
def test_missing_key_is_reported_once(check, monkeypatch, running, severity):
    monkeypatch.delenv("GEMINI_API_KEY")
    problem = only(check(running=running, extra_tools=set(), extra_handlers=set()),
                   severity, None, "GEMINI_API_KEY")
    assert ".env" in problem.fix


def test_missing_vendor_package(check, monkeypatch):
    monkeypatch.setattr(models, "is_installed", lambda provider_type: False)
    assert "[google]" in only(check(), "error").fix


# ── Together ─────────────────────────────────────────────────────────────────


def test_errors_come_first_and_include_python_and_no_keys(check):
    problems = check({
        WRITER: agent("owner_team: x\nmax_tokens: secret-gemini-key"),
        "tools/bad.py": "import nonexistent_package_xyz",
    })
    assert [p.severity for p in problems] == ["error", "error", "warning"]
    assert "tools/bad.py" in {p.file for p in problems}
    assert "secret-gemini-key" not in repr(problems)


@pytest.mark.parametrize("condition", [
    "'hi' in message and tone ~ 3", "tone != 'x' or tone ~ 3", "a == 'x' or b == 'y' and c == 'z'",
])
def test_every_part_of_a_condition_is_checked(check, condition):
    profile = "context/shared/p.context.md"
    only(check({
        WRITER: agent("context_files: [shared/p.context.md]"),
        profile: "---\ntype: profile\nconditionalIncludes:\n"
                 f"  - {{if: \"{condition}\", include: shared/style.context.md}}\n---\n",
    }), "error", profile, "conditionalIncludes")


@pytest.mark.parametrize("name", ["../x", "a/../../x", "..\\x", "/etc/x", ".."])
def test_names_that_lead_out_of_a_runs_folder(check, name):
    problems = check({
        WRITER: agent(name=f"'{name}'"),
        WORKFLOW: f"---\nname: '{name}'\nnodes:\n  - {{id: '{name}', agent: checker}}\n---\n",
    })
    found = {(p.file, p.setting) for p in problems if "folder" in p.message}
    assert found == {(WRITER, "name"), (WORKFLOW, "name"), (WORKFLOW, f"nodes.{name}.id")}


def test_names_with_slashes_and_dots_are_fine(check):
    problems = check({
        WRITER: agent(name="team/writer"),
        WORKFLOW: "---\nname: v1..2\nnodes:\n  - {id: a/b, agent: team/writer}\n---\n",
    })
    assert not [p for p in problems if p.severity == "error"]


def test_unsaved_text_is_used_instead_of_the_file(check, tmp_path):
    check()
    root = tmp_path / "context"
    files = ConfigFiles(root, {
        root / "agents/writer.prompt.md": "---\nname: author\n---\nNew",
        root / "agents/checker.prompt.md": None,
        root / "agents/extra.prompt.md": "---\nname: extra\n---\nExtra",
        root / "more/tone.context.md": "Calm",
    })
    settings = load_settings(tmp_path)[0]
    found = inspect_project(
        tmp_path, settings, load_python(tmp_path), load_environment(tmp_path), running=False,
        extra_tools=None, extra_handlers=None, files=files,
    )
    assert {name: found.get_agent(name)[1] for name in found.agents} == {
        "author": "New", "extra": "Extra"}
    assert found.get_context_body("more/tone.context.md") == "Calm"
    assert found.get_context_body("shared/style.context.md") == "Be brief."
    assert {p.file for p in found.problems_for("workflow", "report")} == {WORKFLOW}
    assert found.problems_for("agent", "extra") == []

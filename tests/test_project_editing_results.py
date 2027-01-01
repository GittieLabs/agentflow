"""Changing what an agent gives back, and the steps that use it."""
from __future__ import annotations

import pytest

from agentflow import Project
from agentflow.config.parser import parse_prompt_string
from agentflow.project.editing import Edit, NamedResult, Start
from agentflow.project.saving import NotSaved
from tests.pretend import FILES, SECRET
from tests.test_results import test_mistakes as mistakes

PLAN, OTHER = "context/agents/plan.prompt.md", "context/agents/other.prompt.md"
ARTICLE, SHORT = "context/workflows/article.workflow.md", "context/workflows/short.workflow.md"
PROJECT = {
    PLAN: "---\nname: plan\nreturns:\n  title: text  # short\n  sections: list\n---\nPlan.\n",
    ARTICLE: """---
name: article
nodes:
  - {id: first, agent: plan, next: [write, show]}  # Begins
  - {id: write, agent: writer, foreach: first.artifacts.sections, inputs: {about: first.artifacts.title, item: __loop__.text}}
  - {id: show, agent: writer, inputs: {message: first.artifacts.title}}
---
""",
    SHORT: """---
name: short
nodes:
  - {id: plan, agent: plan, next: each}
  - {id: each, agent: plan, foreach: plan.artifacts.sections, inputs: {message: __loop__.text}, next: last}
  - {id: last, agent: writer, inputs: {message: each.artifacts.results, other: plan.text}}
---
""",
}


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)

    def build(files=None):
        for name, text in {**FILES, **PROJECT, **(files or {})}.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return Project(tmp_path)

    return build


def named(name, was=None, kind="text", **settings):
    row = {"name": name, "was": was, "kind": kind, "about": "", "choices": [], "each": None,
           "optional": False}
    return {**row, **settings}


TITLE, SECTIONS = named("title", "title"), named("sections", "sections", "list")


def edit(project, returns, address="plan", start=None, **changes):
    start = start or Start("file", address)
    return Edit("agent", start, project.editor.open("agent", start).hash,
                {"returns": returns, **changes})


def preview(project, *args, **options):
    return project.editor.preview(edit(project, *args, **options))


def said(found):
    return [(problem.setting, " ".join(filter(None, [problem.message, problem.fix])))
            for problem in found.problems]


def takes(tmp_path, file=ARTICLE):
    """Return what each step uses, as its file has it."""
    nodes = parse_prompt_string((tmp_path / file).read_text())[0]["nodes"]
    return {node["id"]: [node.get("foreach"), *node.get("inputs", {}).values()] for node in nodes}


# ── Reading them ─────────────────────────────────────────────────────────────


def test_what_an_agent_gives_back(project):
    opened = project({PLAN: (
        "---\nname: plan\nreturns:\n  v: {kind: choice, choices: [a, b], about: Why, optional: true}\n"
        "  s: {kind: list, each: {h: text, n: {kind: number, about: Words}}}\n---\nPlan.\n"
    )}).editor.open("agent", Start("file", "plan"))
    assert opened.locked == {} and "returns" not in opened.others
    assert opened.values["returns"] == [
        named("v", "v", "choice", choices=["a", "b"], about="Why", optional=True),
        named("s", "s", "list", each=[
            {"name": "h", "kind": "text", "about": "", "choices": [], "optional": False},
            {"name": "n", "kind": "number", "about": "Words", "choices": [], "optional": False},
        ]),
    ]
    assert "returns" not in project().editor.open("agent", Start("file", "writer")).values


def test_choices(project):
    choices = project({"tools/plan.py": '''
from agentflow import handler

@handler(returns={"parts": list[str], "count": int})
def split(message, prior_outputs): ...

@handler
def other(message, prior_outputs): ...
'''}).editor.choices()
    assert choices.results["plan"] == [NamedResult("title", "text"), NamedResult("sections", "list")]
    assert choices.results["writer"] == []
    by_name = {each.name: each.results for each in choices.handlers}
    assert by_name == {"split": [NamedResult("parts", "list"), NamedResult("count", "number")],
                       "other": None, "broken": None}


def test_a_mistake_made_by_hand(project):
    made = project({PLAN: "---\nname: plan\nreturns: {title: picture}\n---\nPlan.\n"})
    opened = made.editor.open("agent", Start("file", "plan"))
    message = ("This has a mistake that has to be fixed in the file: There is no kind 'picture'. "
               "Use text, choice, yes or no, number or list.")
    assert opened.locked == {"returns": message}
    assert said(preview(made, [TITLE])) == [("returns", message)]
    other = preview(made, [], body="New")  # The rest can still be changed
    assert other.blocked
    start = Start("file", "plan")
    assert not made.editor.preview(
        Edit("agent", start, made.editor.open("agent", start).hash, {"body": "New"})).blocked


def test_an_api_key_in_one(project):
    made = project({PLAN: f"---\nname: plan\nreturns: {{t: {{kind: text, about: {SECRET}}}}}\n---\nP\n"})
    opened = made.editor.open("agent", Start("file", "plan"))
    assert "API key" in opened.locked["returns"] and SECRET not in str(opened)
    made = project()
    each = [{"name": "h", "kind": "text", "about": SECRET, "choices": [], "optional": False}]
    found = preview(made, [
        {**TITLE, "about": f"x {SECRET}"}, {**SECTIONS, "each": each},
        named("v", kind="choice", choices=["a", SECRET]),
    ])
    assert [setting for setting, _ in said(found)] == [
        "returns.0.about", "returns.1.each.0.about", "returns.2.choices"]
    assert all("API keys" in message for _, message in said(found)) and SECRET not in str(found)


# ── Changing them ────────────────────────────────────────────────────────────


def test_adding_and_describing_results(project, tmp_path):
    made = project()
    each = [{"name": "heading", "kind": "text", "about": "Short", "choices": [], "optional": False}]
    made.editor.save(edit(made, [
        TITLE, {**SECTIONS, "each": each}, named("v", kind="choice", choices=["a", "b"], optional=True)]))
    assert (tmp_path / PLAN).read_text() == (
        "---\nname: plan\nreturns:\n  title: text  # short\n  sections:\n    kind: list\n    each:\n"
        "      heading:\n        kind: text\n        about: Short\n  v:\n    kind: choice\n"
        "    choices: [a, b]\n    optional: true\n---\nPlan.\n")
    assert made.editor.open("agent", Start("file", "plan")).values["returns"][1]["each"] == each


def test_a_new_agent_and_a_copy(project, tmp_path):
    made = project()
    made.editor.save(edit(made, [named("x")], start=Start("new"), name="Fresh", body="Hi"))
    assert "returns:\n  x: text\n" in (tmp_path / "context/agents/fresh.prompt.md").read_text()
    made.editor.save(edit(made, [named("y", "title")], start=Start("copy", "plan"), name="Copy"))
    assert "  y: text  # short\n" in (tmp_path / "context/agents/copy.prompt.md").read_text()
    assert takes(tmp_path)["show"] == [None, "first.artifacts.title"]


def test_nothing_changed(project):
    assert preview(project(), [TITLE, SECTIONS]).files == []


def test_back_to_text(project, tmp_path):
    made = project({ARTICLE: "", SHORT: ""})
    (tmp_path / ARTICLE).unlink()
    (tmp_path / SHORT).unlink()
    for empty in (None, []):
        found = preview(made, empty)
        assert not found.blocked and len(found.files) == 1
    made.editor.save(edit(made, []))
    assert (tmp_path / PLAN).read_text() == "---\nname: plan\n---\nPlan.\n"


async def test_renaming_a_result_changes_the_steps(project, tmp_path):
    made = project()
    changed = edit(made, [named("heading", "title"), SECTIONS])
    found = made.editor.preview(changed)
    assert [file.file for file in found.files] == [PLAN, ARTICLE] and not found.blocked
    made.editor.save(changed)
    assert takes(tmp_path) == {
        "first": [None], "show": [None, "first.artifacts.heading"],
        "write": ["first.artifacts.sections", "first.artifacts.heading", "__loop__.text"]}
    assert "# Begins" in (tmp_path / ARTICLE).read_text()
    assert [p for p in await made.check() if p.severity == "error" and p.file] == []


async def test_renaming_a_list_and_the_agent_at_once(project, tmp_path):
    made = project()
    changed = edit(made, [TITLE, named("parts", "sections", "list")], name="Planner")
    assert [file.file for file in made.editor.preview(changed).files] == [PLAN, ARTICLE, SHORT]
    made.editor.save(changed)
    assert takes(tmp_path)["write"][0] == "first.artifacts.parts"
    assert takes(tmp_path, SHORT) == {
        "plan": [None], "each": ["plan.artifacts.parts", "__loop__.text"],
        "last": [None, "each.artifacts.results", "plan.text"]}
    assert (tmp_path / SHORT).read_text().count("agent: Planner") == 2
    assert [p for p in await made.check() if p.severity == "error" and p.file] == []


def test_two_that_swap_names(project, tmp_path):
    made = project()
    made.editor.save(edit(made, [named("sections", "title"), named("title", "sections", "list")]))
    assert takes(tmp_path) == {
        "first": [None], "show": [None, "first.artifacts.sections"],
        "write": ["first.artifacts.title", "first.artifacts.sections", "__loop__.text"]}
    assert "  sections: text  # short\n  title: list\n" in (tmp_path / PLAN).read_text()


@pytest.mark.parametrize("returns, messages", [
    ([TITLE], ["The step 'write' in article uses 'sections'. Change what it receives first.",
               "The step 'each' in short uses 'sections'. Change what it receives first."]),
    ([], ["The step 'write' in article uses 'sections'. Change what it receives first.",
          "The step 'write' in article uses 'title'. Change what it receives first.",
          "The step 'show' in article uses 'title'. Change what it receives first.",
          "The step 'each' in short uses 'sections'. Change what it receives first."]),
    # Another one that takes its name would give these steps something else
    ([named("sections", "title")],
     ["The step 'write' in article uses 'sections'. Change what it receives first.",
      "The step 'each' in short uses 'sections'. Change what it receives first."]),
])
def test_removing_one_that_is_used(project, tmp_path, returns, messages):
    made = project()
    found = preview(made, returns)
    assert found.blocked and [problem.message for problem in found.problems] == messages
    assert {problem.setting for problem in found.problems} == {"returns"}
    with pytest.raises(NotSaved):
        made.editor.save(edit(made, returns))


def test_one_that_was_removed_and_added_again(project):
    found = preview(project(), [named("title"), SECTIONS])
    assert not found.blocked and [file.file for file in found.files] == [PLAN]


def test_a_list_that_is_repeated_for_stays_one(project):
    found = preview(project(), [TITLE, {**SECTIONS, "kind": "text"}])
    assert found.blocked
    assert "'sections' isn't a list." in [problem.message for problem in found.problems]


def test_an_earlier_version(project):
    """Steps use the names in the file as it is now, not as it was then."""
    made = project()
    made.editor.save(edit(made, [named("heading", "title"), SECTIONS, named("more")]))
    [version] = made.editor.versions("agent", "plan")
    start = Start("version", version=version.id)
    hash = made.editor.open("agent", Start("file", "plan")).hash
    found = made.editor.preview(Edit("agent", start, hash, {}))
    assert found.blocked and [problem.message for problem in found.problems][:1] == [
        "The step 'write' in article uses 'heading'. Change what it receives first."]
    found = made.editor.preview(
        Edit("agent", start, hash, {"returns": [named("heading", "title"), SECTIONS]}))
    assert not found.blocked and [file.file for file in found.files] == [PLAN]


def test_a_workflow_that_cannot_be_changed(project):
    shared = PROJECT[ARTICLE].replace("name: article", "name: article\nextra: &a 1\nmore: *a")
    made = project({ARTICLE: shared})
    found = preview(made, [named("heading", "title"), SECTIONS])
    assert found.blocked and [setting for setting, _ in said(found)] == ["returns"]
    assert ARTICLE in found.problems[0].message and "by hand" in found.problems[0].message
    broken = project({ARTICLE: "---\nname: [\n---\nplan title\n"})
    found = preview(broken, [named("heading", "title"), SECTIONS])
    assert found.blocked and ARTICLE in found.problems[0].message
    assert not preview(broken, [TITLE, SECTIONS, named("new")]).blocked


def test_another_agent_with_the_same_name(project, tmp_path):
    made = project({OTHER: "---\nname: plan\n---\nOther.\n"})
    start = Start("file", PLAN)
    hash = made.editor.open("agent", start).hash
    changes = {"returns": [named("heading", "title")], "name": "plan two"}
    found = made.editor.preview(Edit("agent", start, hash, changes))
    assert [file.file for file in found.files] == [PLAN]
    assert any("will now be the one in" in problem.message for problem in found.problems)


def test_trying_without_saving(project, tmp_path):
    made = project()
    plan = made.editor.plan(edit(made, [named("heading", "title"), SECTIONS]))
    assert plan.files is not None and "heading" in plan.files.read(tmp_path / ARTICLE)[0]["nodes"][2][
        "inputs"]["message"]
    assert "title" in takes(tmp_path)["show"][1]


# ── Mistakes ─────────────────────────────────────────────────────────────────


def as_rows(returns):
    def row(name, given):
        given = {"kind": given} if isinstance(given, str) else given
        each = given.get("each")
        return named(name, **{
            "kind": None, **given,
            "each": [row(*part) for part in each.items()] if isinstance(each, dict) else each})
    return [row(name, given) for name, given in returns.items()]


@pytest.mark.parametrize("returns, place, message", [
    case for case in mistakes.pytestmark[0].args[1]
    if isinstance(case[0], dict) and True not in case[0] and None not in case[0].values()
    and not any(word in case[1] for word in ("abuot", "zzz"))
    # The page sends parts as a list
    and not any(isinstance(each, dict) and isinstance(each.get("each"), str)
                for each in case[0].values())
])
def test_mistakes_at_their_position(project, returns, place, message):
    [name] = returns
    found = preview(project(), [TITLE, SECTIONS, *as_rows(returns)])
    rest = place[len(name):].lstrip(".").split(".")
    if rest[0] == "each" and len(rest) > 1:
        rest = ["each", "0", *(rest[2:] or ["name"])]
    assert said(found) == [(f"returns.2.{'.'.join(filter(None, rest)) or 'name'}", message)]
    assert found.blocked


@pytest.mark.parametrize("returns, setting, message", [
    ([TITLE, SECTIONS, named("title")], "returns.2.name", "Another result has this name."),
    ([TITLE, SECTIONS, named("")], "returns.2.name", "Give it a name."),
    ([{**SECTIONS, "each": [named("a"), named("a")]}, TITLE], "returns.0.each.1.name",
     "Another part has this name."),
    ([TITLE, {**SECTIONS, "was": "title"}], "returns", "This change couldn't be read."),
    ([{**TITLE, "was": "gone"}, SECTIONS], "returns", "This change couldn't be read."),
    (["title"], "returns", "This change couldn't be read."),
    ("title", "returns", "This change couldn't be read."),
    ([{"name": ["x"], "kind": "text"}], "returns", "This change couldn't be read."),
    ([{**SECTIONS, "each": "a"}], "returns", "This change couldn't be read."),
    ([{**SECTIONS, "each": [3]}], "returns", "This change couldn't be read."),
    ([named("x", kind=5)], "returns.0.kind", "There is no kind '5'. Use text, choice, yes or no, "
     "number or list."),
])
def test_other_mistakes(project, returns, setting, message):
    assert said(preview(project(), returns)) == [(setting, message)]


@pytest.mark.parametrize("value", [5, True, {"a": 1}, [None], [[1]], [{}], [{"name": None}],
                                   [named("x", choices=[["a"]], kind="choice")],
                                   [named("x", about=None, optional=None)]])
def test_values_of_any_type_are_answered(project, value):
    preview(project(), value)


def test_a_form_in_params(project):
    made = project({PLAN: "---\nname: plan\nparams: {response_format: {}}\n---\nPlan.\n",
                    ARTICLE: "---\nname: article\nnodes: [{id: a, agent: plan}]\n---\n",
                    SHORT: "---\nname: short\nnodes: [{id: a, agent: plan}]\n---\n"})
    found = preview(made, [named("title")])
    assert found.blocked and "'response_format' is also set by returns." in str(found.problems)

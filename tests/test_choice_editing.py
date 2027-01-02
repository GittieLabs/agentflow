"""Changing a choice in the page, and saving it without losing anything else in the file."""
from __future__ import annotations

import copy
import difflib
import json
import random
from dataclasses import asdict
from pathlib import Path

import pytest

from agentflow.config.schemas import WorkflowNode
from agentflow.project.editing import NamedResult, Start
from agentflow.project.settings_text import change_steps, new_file, read_settings
from agentflow.project.steps import StepProblem, apply_steps, steps_of
from tests import test_project_editing_results as results
from tests.pretend import SECRET, workflow
from tests.test_choice import WORDS
from tests.test_project_editing import edit, errors, make, outside, preview  # noqa: F401

FILE = """---
name: support
nodes:
  - id: sort
    agent: sorter
    next: which
  # Who should answer
  - id: which
    choose: first
    paths:
      # Money
      - when:
          # Asked about
          - value: sort.artifacts.team
            is: [billing]
          - value: sort.artifacts.amount
            above: 100  # dollars
        to: refund
      # Machines
      - name: Broken
        when:
          - value: sort.artifacts.team
            is: [technical]
        to: [fix, refund]
    otherwise: refund
  - id: refund
    agent: writer
  - id: fix
    agent: writer
---
Notes
"""
NODES = read_settings(FILE)[0]["nodes"]


def given(nodes=NODES, step="which"):
    """Return a choice as the page gets it, and sends it back."""
    return json.loads(json.dumps(next(asdict(each) for each in steps_of(nodes) if each.id == step)["choice"]))


def apply(choice, nodes=NODES, **options):
    return apply_steps(nodes, {"changed": {"which": {"choice": choice}}}, **options)


def rule(test="is", *values, value="sort.artifacts.team"):
    return {"source": {"name": "", "value": value, "step": value.split(".")[0], "artifact": None},
            "test": test, "values": list(values), "others": {}}


def path(*rules, to=("refund",), name=""):
    return {"name": name, "when": list(rules), "to": None if to is None else list(to), "others": {}}


def lines_changed(choice, text=FILE):
    """Save a choice, and return the lines that changed."""
    after = change_steps(text, apply(choice, read_settings(text)[0]["nodes"]))
    return [line for line in difflib.unified_diff(text.splitlines(), after.splitlines(), lineterm="", n=0)
            if not line.startswith(("---", "+++", "@@"))]


# ── Opening ──────────────────────────────────────────────────────────────────


def test_what_the_page_gets():
    sort, which, *_ = steps_of(NODES)
    assert sort.choice is None
    assert (which.next, which.inputs, which.when, which.stops_run, which.agent) == (["refund", "fix"], [], "ready", True, None)
    assert which.others == {}
    choice = given()
    assert (choice["take"], choice["otherwise"]) == ("first", ["refund"])
    money, broken = choice["paths"]
    assert (money["name"], money["to"], broken["name"], broken["to"]) == ("", ["refund"], "Broken", ["fix", "refund"])
    assert money["when"][0] == {
        "source": {"name": "", "value": "sort.artifacts.team", "step": "sort", "artifact": "team"},
        "test": "is", "values": ["billing"], "others": {}}
    assert (money["when"][1]["test"], money["when"][1]["values"]) == ("above", [100])


@pytest.mark.parametrize("case", WORDS, ids=lambda case: case["about"])
def test_every_choice_can_be_sent_back(case):
    nodes = [{"id": "which", **case["node"]}]
    choice = given(nodes)
    assert apply(choice, nodes) == [(0, nodes[0])]
    # Written from nothing, it means the same
    [(_, new)] = apply_steps([], {"added": [{"id": "which", "choice": choice}]})
    assert WorkflowNode(**new) == WorkflowNode(**nodes[0])
    assert list(new) == ["id", "choose", "paths", "otherwise"]


@pytest.mark.parametrize("wrong", [
    {"choose": "some"}, {"paths": None}, {"paths": 5}, {"paths": [5]}, {"paths": [{"when": 5, "to": "a"}]},
    {"paths": [{"when": [5], "to": "a"}]}, {"paths": [{"when": {"value": "a.text", "iss": 3}, "to": {"a": 1}}]},
    {"otherwise": None}, {"paths": [{"when": [{"value": 3, "is": {"a": 1}}], "goes": "x"}]}, {"agent": "a"},
])
def test_wrong_values_can_be_opened_and_are_kept(wrong):
    nodes = copy.deepcopy(NODES)
    nodes[1] |= wrong
    json.dumps(asdict(steps_of(nodes)[1]))
    assert apply(given(nodes), nodes)[1] == (1, nodes[1])
    assert apply_steps(nodes, {"changed": {"which": {"id": "where"}}})[1][1] == {**nodes[1], "id": "where"}


def test_settings_nobody_knows_stay_when_something_else_changes():
    nodes = copy.deepcopy(NODES)
    nodes[1]["paths"][0]["note"] = "Ask Sam"
    nodes[1]["paths"][0]["when"][0]["why"] = "x"
    choice = given(nodes)
    assert choice["paths"][0]["others"] == {"note": "Ask Sam"}
    choice["paths"][0]["to"] = ["fix"]
    found = apply(choice, nodes)[1][1]["paths"][0]
    assert found == {**nodes[1]["paths"][0], "to": "fix"}


# ── Mistakes ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("paths, otherwise, problems", [
    ([path(rule("is", "a"), to=None), path(rule("is", "b"))], None, [
        ("paths.0.to", "Choose where this path goes."), ("otherwise", "Choose where it goes otherwise.")]),
    ([], ["fix"], [("paths", "Add at least one path.")]),
    ([path()], ["fix"], [("paths.0.when", "Add a rule, so that it's clear when to take this path.")]),
    ([path(rule("is"))], [], [("paths.0.when.0", "Choose or write what it has to be.")]),
    ([path(rule("is", " "))], [], [("paths.0.when.0", "Choose or write what it has to be.")]),
    ([path(rule("contains", ""))], [], [("paths.0.when.0", "Write the text to find.")]),
    ([path(rule("is", "a"), rule("above", "lots"))], [], [("paths.0.when.1", "Write a number.")]),
    ([path(rule("above", True))], [], [("paths.0.when.0", "Write a number.")]),
    ([path(rule("below"))], [], [("paths.0.when.0", "Write a number.")]),
    ([path(rule("is", "a", value=""))], [], [("paths.0.when.0", "Choose what to look at.")]),
    ([path(rule("", "a"))], [], [("paths.0.when.0", "Choose how to compare it.")]),
    ([path(rule("is", "a"), to=["fix", "fix"])], [], [("paths.0.to", "This is chosen twice.")]),
    ([path(rule("is", "a"))], ["fix", "fix"], [("otherwise", "This is chosen twice.")]),
    ([path(rule("is", f"a {SECRET}"))], [], [("paths.0.when.0", "No keys.")]),
    ([path(rule("is", "a"), name=SECRET)], [], [("paths.0.name", "No keys.")]),
])
def test_what_cannot_be_saved(paths, otherwise, problems):
    with pytest.raises(StepProblem) as caught:
        apply({"take": "first", "paths": paths, "otherwise": otherwise},
              refuse=lambda text: "No keys." if SECRET in text else None)
    assert caught.value.problems == [("which", *problem) for problem in problems]


@pytest.mark.parametrize("sent", [
    5, {}, {"take": "some", "paths": [], "otherwise": []}, {"take": "first", "paths": 5, "otherwise": []},
    {"take": "first", "paths": [5], "otherwise": []}, {"take": "first", "paths": [path(5)], "otherwise": []},
    {"take": "first", "paths": [path(rule("eval", "a"))], "otherwise": []},
    {"take": "first", "paths": [path(rule("is", {"a": 1}))], "otherwise": []},
    {"take": "first", "paths": [path(rule("is", "a"), to=[3])], "otherwise": []},
    {"take": "first", "paths": [{**path(rule("is", "a")), "others": {"agent": "x"}}], "otherwise": []},
    {"take": "first", "paths": [path(rule("is", "a"))], "otherwise": "fix"},
    {"take": "first", "paths": [path(rule("has_items", "yes"))], "otherwise": []}, None,
])
def test_what_the_page_never_sends(sent):
    with pytest.raises(StepProblem, match="couldn't be read"):
        apply(sent)


@pytest.mark.parametrize("step, changes", [
    ("sort", {"choice": {"take": "first", "paths": [path(rule("is", "a"))], "otherwise": []}}),
    ("which", {"agent": "writer"}), ("which", {"repeats": {"value": "sort.artifacts.a"}}), ("which", {"when": "group"}),
])
def test_a_step_cannot_become_something_else(step, changes):
    with pytest.raises(StepProblem, match="couldn't be read"):
        apply_steps(NODES, {"changed": {step: changes}})


def test_where_a_choice_leads_is_worked_out():
    assert apply_steps(NODES, {"changed": {"which": {"next": ["nowhere"]}}}) == list(enumerate(NODES))


# ── Writing ──────────────────────────────────────────────────────────────────


def test_changing_one_value():
    choice = given()
    choice["paths"][0]["when"][0]["values"].append("refund")
    assert lines_changed(choice) == ["-            is: [billing]", "+            is: [billing, refund]"]


def test_changing_where_it_goes():
    choice = given()
    choice["paths"][0]["to"], choice["otherwise"], choice["take"] = [], ["fix", "refund"], "every"
    assert lines_changed(choice) == [
        "-    choose: first", "+    choose: every", "-        to: refund", "+        to: []",
        "-    otherwise: refund", "+    otherwise: [fix, refund]"]


def test_adding_a_path_first():
    choice = given()
    choice["paths"].insert(0, path(rule("left_out"), rule("contains", "a: b", value="sort.text"), name="None"))
    assert lines_changed(choice) == [
        "+      - name: None", "+        when:",
        "+          - value: sort.artifacts.team", "+            left_out: true", "+          - value: sort.text",
        "+            contains: 'a: b'", "+        to: refund"]


def test_moving_a_path_takes_its_comment_along():
    choice = given()
    choice["paths"].reverse()
    after = change_steps(FILE, apply(choice))
    assert after.index("# Machines\n      - name: Broken") < after.index("# Money\n      - when:")
    assert sorted(after.splitlines()) == sorted(FILE.splitlines())


def test_removing_a_path_and_changing_another_keeps_each_comment_with_its_path():
    choice = given()
    del choice["paths"][0]
    choice["paths"][0]["name"] = "Hardware"
    after = change_steps(FILE, apply(choice))
    assert "# Machines\n      - name: Hardware\n        when:\n          - value: sort.artifacts.team\n            is: [technical]\n" in after


def test_removing_a_rule_and_changing_another():
    choice = given()
    del choice["paths"][0]["when"][0]
    assert lines_changed(choice) == ["-          - value: sort.artifacts.team", "-            is: [billing]"]
    choice = given()
    choice["paths"][0]["when"][0] |= {"test": "is_not"}
    assert lines_changed(choice) == ["-            is: [billing]", "+            is_not: [billing]"]


def test_a_new_choice_has_a_line_for_each_setting():
    flat = workflow("support", "id: sort, agent: sorter, next: which", "id: refund, agent: writer")
    [text] = flat.values()
    choice = {"take": "first", "paths": [path(rule("is", "billing"), rule("above", 3, value="sort.artifacts.amount"))],
              "otherwise": []}
    nodes = read_settings(text)[0]["nodes"]
    after = change_steps(text, apply_steps(nodes, {"added": [{"after": "sort", "id": "which", "choice": choice}]}))
    assert """
  - id: which
    choose: first
    paths:
      - when:
          - value: sort.artifacts.team
            is: [billing]
          - value: sort.artifacts.amount
            above: 3
        to: refund
    otherwise: []
  - {id: refund""" in after


def test_a_choice_on_one_line_stays_on_one():
    [text] = workflow(
        "support", "id: which, choose: first, paths: [{when: [{value: __initial__.text, is: a}], to: b}], otherwise: []",
        "id: b, agent: writer").values()
    choice = given(read_settings(text)[0]["nodes"])
    choice["paths"][0]["when"][0]["values"] = ["a", "c"]
    removed, added = lines_changed(choice, text)
    assert added[1:] == removed[1:].replace("is: a", "is: [a, c]")


@pytest.mark.parametrize("style", ["      - {when: [{value: sort.text, is: a}], to: b}  # kept\n",
                                   "      - when: [{value: sort.text, is: a}]  # kept\n        to: b\n",
                                   "      - when:\n          - {value: sort.text, is: a}  # kept\n        to: b\n",
                                   "      - when: {value: sort.text, is: a}  # kept\n        to: b\n"])
def test_other_ways_of_writing_one(style):
    text = f"---\nname: a\nnodes:\n  - id: which\n    choose: first\n    paths:\n{style}    otherwise: []\n---\n"
    choice = given(read_settings(text)[0]["nodes"])
    choice["paths"][0]["when"][0]["values"] = ["c"]
    after = change_steps(text, apply(choice, read_settings(text)[0]["nodes"]))
    assert after == text.replace("is: a", "is: c")


def test_random_path_edits():
    """Every edit can be saved, reads back as wanted, and keeps the comments above what stays."""
    rnd = random.Random(7)

    def some_rule():
        test = rnd.choice(["is", "above", "contains", "left_out"])
        return rule(test, *{"is": [rnd.choice(["yes", "a: b", "3", 3])], "above": [rnd.choice([1, 2.5])],
                            "contains": ["# x"], "left_out": []}[test], value=f"sort.artifacts.{rnd.choice('abc')}")

    def some_path():
        return path(*(some_rule() for _ in range(rnd.randint(1, 3))), to=rnd.choice([["a"], ["a", "b"], []]),
                    name=rnd.choice(["", f"P{rnd.randint(0, 99)}"]))

    for _ in range(300):
        choice = {"take": "first", "paths": [some_path() for _ in range(rnd.randint(1, 4))], "otherwise": ["a"]}
        made = [node for _, node in apply_steps([], {"added": [{"id": "which", "choice": choice}, {"id": "a", "agent": "x"}]})]
        lines = new_file({"name": "w", "nodes": made}, "Notes\n", spread=True).splitlines()
        marked = []
        for line in lines:
            if line.lstrip().startswith("- ") and len(marked) > 3:
                marked.append(f"{' ' * (len(line) - len(line.lstrip()))}# note {len(marked)}.")
            marked.append(line)
        text = "\n".join(marked) + "\n"
        nodes = read_settings(text)[0]["nodes"]
        new = given(nodes)
        for _ in range(rnd.randint(1, 3)):
            paths, what = new["paths"], rnd.choice(["add", "remove", "move", "rule", "value"])
            if what == "add":
                paths.insert(rnd.randint(0, len(paths)), some_path())
            elif what == "remove" and len(paths) > 1:
                paths.pop(rnd.randrange(len(paths)))
            elif what == "move":
                rnd.shuffle(paths)
            elif what == "rule":
                rnd.choice(paths)["when"].insert(0, some_rule())
            else:
                rnd.choice(rnd.choice(paths)["when"])["source"]["value"] = "sort.artifacts.z"
        after = change_steps(text, apply(new, nodes))
        saved = given(read_settings(after)[0]["nodes"])
        for each in (new, saved):  # What the page works out from where it comes from
            for one in [one for every in each["paths"] for one in every["when"]]:
                one["source"] = one["source"]["value"]
        assert saved == new
        assert all(line in after for line in marked if "# note" in line)


# ── In a project ─────────────────────────────────────────────────────────────

RULES = "context/workflows/rules.workflow.md"
WITH_RULES = {RULES: """---
name: rules
nodes:
  - {id: first, agent: plan, next: which}
  - id: which
    choose: first
    paths:
      - when: {value: first.artifacts.title, is: a}  # short
        to: last
      - when:
          - {value: first.artifacts.sections, has_items: yes}
          - {value: first.text, contains: title}
        to: last
    otherwise: []
  - {id: last, agent: writer, inputs: {message: first.text}}
---
"""}
project = results.project


def test_renaming_results_changes_rules(project, tmp_path):
    made = project(WITH_RULES)
    made.editor.save(results.edit(made, [results.named("sections", "title"), results.named("title", "sections", "list")]))
    before = WITH_RULES[RULES]
    assert (tmp_path / RULES).read_text() == before.replace("artifacts.title", "artifacts.x").replace(
        "artifacts.sections", "artifacts.title").replace("artifacts.x", "artifacts.sections")


def test_removing_a_result_that_a_rule_uses(project):
    made = project(WITH_RULES)
    found = made.editor.preview(results.edit(made, [results.named("title", "title")]))
    assert "The step 'which' in rules uses 'sections'. Change what it receives first." in [p.message for p in found.problems]


def test_renaming_an_agent_leaves_rules_alone(project, tmp_path):
    made = project(WITH_RULES)
    made.editor.save(results.edit(made, [results.TITLE, results.SECTIONS], name="planner"))
    assert (tmp_path / RULES).read_text() == WITH_RULES[RULES].replace("agent: plan", "agent: planner")


SUPPORT = "context/workflows/support.workflow.md"
SORTER = "context/agents/sorter.prompt.md"
TEAM = results.named("team", "team", "choice", choices=["billing", "technical"])


@pytest.fixture
def support(make):  # noqa: F811
    return make({SUPPORT: FILE.replace("agent: writer\n", "agent: writer\n    inputs: {message: sort.text}\n"), SORTER:
                 "---\nname: sorter\nreturns:\n  team: {kind: choice, choices: [billing, technical]}\n  amount: number\n---\nSort."})


def test_taking_away_an_answer_that_a_rule_uses(support):
    amount = results.named("amount", "amount", "number")
    found = preview(support, "agent", "sorter", returns=[{**TEAM, "choices": ["billing", "other"]}, amount])
    [problem] = [problem for problem in found.problems if problem.severity == "error"]
    assert (problem.file, problem.setting) == (SUPPORT, "nodes.which.paths.1.when.0")
    assert problem.message == "'technical' isn't one of the answers of 'team'." and found.blocked


def test_mistakes_in_a_choice_stop_saving(support):
    choice = given()
    choice["paths"][1]["when"][0]["values"] = ["tecnical"]
    choice["paths"][0]["to"] = ["gone"]
    found = preview(support, "workflow", "support", steps={"changed": {"which": {"choice": choice}}})
    assert found.blocked and [place for place, _ in errors(found)] == ["nodes.which.paths.0.to"]
    choice["paths"][0]["to"] = None
    found = preview(support, "workflow", "support", steps={"changed": {"which": {"choice": choice}}})
    assert errors(found) == [("nodes.which.paths.0.to", "Choose where this path goes.")]
    choice["paths"][0]["to"] = ["refund"]
    found = preview(support, "workflow", "support", steps={"changed": {"which": {"choice": choice}}})
    assert found.blocked and errors(found) == [
        ("nodes.which.paths.1.when.0", "'tecnical' isn't one of the answers of 'team'.")]


def test_a_choice_holding_a_key_is_locked(make):  # noqa: F811
    editor = make({SUPPORT: FILE.replace("above: 100", f"contains: {SECRET}")})
    found = editor.open("workflow", Start("file", "support"))
    assert SECRET not in str(found) and "steps.which.choice" in found.locked


def test_the_page_gets_the_answers_of_a_result(support):
    assert support.choices().results["sorter"] == [
        NamedResult("team", "choice", ["billing", "technical"]), NamedResult("amount", "number")]

"""Whether a step can run without others, and choices that can't work."""
from __future__ import annotations

import itertools
import random
import time

import pytest

from agentflow.config.schemas import WorkflowConfig
from agentflow.project.paths import all_before, can_run_without
from agentflow.workflow.dag import WorkflowDAG
from tests.test_project_checks import check, only, outside, steps  # noqa: F401

WORKFLOW = "context/workflows/report.workflow.md"


def dag(nodes):
    return WorkflowDAG(WorkflowConfig(name="w", nodes=nodes))


def outcomes(node):
    """Every set of steps that one step can lead to."""
    if "choose" not in node:
        return [set(node.get("next", []))]
    paths = [set(path["to"]) for path in node["paths"]]
    most = 1 if node["choose"] == "first" else len(paths)
    some = [set().union(*each) for size in range(1, most + 1) for each in itertools.combinations(paths, size)]
    return [*some, set(node["otherwise"])]


def by_trying_everything(nodes, step, sources):
    first = {node["id"] for node in nodes} - {to for node in nodes for each in outcomes(node) for to in each}
    for taken in itertools.product(*map(outcomes, nodes)):
        ran = set(first)
        for node, to in zip(nodes, taken):
            if node["id"] in ran:
                ran |= to
        if step in ran and not ran & sources:
            return True
    return False


def test_it_agrees_with_trying_everything():
    rnd, found = random.Random(1), {True: 0, False: 0}
    for seed in range(1500):
        names = [f"s{number}" for number in range(rnd.randint(3, 8))]
        nodes = []
        for number, name in enumerate(names):
            def some():
                later = names[number + 1:]  # noqa: B023
                return rnd.sample(later, min(len(later), rnd.randint(0, 2)))
            when = {"value": "__initial__.text", "is": "a"}
            nodes.append({"id": name, "handler": "h", "next": some()} if rnd.random() < 0.6 else {
                "id": name, "choose": rnd.choice(["first", "every"]), "otherwise": some(),
                "paths": [{"when": when, "to": some()} for _ in range(2)]})
        step = rnd.choice(names[1:])
        before = sorted(all_before(dag(nodes), step))
        if not before:
            continue
        sources = set(rnd.sample(before, min(len(before), rnd.randint(1, 2))))
        answer = by_trying_everything(nodes, step, sources)
        assert can_run_without(dag(nodes), step, sources) == answer, seed
        found[answer] += 1
    assert min(found.values()) > 50, found


def many_choices():
    nodes = []
    for number in range(20):
        after = f"c{number + 1}" if number < 19 else "end"
        nodes.append({"id": f"c{number}", "choose": "first", "otherwise": after, "paths": [
            {"when": {"value": "__initial__.text", "is": str(path)}, "to": f"p{number}_{path}"} for path in range(4)]})
        for path in range(4):
            nodes += [{"id": f"p{number}_{path}", "handler": "h", "next": f"q{number}_{path}"},
                      {"id": f"q{number}_{path}", "handler": "h", "next": after}]
    return [*nodes, {"id": "end", "handler": "h"}]


def test_a_large_workflow_takes_little_time():
    graph = dag(many_choices())
    started = time.perf_counter()
    assert len(graph.nodes) == 181
    assert can_run_without(graph, "end", {"p0_0"})
    assert not can_run_without(graph, "end", {"c19"})
    assert time.perf_counter() - started < 1


def test_too_many_combinations_say_nothing():
    nodes = [{"id": "which", "choose": "every", "otherwise": "end", "paths": [
        {"when": {"value": "__initial__.text", "is": str(path)}, "to": f"p{path}"} for path in range(30)]},
        *({"id": f"p{path}", "handler": "h", "next": "end"} for path in range(30)), {"id": "end", "handler": "h"}]
    started = time.perf_counter()
    assert not can_run_without(dag(nodes), "end", {"p1"})
    assert time.perf_counter() - started < 1


# ── What check says ──────────────────────────────────────────────────────────

SORTER = ("---\nname: sorter\nreturns:\n  team: {kind: choice, choices: [billing, Technical]}\n  urgent: yes or no\n"
          "  amount: number\n  note: text\n  parts: list\n---\nSort it.")
SORT = "id: sort, agent: sorter, next: which"
AFTER = ("id: refund, agent: writer, inputs: {message: sort.text}, next: reply",
         "id: ask, agent: writer, inputs: {message: sort.text}, next: reply",
         "id: reply, agent: checker, inputs: {a: refund.text, b: ask.text}")


def which(*rules, to="refund", otherwise="ask", more="", choose="first"):
    when = ", ".join(f"{{value: sort.artifacts.{rule}}}" for rule in rules)
    return f"id: which, choose: {choose}, paths: [{{when: [{when}], to: {to}}}{more}], otherwise: {otherwise}"


@pytest.fixture
def found(check):  # noqa: F811
    def run(*nodes):
        return check({WORKFLOW: steps(*nodes), "context/agents/sorter.prompt.md": SORTER})
    return run


def choose(found, *rules, **more):
    return found(SORT, which(*rules, **more), *AFTER)


@pytest.mark.parametrize("rule", [
    "team, is: billing", "team, is: [technical]", "team, is_not: [billing]", "team, left_out: yes",
    "urgent, is: yes", "urgent, is: 'no'", "amount, above: 3", "amount, is: '3'", "note, contains: a", "note, is: a",
    "parts, has_items: no"])
def test_rules_that_suit_what_they_look_at(found, rule):
    assert choose(found, rule) == []


def test_rules_for_text(found):
    for reference in ("sort.text", "__initial__.text"):
        nodes = [SORT, f"id: which, choose: first, paths: [{{when: [{{value: {reference}, contains: a}}], to: refund}}], "
                       "otherwise: ask", *AFTER]
        assert found(*nodes) == []


@pytest.mark.parametrize("rule, message, fix", [
    ("teams, is: billing", "'sort' doesn't give back 'teams'.", "Did you mean 'team'?"),
    ("team, is: biling", "'biling' isn't one of the answers of 'team'.", "Did you mean 'billing'?"),
    ("team, is: [billing, 3]", "'3' isn't one of the answers of 'team'.", "The answers here are: Technical, billing."),
    ("team, above: 3", "'team' is one of a list, so a rule can't use 'above' for it.", "Use is, is_not or left_out."),
    ("urgent, contains: a", "'urgent' is yes or no, so a rule can't use 'contains' for it.", "Use is or left_out."),
    ("note, at_least: 3", "'note' is text, so a rule can't use 'at_least' for it.", "Use is, contains or left_out."),
    ("parts, is: a", "'parts' is a list, so a rule can't use 'is' for it.", "Use has_items or left_out."),
    ("amount, is_not: 3", "'amount' is a number, so a rule can't use 'is_not' for it.",
     "Use is, above, at_least, below, at_most or left_out."),
    ("amount, is: lots", "'lots' isn't a number, so this never fits.", "Write a number."),
    ("urgent, is: maybe", "'maybe' isn't yes or no, so this never fits.", "Write yes or no."),
])
def test_rules_that_cannot_work(found, rule, message, fix):
    problem = only(choose(found, "team, is: billing", rule), "error", WORKFLOW, "nodes.which.paths.0.when.1")
    assert (problem.message, problem.fix) == (message, fix)


def rule_of(found, reference):
    return found(SORT, f"id: which, choose: first, paths: [{{when: [{{value: {reference}, is: a}}], to: refund}}], "
                       "otherwise: ask", *AFTER)


@pytest.mark.parametrize("reference, message", [
    ("reply.text", "The step 'reply' may not have finished before 'which' starts."),
    ("sotr.text", "There is no step called 'sotr'."),
    ("billing", "This rule doesn't say what to look at."),
    ("__loop__.text", "'__loop__' only exists in a repeated step."),
])
def test_what_a_rule_looks_at(found, reference, message):
    assert only(rule_of(found, reference), "error", WORKFLOW, "nodes.which.paths.0.when.0").message == message


def test_a_rule_for_a_result_of_a_step_without_any_is_a_mistake(found):
    problem = only(found(
        "id: sort, agent: checker, next: which", which("team, is: a"), *AFTER), "error", WORKFLOW,
        "nodes.which.paths.0.when.0")
    assert "doesn't give back named results" in problem.message


@pytest.mark.parametrize("place, setting", [({"to": "refnud"}, "paths.0.to"), ({"otherwise": "refnud"}, "otherwise")])
def test_places_that_do_not_exist(found, place, setting):
    nodes = [SORT, which("team, is: billing", **{"otherwise": "reply", **place}), *AFTER[:1], "id: reply, agent: checker, inputs: {message: sort.text}"]
    problem = only(found(*nodes), "error", WORKFLOW, f"nodes.which.{setting}")
    assert problem.message == "There is no step called 'refnud'." and "'refund'" in problem.fix


def test_mistakes_in_a_choice_name_the_step_and_the_path(check):  # noqa: F811
    node = which("team, is: billing").replace("is: billing", "above: lots")
    problem = only(check({WORKFLOW: steps(SORT, node, *AFTER), "context/agents/sorter.prompt.md": SORTER}),
                   "error", WORKFLOW, "nodes.which.paths.0.when.0.above")
    assert (problem.message, problem.fix) == ("Write a number.", "Don't put quotes around it.")


@pytest.mark.parametrize("first, second, never", [
    ("team, is: billing", "team, is: billing", True), ("team, is: [billing, technical]", "team, is: BILLING", True),
    ("team, is: billing", "team, is: [billing, technical]", False),
    ("team, is_not: billing", "team, is_not: [billing, technical]", True),
    ("amount, above: 3", "amount, above: 5", True), ("amount, above: 5", "amount, above: 3", False),
    ("amount, at_most: 5", "amount, at_most: 3", True), ("amount, below: 5", "amount, above: 5", False),
    ("note, contains: a", "note, contains: BAD", True), ("note, contains: bad", "note, contains: a", False),
    ("parts, has_items: yes", "parts, has_items: no", False), ("urgent, left_out: yes", "urgent, left_out: yes", True),
])
def test_a_path_that_an_earlier_one_covers(found, first, second, never):
    more = f", {{when: [{{value: sort.artifacts.{second}}}, {{value: sort.text, contains: x}}], to: ask}}"
    problems = choose(found, first, more=more)
    if never:
        problem = only(problems, "error", WORKFLOW, "nodes.which.paths.1.when")
        assert problem.message == "This path is never taken, as path 1 takes everything that fits it."
    assert bool(problems) == never
    assert choose(found, first, more=more, choose="every") == []


def reply(takes):
    return [SORT, which("team, is: billing"), *AFTER[:2], f"id: reply, agent: checker, {takes}"]


def test_taking_from_a_step_that_sometimes_runs(found):
    problem = only(found(*reply("inputs: {message: refund.text}")), "warning", WORKFLOW, "nodes.reply.inputs.message")
    assert problem.message == "'refund' doesn't run on every path to 'reply'."
    assert problem.fix == "Add what the other paths give."
    alone = only(found(*reply("inputs: {a: refund.text, note: Be brief.}")), "warning", WORKFLOW, "nodes.reply.inputs.a")
    assert alone.message == problem.message
    listed = only(found(*reply("foreach: refund.artifacts.items, inputs: {message: __loop__.text}")), "warning",
                  WORKFLOW, "nodes.reply.foreach")
    assert listed.message == problem.message and listed.fix == "Repeat for a list from a step that runs on every path."


def test_steps_beside_each_other_and_choices_in_a_row_are_fine(found):
    split = [SORT, which("team, is: billing", to="[refund, look_up]", otherwise="[]"),
             "id: refund, agent: writer, inputs: {message: sort.text}, next: end",
             "id: look_up, agent: checker, inputs: {message: sort.text}, next: end",
             "id: end, agent: checker, inputs: {message: refund.text}"]
    assert found(*split) == []
    row = [SORT, which("team, is: billing", otherwise="inner"),
           "id: refund, agent: writer, inputs: {message: sort.text}, next: inner",
           "id: inner, choose: first, paths: [{when: [{value: refund.text, left_out: yes}], to: a}], otherwise: []",
           "id: a, agent: checker, inputs: {message: sort.text}"]
    assert found(*row) == []  # A rule can look at a step that sometimes runs


def test_parts_that_may_all_be_missing(found):
    nodes = reply("inputs: {a: refund.text, b: refund.artifacts.items, c: late.text}")
    nodes[3] = "id: ask, agent: writer, inputs: {message: sort.text}, next: [reply]"
    nodes[2] = "id: refund, agent: writer, inputs: {message: sort.text}, next: late"
    nodes.insert(3, "id: late, agent: checker, inputs: {message: refund.text}, next: reply")
    problem = only(found(*nodes), "warning", WORKFLOW, "nodes.reply.inputs")
    assert problem.message == "On some paths to 'reply', none of what it receives exists."
    assert problem.fix == "Add what the other paths give."


def test_a_path_to_a_step_that_one_beside_the_choice_leads_to(found):
    nodes = ["id: sort, agent: sorter, next: [which, side]", which("team, is: billing", otherwise="[]"),
             "id: side, agent: writer, inputs: {message: sort.text}, next: refund",
             "id: refund, agent: writer, inputs: {message: sort.text}"]
    problem = only(found(*nodes), "warning", WORKFLOW, "nodes.which.paths.0.to")
    assert problem.message == "'refund' always runs, as 'side' leads to it too."


def test_a_path_to_a_step_that_one_on_another_path_leads_to(found):
    """What leads to it only runs on some paths, so it doesn't always run."""
    nodes = [SORT, which("team, is: billing", otherwise="ask"),
             "id: ask, agent: writer, inputs: {message: sort.text}, next: refund",
             "id: refund, agent: writer, inputs: {message: sort.text}"]
    assert not [p for p in found(*nodes) if "always runs" in p.message]


def test_nothing_is_said_about_a_step_with_too_many_ways_to_it():
    """An answer that isn't known isn't a yes or a no."""
    nodes = [{"id": "which", "choose": "every", "otherwise": "end", "paths": [
        {"when": {"value": "__initial__.text", "is": str(path)}, "to": f"p{path}"} for path in range(30)]},
        *({"id": f"p{path}", "handler": "h", "next": "end"} for path in range(30)), {"id": "end", "handler": "h"}]
    assert can_run_without(dag(nodes), "end", {"p1"}) is None


@pytest.mark.parametrize("value", [
    "sort.artifacts", "sort.team", "sort.artifacts.team.name", "sort.text.team", "__initial__.artifacts.team"])
def test_a_rule_that_looks_at_nothing_that_exists(found, value):
    nodes = [SORT, "id: which, choose: first, otherwise: [], paths: [{when: {value: %s, is: billing}, to: refund}]" % value,
             "id: refund, agent: writer, inputs: {message: sort.text}"]
    problem = only(found(*nodes), "error", WORKFLOW, "nodes.which.paths.0.when.0")
    assert problem.message == f"'{value}' isn't something a rule can look at."


def test_a_path_to_a_step_that_runs_anyway(found):
    nodes = ["id: sort, agent: sorter, next: [which, refund]", which("team, is: billing", otherwise="[]"),
             "id: refund, agent: writer, inputs: {message: sort.text}"]
    problem = only(found(*nodes), "warning", WORKFLOW, "nodes.which.paths.0.to")
    assert problem.message == "'refund' always runs, as 'sort' leads to it too."
    assert problem.fix == "Remove one of the two lines."


def test_a_path_straight_to_where_paths_meet_is_fine(found):
    assert found(SORT, which("team, is: billing", otherwise="reply"), AFTER[0],
                 "id: reply, agent: checker, inputs: {asked: __initial__.text, a: refund.text, b: sort.text}") == []


@pytest.mark.parametrize("takes, setting", [
    ("inputs: {message: which.text}", "inputs.message"), ("foreach: which.artifacts.to", "foreach")])
def test_a_choice_passes_nothing_on(found, takes, setting):
    problem = only(found(*reply(takes)), "error", WORKFLOW, f"nodes.reply.{setting}")
    assert problem.message == "'which' is a choice, so it passes nothing on."
    assert problem.fix == "Use the output of a step before it."


def test_every_step_can_use_the_runs_message(found):
    assert found("id: a, agent: writer, next: b", "id: b, agent: checker, inputs: {message: __initial__.text}") == []
    problem = only(found("id: a, agent: writer, next: b", "id: b, agent: checker, foreach: __initial__.text, "
                         "inputs: {message: __loop__.text}"), "error", WORKFLOW, "nodes.b.foreach")
    assert problem.message == "A step can only repeat for a list."


def test_an_empty_message_after_a_choice(found):
    nodes = ["id: which, choose: first, paths: [{when: [{value: __initial__.text, contains: a}], to: a}], otherwise: []",
             "id: a, agent: writer"]
    problem = only(found(*nodes), "warning", WORKFLOW, "nodes.a.inputs")
    assert problem.fix == "Say what it should receive, such as the run's message (inputs: {message: __initial__.text})."
    nodes = [SORT, which("team, is: billing", otherwise="[]"), "id: refund, agent: writer"]
    assert "the output of 'sort'" in only(found(*nodes), "warning", WORKFLOW, "nodes.refund.inputs").fix

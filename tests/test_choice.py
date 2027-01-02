"""What a choice says, and how it is decided."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from agentflow.config.schemas import WorkflowNode
from agentflow.types import NodeOutput
from agentflow.workflow.choice import SUITABLE, Undecided, decide, label_of, lines_of

WORDS = json.loads((Path(__file__).parent / "data/choice_words.json").read_text())


def choice(*paths, otherwise="other", choose="first"):
    return WorkflowNode(id="which", choose=choose, paths=list(paths), otherwise=otherwise)


def path(*rules, to="a", **more):
    return {"when": [{"value": "sort.artifacts.team", **rule} for rule in rules], "to": to, **more}


def sort(text="", returns=("team", "amount"), **artifacts):
    return {"sort": NodeOutput("sort", "", text, artifacts=artifacts, returns=returns)}


@pytest.mark.parametrize("rule, value, fits", [
    ({"is": "billing"}, "billing", True), ({"is": ["a", "billing"]}, " Billing\n", True),
    ({"is": "bill"}, "billing", False),
    ({"is_not": ["a", "b"]}, "c", True), ({"is_not": "a"}, "A", False),
    ({"is": True}, True, True), ({"is": "yes"}, True, True), ({"is": "no"}, False, True),
    ({"is": True}, "yes", True), ({"is": 1}, True, False),
    ({"is": 3}, 3.0, True), ({"above": 100}, 100, False), ({"above": 100}, 100.5, True),
    ({"at_least": 100}, 100, True), ({"below": 1.5}, 1, True), ({"at_most": 0}, 0, True),
    ({"contains": "REFUND"}, "a refund, please", True), ({"contains": "$1.50"}, "costs $1.50", True),
    ({"contains": "x.z"}, "xyz", False),
    ({"has_items": True}, ["a"], True), ({"has_items": False}, [], True),
    ({"has_items": True}, [], False),
    ({"left_out": True}, None, True), ({"left_out": True}, "", False),
    ({"is": "a"}, None, False), ({"is_not": "a"}, None, False), ({"above": 1}, None, False),
])
def test_rules(rule, value, fits):
    assert decide(choice(path(rule)), sort(team=value)).to == (["a"] if fits else ["other"])


@pytest.mark.parametrize("rule, value, says", [
    ({"above": 1}, "lots", "'team' was 'lots', which isn't a number."),
    ({"above": 1}, "3", "isn't a number"), ({"above": 1}, True, "isn't a number"),
    ({"above": 1}, float("nan"), "isn't a number"),
    ({"has_items": True}, "a", "isn't a list"), ({"is": "a"}, ["a"], "is a list"),
    ({"contains": "a"}, ["a"], "is a list"),
])
def test_values_a_rule_cannot_judge(rule, value, says):
    with pytest.raises(Undecided, match=says):
        decide(choice(path(rule)), sort(team=value))


def test_the_first_path_that_fits_is_taken():
    node = choice(path({"is": "x"}), path({"is": "b"}, to="b"), path({"is_not": "c"}, to="c"))
    found = decide(node, sort(team="b"))
    assert (found.paths, found.to) == (["b"], ["b"])


def test_every_path_that_fits_can_be_taken():
    node = choice(
        path({"is": "b"}, to=["b", "c"]), path({"is_not": "x"}, to=["c", "d"]),
        path({"is": "x"}), choose="every")
    found = decide(node, sort(team="b"))
    assert (found.paths, found.to) == (["b", "not x"], ["b", "c", "d"])
    assert decide(node, sort(team="x")).to == ["a"]


def test_otherwise_is_for_answers_that_fit_nothing():
    found = decide(choice(path({"is": "b"}), otherwise=[]), sort(team="c"))
    assert (found.paths, found.to, found.why) == ([], [], "No path fits: team was c")


def test_every_rule_in_a_path_has_to_fit():
    both = choice(path({"is": "b"}, {"value": "sort.artifacts.amount", "above": 5}))
    assert decide(both, sort(team="b", amount=6)).to == ["a"]
    assert decide(both, sort(team="b", amount=5)).to == ["other"]
    # The first that doesn't fit ends the path, so what comes after isn't looked at
    assert decide(both, sort(team="c", amount="lots")).to == ["other"]


def test_a_step_that_was_not_chosen_leaves_everything_out():
    node = choice(path({"is_not": "b"}), path({"left_out": True}, to="b"))
    assert decide(node, {}, skipped={"sort"}).to == ["b"]


def test_a_promised_result_can_be_left_out():
    assert decide(choice(path({"left_out": True})), sort()).to == ["a"]
    assert decide(choice(path({"is": "b"})), sort()).why == "No path fits: team was left out"


@pytest.mark.parametrize("rule", [{"is": "a"}, {"left_out": True}])
def test_a_failed_step_decides_nothing(rule):
    failed = {"sort": NodeOutput("sort", "", "Error: a", metadata={"error": True}, returns=("team",))}
    with pytest.raises(Undecided, match="^'sort' failed, so this choice can't be made.$"):
        decide(choice(path(rule)), failed)


def test_a_result_that_nobody_promised():
    with pytest.raises(Undecided, match="^'sort' didn't give back 'team'.$"):
        decide(choice(path({"is": "a"})), sort(returns=None, taem="a"))
    asks = choice(path({"is": "a"}), path({"left_out": True}, to="b"))
    assert decide(asks, sort(returns=None, taem="a")).to == ["b"]


def test_a_step_that_has_not_run_decides_nothing():
    with pytest.raises(Undecided, match="'sort' hasn't run"):
        decide(choice(path({"is": "a"})), {})


def test_a_rule_that_looks_at_nothing():
    with pytest.raises(Undecided, match="doesn't say what to look at"):
        decide(choice(path({"value": "billing", "is": "a"})), {})


@pytest.mark.parametrize("rules, outputs, why", [
    ([{"is": "b"}], sort(team="b"), "team was b"),
    ([{"is": "b"}, {"value": "sort.artifacts.amount", "above": 1}], sort(team="b", amount=250.0),
     "team was b and amount was 250"),
    ([{"is_not": "x"}, {"is_not": "y"}], sort(team="b"), "team was b"),
    ([{"value": "sort.text", "contains": "b"}], sort(" a\n\nb "), "the output of sort was a b"),
    ([{"value": "__initial__.text", "contains": "b"}],
     {"__initial__": NodeOutput("__initial__", "", "b")}, "the message was b"),
    ([{"is": True}], sort(team=True), "team was yes"), ([{"is": ""}], sort(team=" "), "team was empty"),
    ([{"has_items": True}], sort(team=["a", "b"]), "team had 2 items"),
    ([{"has_items": True}], sort(team=["a"]), "team had 1 item"),
    ([{"has_items": False}], sort(team=[]), "team had no items"),
])
def test_why(rules, outputs, why):
    assert decide(choice(path(*rules)), outputs).why == why


def test_a_long_value_is_cut_short():
    why = decide(choice(path({"contains": "x"})), sort(team="x" * 5000)).why
    assert why == f"team was {'x' * 79}…"


@pytest.mark.parametrize("case", WORDS, ids=lambda case: case["about"])
def test_words_for_each_line(case):
    """web/src/choice.test.ts tests the page's words with the same cases."""
    assert lines_of(WorkflowNode(id="which", **case["node"])) == case["lines"]


def test_a_name_is_used_in_place_of_rules():
    node = choice(path({"is": "b"}, name="Large"))
    assert label_of(node.paths[0]) == "Large" and decide(node, sort(team="b")).paths == ["Large"]


def test_what_it_leads_to():
    node = choice(path({"is": "b"}, to=["b", "c"]), path({"is": "c"}, to="c"), otherwise=["b", "d"])
    assert node.next_nodes() == ["b", "c", "d"]
    assert choice(path({"is": "b"}, to=[]), otherwise=[]).next_nodes() == []


GOOD = {"choose": "first", "paths": [path({"is": "b"})], "otherwise": "b"}
BAD = [
    ({**GOOD, "paths": []}, "paths", "A choice needs at least one path."),
    ({"choose": "first", "otherwise": "b"}, "paths", "A choice needs at least one path."),
    ({**GOOD, "paths": "a"}, "paths", "This can't be read."),
    ({**GOOD, "paths": [path()]}, "paths.0.when", "This path has no rule"),
    ({**GOOD, "paths": [{"when": [{"value": "a.text", "is": "b"}]}]}, "paths.0.to", "Choose where this path goes."),
    ({**GOOD, "paths": [path({"is": "b"}, to=None)]}, "paths.0.to", "Choose where this path goes."),
    ({**GOOD, "paths": [path({"is": "b"}, to=[1])]}, "paths.0.to", "names of steps"),
    ({**GOOD, "paths": [path({"is": "b"}, goes="a")]}, "paths.0.goes", "'goes' isn't a setting of a path."),
    ({**GOOD, "paths": [path({"is": "b"}, name=3)]}, "paths.0.name", "text"),
    ({"choose": "first", "paths": [path({"is": "b"})]}, "otherwise", "Choose where it goes otherwise."),
    ({**GOOD, "paths": [path({})]}, "paths.0.when.0", "This rule doesn't say what to look for."),
    ({**GOOD, "paths": [path({"is": "b", "above": 3})]}, "paths.0.when.0", "only one of"),
    ({**GOOD, "paths": [path({"iss": "b"})]}, "paths.0.when.0.iss", "'iss' isn't a rule."),
    ({**GOOD, "paths": [path({"value": None, "is": "b"})]}, "paths.0.when.0.value", "what to look at"),
    ({**GOOD, "paths": [path({"above": "3"})]}, "paths.0.when.0.above", "Write a number."),
    ({**GOOD, "paths": [path({"above": True})]}, "paths.0.when.0.above", "Write a number."),
    ({**GOOD, "paths": [path({"above": float("inf")})]}, "paths.0.when.0.above", "Write a number."),
    ({**GOOD, "paths": [path({"is": []})]}, "paths.0.when.0.is", "at least one"),
    ({**GOOD, "paths": [path({"is": [{"a": 1}]})]}, "paths.0.when.0.is", "text, a number, or yes or no"),
    ({**GOOD, "paths": [path({"contains": ""})]}, "paths.0.when.0.contains", "Write the text to find."),
    ({**GOOD, "paths": [path({"has_items": "a"})]}, "paths.0.when.0.has_items", "yes or no"),
    ({**GOOD, "paths": [path({"left_out": False})]}, "paths.0.when.0.left_out", "only be yes"),
    ({**GOOD, "choose": "some"}, "choose", "'first' or 'every'"),
    *(({**GOOD, name: value}, name, f"A choice can't have '{name}'.") for name, value in {
        "agent": "a", "handler": "a", "foreach": "a.artifacts.b", "inputs": {"message": "a.text"},
        "next": "a", "mode": "sync", "on_error": "continue", "onError": "abort"}.items()),
    ({"agent": "a", "paths": [path({"is": "b"})]}, "paths", "Only a choice has 'paths'."),
    ({"agent": "a", "otherwise": []}, "otherwise", "Only a choice has 'otherwise'."),
]


@pytest.mark.parametrize("settings, place, says", BAD, ids=lambda value: str(value)[:60])
def test_mistakes_say_where_and_what(settings, place, says):
    with pytest.raises(ValidationError) as caught:
        WorkflowNode(id="which", **settings)
    found = {".".join(map(str, each["loc"])): each["msg"] for each in caught.value.errors()}
    assert list(found) == [place]
    assert says in found[place]


def test_every_mistake_is_reported():
    with pytest.raises(ValidationError) as caught:
        WorkflowNode(id="which", choose="first", paths=[path({}), path({"is": "a"}, to=None)])
    assert len(caught.value.errors()) == 3


def test_a_step_still_needs_something_to_do():
    with pytest.raises(ValueError, match="must set 'agent' or 'handler'"):
        WorkflowNode(id="a")


def test_the_page_offers_the_same_tests():
    """web/src/choice.test.ts compares its own with this file."""
    written = json.loads((Path(__file__).parent / "data/choice_tests.json").read_text())
    assert written == {kind: list(tests) for kind, tests in SUITABLE.items()}

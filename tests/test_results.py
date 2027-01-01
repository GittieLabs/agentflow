"""What an agent or a function gives back: its kinds, its form, and checking it."""
from __future__ import annotations

import json
import math

import pytest
from pydantic import ValidationError

from agentflow import AgentConfig, ResultError
from agentflow.project.settings import value_problem
from agentflow.results import (
    INPUTS, as_text, check_values, form_of, read_answer, read_results, readable, words_for,
)


def results(**returns):
    return AgentConfig(name="plan", returns=returns).returns


PLAN = results(
    title="text",
    verdict={"kind": "choice", "choices": ["publish", "rewrite"], "about": "Is it ready?"},
    ready="yes or no", score="number",
    sections={"kind": "list", "each": {"heading": "text", "words": "number"}},
    warning={"kind": "text", "optional": True},
)
GOOD = {
    "title": "Tea", "verdict": "publish", "ready": True, "score": 3,
    "sections": [{"heading": "Leaves", "words": 120}], "warning": None,
}


def answer(**changes):
    return read_answer(PLAN, json.dumps({**GOOD, **changes}))


def refused(call, *args, **options):
    with pytest.raises(ResultError) as caught:
        call(*args, **options)
    return str(caught.value)


# ── The form, and the words ──────────────────────────────────────────────────


def test_the_form():
    form = form_of(PLAN)
    assert list(form["properties"]) == form["required"] == list(PLAN)
    assert form["type"] == "object" and form["additionalProperties"] is False
    assert form["properties"]["title"] == {"type": "string"}
    assert form["properties"]["verdict"] == {
        "type": "string", "enum": ["publish", "rewrite"], "description": "Is it ready?"}
    assert form["properties"]["ready"] == {"type": "boolean"}
    assert form["properties"]["score"] == {"type": "number"}
    assert form["properties"]["warning"] == {"type": ["string", "null"]}
    assert form["properties"]["sections"] == {"type": "array", "items": {
        "type": "object", "properties": {"heading": {"type": "string"}, "words": {"type": "number"}},
        "required": ["heading", "words"], "additionalProperties": False,
    }}


def test_the_form_of_what_can_be_left_out():
    form = form_of(results(
        pick={"kind": "choice", "choices": ["a", "b"], "optional": True, "about": "Which"},
        tags={"kind": "list", "optional": True},
    ))
    assert form["required"] == ["pick", "tags"]
    assert form["properties"] == {
        "pick": {"anyOf": [{"type": "string", "enum": ["a", "b"]}, {"type": "null"}],
                 "description": "Which"},
        "tags": {"type": ["array", "null"], "items": {"type": "string"}},
    }


def test_the_words():
    assert words_for(PLAN) == (
        "Give your final answer as one JSON object and nothing else, with these names in this order:\n"
        "- title (text)\n"
        '- verdict (exactly one of "publish", "rewrite"): Is it ready?\n'
        "- ready (true or false)\n- score (a number)\n"
        "- sections (a list, where each item is an object with heading (text), words (a number))\n"
        "- warning (text, or null if there is none)"
    )


def test_the_words_for_a_list_of_text_and_for_parts():
    described = words_for(results(
        tags={"kind": "list", "about": "Topics"},
        sections={"kind": "list", "each": {"note": {"kind": "text", "about": "Why", "optional": True}}},
    ))
    assert described.endswith(
        "- tags (a list, where each item is text): Topics\n"
        "- sections (a list, where each item is an object with note (text, or null if there is none: Why))"
    )


# ── Checking ─────────────────────────────────────────────────────────────────


def test_a_right_answer():
    assert answer() == GOOD
    assert list(read_answer(PLAN, json.dumps(dict(reversed(GOOD.items()))))) == list(PLAN)


@pytest.mark.parametrize("change, value", [
    ({"verdict": "Publish"}, "publish"), ({"verdict": " publish "}, "publish"),
    ({"ready": "yes"}, True), ({"ready": "No"}, False),
    ({"score": "3"}, 3), ({"score": 3.0}, 3), ({"score": "3.5"}, 3.5), ({"score": "-2"}, -2),
    ({"score": 10**400}, 10**400), ({"sections": []}, []), ({"title": ""}, ""),
])
def test_small_differences_are_accepted(change, value):
    [name] = change
    got = answer(**change)[name]
    assert got == value and type(got) is type(value)


@pytest.mark.parametrize("change, message", [
    ({"verdict": "maybe"}, "`verdict` was 'maybe'. It has to be publish or rewrite."),
    ({"score": "3 or 4"}, "`score` was '3 or 4'. It has to be a number."),
    ({"score": "nan"}, "`score` was 'nan'. It has to be a number."),
    ({"score": "1_000"}, "`score` was '1_000'. It has to be a number."),
    ({"score": True}, "`score` was yes. It has to be a number."),
    ({"score": math.nan}, "`score` was nan. It has to be a number."),
    ({"score": math.inf}, "`score` was inf. It has to be a number."),
    ({"ready": "maybe"}, "`ready` was 'maybe'. It has to be yes or no."),
    ({"ready": 1}, "`ready` was 1. It has to be yes or no."),
    ({"title": None}, "`title` is missing."),
    ({"title": 4}, "`title` was 4. It has to be text."),
    ({"title": ["a"]}, '`title` was ["a"]. It has to be text.'),
    ({"sections": "Leaves"}, "`sections` was 'Leaves'. It has to be a list."),
    ({"sections": ["Leaves"]}, "`sections`, item 1, was 'Leaves'. It has to have heading and words."),
    ({"sections": [{"heading": "A", "words": 1}, {"heading": "B"}]},
     "`sections`, item 2: `words` is missing."),
    ({"title": "x", "verdict": "y" * 90}, f"`verdict` was '{'y' * 60}…'. It has to be publish or rewrite."),
])
def test_other_differences_are_not(change, message):
    assert refused(answer, **change) == message


def test_every_mistake_is_named():
    assert refused(answer, title=None, score="x") == (
        "`title` is missing. `score` was 'x'. It has to be a number.")


def test_what_was_left_out():
    short = {name: value for name, value in GOOD.items() if name != "warning"}
    assert read_answer(PLAN, json.dumps(short)) == GOOD
    del short["title"]
    assert refused(read_answer, PLAN, json.dumps(short)) == "`title` is missing."


def test_choices_that_differ_only_by_capitals_match_exactly():
    pick = results(pick={"kind": "choice", "choices": ["Yes", "yes"]})
    assert read_answer(pick, '{"pick": "yes"}') == {"pick": "yes"}
    assert refused(read_answer, pick, '{"pick": "YES"}') == "`pick` was 'YES'. It has to be Yes or yes."


def test_names_that_were_not_asked_for_are_ignored():
    assert answer(extra=1) == GOOD


@pytest.mark.parametrize("around", [
    "```json\n{}\n```", "Here it is:\n{}\nI hope it helps.", 'Such as {{"title": "x"}}. My answer: {}',
    '{{"title": "First",}}\nWait, that was wrong.\n{}',
])
def test_text_around_an_answer(around):
    text = around.replace("{{", "{").replace("}}", "}").replace("{}", json.dumps(GOOD))
    assert read_answer(PLAN, text) == GOOD


@pytest.mark.parametrize("text", ["", "  ", "I can't.", "[1]", "3", json.dumps(GOOD)[:-9], '{"title": "x'])
def test_answers_without_the_form(text):
    assert refused(read_answer, PLAN, text) == (
        "The model didn't answer in the form it was asked for.")


def test_functions_are_held_to_exactly_what_they_say():
    assert check_values(PLAN, GOOD, exact=True) == GOOD
    for change, message in [
        ({"verdict": "Publish"}, "`verdict` was 'Publish'. It has to be publish or rewrite."),
        ({"score": "3"}, "`score` was '3'. It has to be a number."),
        ({"ready": "yes"}, "`ready` was 'yes'. It has to be yes or no."),
        ({"x": 1}, "`x` isn't one of its results."),
        ({"sections": [{"heading": "A", "words": 1, "y": 2}]},
         "`sections`, item 1: `y` isn't one of its parts."),
        ({"title": object()}, "It has to be text."),
    ]:
        assert message in refused(check_values, PLAN, {**GOOD, **change}, exact=True)


# ── As text ──────────────────────────────────────────────────────────────────


def test_readable():
    assert readable(PLAN, GOOD) == (
        "title: Tea\n\nverdict: publish\n\nready: yes\n\nscore: 3\n\n"
        "sections:\n- heading: Leaves, words: 120"
    )
    assert readable(results(article="text"), {"article": "# Tea\n\nHot."}) == "# Tea\n\nHot."
    two = results(article="text", tags="list")
    assert readable(two, {"article": "One.\n\nTwo.", "tags": []}) == "article:\n\nOne.\n\nTwo.\n\ntags: none"


@pytest.mark.parametrize("value, text", [
    (None, ""), (True, "yes"), (False, "no"), (3.0, "3"), (0.1, "0.1"), (7, "7"), ("a\nb", "a\nb"),
    (["a", "b"], "- a\n- b"), ([], ""), (["a\nb"], "- a\n  b"),
    ([{"heading": "A", "note": None, "ok": True}], "- heading: A, ok: yes"),
])
def test_one_value(value, text):
    assert as_text(value) == text


# ── Mistakes in the setting ──────────────────────────────────────────────────

WRITE_IT = "Write each result as its name and kind, such as title: text."
NAMES = ("Use up to 60 letters without accents, numbers, '-' and '_', starting with a letter or "
         "number.")


@pytest.mark.parametrize("returns, place, message", [
    ({"v": {"kind": "choise"}}, "v.kind", "There is no kind 'choise'. Did you mean 'choice'?"),
    ({"v": "picture"}, "v.kind",
     "There is no kind 'picture'. Use text, choice, yes or no, number or list."),
    ({"v": {"about": "x"}}, "v.kind", "It has no kind. Use text, choice, yes or no, number or list."),
    ({"v": "choice"}, "v.choices", "A choice needs at least two choices. Add them."),
    ({"v": {"kind": "choice", "choices": ["a"]}}, "v.choices",
     "A choice needs at least two choices. Add them."),
    ({"v": {"kind": "choice", "choices": ["a", "a"]}}, "v.choices", "'a' is there twice. Remove one."),
    ({"v": {"kind": "choice", "choices": ["a", " "]}}, "v.choices", "A choice is empty. Remove it."),
    ({"v": {"kind": "choice", "choices": [True, False]}}, "v.choices",
     "These choices aren't text. Put quotes around each, such as \"yes\", or use the kind 'yes or no'."),
    ({"v": {"kind": "choice", "choices": "a"}}, "v.choices", "This isn't a list. Write [one, another]."),
    ({"v": {"kind": "text", "choices": ["a", "b"]}}, "v.choices",
     "Only a choice has choices. Remove them, or change the kind."),
    ({"v": {"kind": "text", "each": "text"}}, "v.each",
     "Only a list has items. Remove this, or change the kind."),
    ({"s": {"kind": "list", "each": {"h": "list"}}}, "s.each.h.kind",
     "A list can't be inside a list. Use another kind."),
    ({"s": {"kind": "list", "each": {}}}, "s.each", "The items have no parts. Add one, or use text."),
    ({"s": {"kind": "list", "each": "number"}}, "s.each",
     "Items are text, or have named parts. Write text, or each part's name and kind."),
    ({"s": {"kind": "list", "each": {"h h": "text"}}}, "s.each.h h", f"This name can't be used. {NAMES}"),
    ({"my result": "text"}, "my result", f"This name can't be used. {NAMES}"),
    ({"é": "text"}, "é", f"This name can't be used. {NAMES}"),
    ({"a" * 61: "text"}, "a" * 61, f"This name can't be used. {NAMES}"),
    ({"results": "text"}, "results",
     "'results' is the list that a repeated step makes. Use another name."),
    ({True: "text"}, "True", "This name isn't read as text. Put quotes around it."),
    ({"v": {"kind": "text", "abuot": "x"}}, "v.abuot",
     "There is no setting 'abuot'. Did you mean 'about'?"),
    ({"v": {"kind": "text", "zzz": 1}}, "v.zzz",
     "There is no setting 'zzz'. Use kind, about, choices, each and optional."),
    ({"v": {"kind": "text", "about": 3}}, "v.about", "This isn't text. Put quotes around it."),
    ({"v": {"kind": "text", "optional": "yes"}}, "v.optional", "This isn't true or false. Use one of them."),
    (["a", "b"], "", f"This can't be read. {WRITE_IT}"),
    ({"v": None}, "v", f"This can't be read. {WRITE_IT}"),
])
def test_mistakes(returns, place, message):
    with pytest.raises(ValidationError) as caught:
        AgentConfig(name="plan", returns=returns)
    [detail] = caught.value.errors()
    assert ".".join(map(str, detail["loc"])) == f"returns.{place}".rstrip(".")
    assert " ".join(value_problem(detail)) == message


def test_all_mistakes_are_found_at_once():
    with pytest.raises(ValidationError) as caught:
        AgentConfig(name="plan", returns={"a b": "text", "c": "nothing", "ok": "text"})
    assert [detail["loc"][1] for detail in caught.value.errors()] == ["a b", "c"]


def test_settings_that_are_accepted():
    assert results(n={"kind": "choice", "choices": [1, 2]})["n"].choices == ["1", "2"]
    assert results(s={"kind": "list", "each": "text"}) == results(s="list")
    assert AgentConfig(name="plan", returns=None).returns == {}
    assert AgentConfig(name="plan").returns == {}
    again = AgentConfig(**AgentConfig(name="plan", returns=PLAN).model_dump())
    assert again.returns == PLAN


@pytest.mark.parametrize("digits", ["9" * 5000, f'"{"9" * 5000}"'])
def test_numbers_too_long_for_python(digits):
    score = results(score="number")
    assert refused(read_answer, score, f'{{"score": {digits}}}')


# ── The same kinds, for what a tool needs ────────────────────────────────────


NEEDED = {
    "city": {"kind": "text", "about": "Town"}, "days": {"kind": "number", "optional": True},
    "unit": {"kind": "choice", "choices": ["C", "F"], "optional": True}, "results": "text",
}


def test_an_input_that_can_be_left_out_isnt_needed():
    form = form_of(read_results(NEEDED, INPUTS), all_needed=False)
    assert form["required"] == ["city", "results"]
    assert form["additionalProperties"] is False
    assert form["properties"] == {
        "city": {"type": "string", "description": "Town"}, "days": {"type": "number"},
        "unit": {"type": "string", "enum": ["C", "F"]}, "results": {"type": "string"},
    }


def test_the_same_inside_a_list():
    each = {"name": "text", "note": {"kind": "text", "optional": True}}
    form = form_of(read_results({"rows": {"kind": "list", "each": each}}, INPUTS), all_needed=False)
    assert form["properties"]["rows"]["items"]["required"] == ["name"]
    assert form["properties"]["rows"]["items"]["properties"]["note"] == {"type": "string"}


def test_messages_say_inputs():
    inputs = read_results(NEEDED, INPUTS)
    with pytest.raises(ResultError, match="^`town` isn't one of its inputs.$"):
        check_values(inputs, {"city": "Oslo", "results": "x", "town": "Oslo"}, exact=True, words=INPUTS)


@pytest.mark.parametrize("value, message", [
    ("x", "This can't be read. Write each input as its name and kind, such as city: text."),
    ({"city": 3}, "This can't be read. Write each input as its name and kind, such as city: text."),
    ({"city": {"kind": "text", "too": "query"}}, "There is no setting 'too'. Did you mean 'to'?"),
])
def test_mistakes_in_inputs(value, message):
    with pytest.raises(ValidationError) as caught:
        read_results(value, INPUTS)
    assert caught.value.errors()[0]["msg"] == message


def test_where_an_input_goes_isnt_a_setting_of_results():
    with pytest.raises(ValidationError, match="There is no setting 'to'"):
        read_results({"city": {"kind": "text", "to": "query"}})
    with pytest.raises(ValidationError, match="'results' is the list that a repeated step makes"):
        read_results({"results": "text"})

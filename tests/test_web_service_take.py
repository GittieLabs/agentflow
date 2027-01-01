"""What a model reads of a service's answer."""
from __future__ import annotations

import pytest

from agentflow.tools._take import TakeError, take
from agentflow.tools.web_service import read_tool

ANSWER = {
    "current": {"temp_c": 3.0, "raining": False, "wind": None, "condition": {"text": "Snow"}},
    "data": {"results": [
        {"title": "One", "url": "https://a.example", "tags": ["x", "y"]},
        {"title": "Two", "url": None, "tags": []},
    ]},
    "names": ["Ana", "Bo"], "0": "zero", "none": [],
}


def taken(take_, answer=ANSWER):
    return take(read_tool("t", {"address": "https://x.example", "take": take_}, "Does it.").take, answer)


@pytest.mark.parametrize("where, text", [
    ("current.temp_c", "3"), ("current.condition", '{"text": "Snow"}'), ("names", "- Ana\n- Bo"),
    ("current.wind", "empty"), ("names.1", "Bo"), ("0", "zero"), ("data.results.0.title", "One"),
    ("none", "none"),
])
def test_one_place(where, text):
    assert taken(where) == text


def test_parts_with_names():
    assert taken({"temperature": "current.temp_c", "sky": "current.condition.text",
                  "rain": "current.raining", "wind": "current.wind", "who": "names", "no": "none",
                  "all": "current.condition"}) == (
        "temperature: 3\n\nsky: Snow\n\nrain: no\n\nwind: empty\n\nwho:\n- Ana\n- Bo\n\nno: none\n\n"
        'all: {"text": "Snow"}')


def test_parts_of_a_lists_items():
    assert taken({"articles": {"from": "data.results", "each": {"title": "title", "link": "url"}}}) == (
        "articles:\n- title: One, link: https://a.example\n- title: Two, link: empty")
    assert taken({"articles": {"from": "data.results", "each": {"tags": "tags"}}}) == (
        'articles:\n- tags: ["x", "y"]\n- tags: none')


def test_an_answer_that_is_a_list():
    assert taken({"who": {"from": ".", "each": {"name": "n"}}}, [{"n": "Ana"}]) == "who:\n- name: Ana"
    assert taken(".", ["a"]) == "- a"
    assert taken("0.n", [{"n": "Ana"}]) == "Ana"


@pytest.mark.parametrize("where, answer, message", [
    ("current.temp", ANSWER, "The answer has no `current.temp`."),
    ({"a": "current.temp_c.x"}, ANSWER, "The answer has no `current.temp_c.x`."),
    ("names.2", ANSWER, "The answer has no `names.2`."),
    ("names.-1", ANSWER, "The answer has no `names.-1`."),
    ({"a": {"from": "data.results", "each": {"b": "bytes"}}}, ANSWER,
     "Item 1 of `data.results` has no `bytes`."),
    ({"a": {"from": "current", "each": {"b": "c"}}}, ANSWER, "`current` isn't a list."),
    ({"a": "b", "c": "d"}, {}, "The answer has no `b`. The answer has no `d`."),
])
def test_what_isnt_there(where, answer, message):
    with pytest.raises(TakeError) as caught:
        taken(where, answer)
    assert str(caught.value) == message

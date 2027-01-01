"""A web service tool's file: what its settings mean, and every mistake in them."""
from __future__ import annotations

import copy

import pytest
from pydantic import ValidationError

from agentflow.project.settings import value_problem
from agentflow.tools.web_service import key_problems, read_tool

FORECAST = {
    "name": "get_forecast", "label": "Weather forecast", "method": "GET",
    "address": "https://api.weather.example/v1/{city}/forecast",
    "inputs": {
        "city": {"kind": "text", "about": "The town, in English"},
        "days": {"kind": "number", "optional": True},
    },
    "always": {"query": {"units": "metric"}},
    "keys": [{"variable": "WEATHER_API_KEY", "header": "X-Api-Key"}],
    "take": {"temperature": "current.temp_c", "summary": "current.condition.text"},
    "approval": True,
}
ABOUT = "The forecast for a city, up to 7 days ahead."
KEY = "sk-1234567890abcdef"


def read(about=ABOUT, **changes):
    settings = {**copy.deepcopy(FORECAST), **changes}
    settings = {name: value for name, value in settings.items() if value is not ...}
    return read_tool("get_forecast", settings, about)


def mistakes(about=ABOUT, **changes):
    with pytest.raises(ValidationError) as caught:
        read(about, **changes)
    return [
        (".".join(map(str, error["loc"])), *value_problem(error)) for error in caught.value.errors()
    ]


# ── What it means ────────────────────────────────────────────────────────────


def test_the_example():
    tool = read()
    assert (tool.name, tool.label, tool.about) == ("get_forecast", "Weather forecast", ABOUT)
    assert {name: (each.to, each.sent_as) for name, each in tool.inputs.items()} == {
        "city": ("address", "city"), "days": ("query", "days")}
    assert tool.inputs["days"].optional
    assert tool.always.query == {"units": "metric"}
    assert (tool.keys[0].variable, tool.keys[0].header, tool.keys[0].query) == (
        "WEATHER_API_KEY", "X-Api-Key", None)
    assert {name: each.source for name, each in tool.take.items()} == {
        "temperature": "current.temp_c", "summary": "current.condition.text"}
    assert tool.service == "api.weather.example"
    assert tool.calls == "GET https://api.weather.example/v1/{city}/forecast"


def test_what_is_used_when_nothing_is_said():
    tool = read_tool("find-it_now", {"address": "http://localhost:8080"}, " Finds it. \n")
    assert (tool.label, tool.method, tool.about) == ("Find it now", "GET", "Finds it.")
    assert (tool.inputs, tool.keys, tool.take) == ({}, (), None)
    assert (tool.send, tool.seconds) == ("json", 30)
    assert tool.approval is True, "It asks, unless the file says otherwise"
    assert tool.service == "localhost:8080"


@pytest.mark.parametrize("method, place", [
    ("GET", "query"), ("DELETE", "query"), ("POST", "body"), ("PUT", "body"), ("PATCH", "body")])
def test_where_inputs_go(method, place):
    assert read(method=method).inputs["days"].to == place


def test_an_input_says_where_it_goes():
    tool = read(method="post", inputs={
        "city": "text", "days": {"kind": "number", "to": "query", "as": "n"},
        "near": {"kind": "text", "as": "filter.city"}})
    assert tool.method == "POST"
    assert (tool.inputs["days"].to, tool.inputs["days"].sent_as) == ("query", "n")
    assert (tool.inputs["near"].to, tool.inputs["near"].sent_as) == ("body", "filter.city")


def test_each_way_to_take():
    assert read(take="current").take == "current"
    taken = read(take={"articles": {"from": "data.results", "each": {"title": "t", "link": "url"}},
                       "all": {"from": "."}}).take
    assert taken["articles"].source == "data.results"
    assert taken["articles"].each == {"title": "t", "link": "url"}
    assert (taken["all"].source, taken["all"].each) == (".", None)


def test_a_name_that_looks_like_another_is_shown_as_it_is():
    assert read(address="https://аpple.example/{city}").service.startswith("xn--")


# ── Mistakes ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("changes, place, message, fix", [
    ({"address": ...}, "address", "This setting is required.", "Add it."),
    ({"address": "api.weather.example/{city}"}, "address", "This isn't a web address.",
     "Start it with https:// or http://."),
    ({"address": "ftp://x.example/{city}"}, "address", "This isn't a web address.",
     "Start it with https:// or http://."),
    ({"address": "https:///{city}"}, "address", "This isn't a web address.",
     "Start it with https:// or http://."),
    ({"address": "https://me:pw@x.example/{city}"}, "address",
     "The address has a user name or password in it.",
     "Name the key under keys, and put it in .env."),
    ({"address": "https://{city}.example/x"}, "address",
     "`{city}` is in the service's part of the address.",
     "Write the service's name. Inputs can only come after it."),
    ({"address": "https://x.example/{city}?a=b"}, "address", "The address has a ? in it.",
     "Put what comes after it in always.query, or make it an input."),
    ({"address": "https://x.example/{city}#top"}, "address", "The address has a # in it.",
     "Remove it, and what comes after it."),
    ({"address": "https://x.example/{city}/{town}"}, "address", "`{town}` isn't one of its inputs.",
     "Add it to inputs, or correct the name."),
    ({"address": "https://x.example/{city}/{"}, "address", "The address has a { or } on its own.",
     "Write an input as {name}."),
    ({"inputs": {"city": {"kind": "text", "optional": True}}}, "inputs.city",
     "Something in the address can't be left out.", "Remove optional, or put it after the ?."),
    ({"inputs": {"city": {"kind": "list"}}}, "inputs.city", "A list can't go in the address.",
     "Put it after the ?."),
    ({"inputs": {"city": {"kind": "text", "to": "query"}}}, "inputs.city.to",
     "`{city}` is in the address, so it goes there.", "Remove this, or take it out of the address."),
    ({"inputs": {"city": {"kind": "text", "as": "town"}}}, "inputs.city.as",
     "The address says where this goes.", "Remove this."),
    ({"inputs": {"city": "text", "days": {"kind": "number", "to": "address"}}}, "inputs.days.to",
     "`{days}` isn't in the address.", "Add it there, or use query."),
    ({"inputs": {"city": "text", "days": {"kind": "number", "to": "body"}}}, "inputs.days.to",
     "A GET request has no message to put this in.", "Use query."),
    ({"inputs": {"city": "text", "days": {"kind": "number", "to": "header"}}}, "inputs.days.to",
     "An input can't go there.", "Use address, query or body."),
    ({"inputs": {"city": "text", "tags": {"kind": "list", "each": {"a": "text"}}}}, "inputs.tags",
     "Each item has several parts, which only fit in a message sent as JSON.",
     "Send it in the body, or make each item text."),
    ({"inputs": {"city": "text", "days": {"kind": "number", "as": "n"},
                 "limit": {"kind": "number", "as": "n"}}}, "inputs.limit",
     "`days` and `limit` are both sent as `n`.", "Rename one with as."),
    ({"inputs": {"city": "text", "units": "text"}}, "inputs.units",
     "`always.query` and `units` are both sent as `units`.", "Rename one with as."),
    ({"inputs": {"city": "text", "day!": "text"}}, "inputs.day!", "This name can't be used.",
     "Use up to 60 letters without accents, numbers, '-' and '_', starting with a letter or "
     "number."),
    ({"always": {"headers": {"Authorization": "x"}}}, "always.headers.Authorization",
     "This looks like a key.", "Put it in .env, and its variable's name under keys."),
    ({"always": {"query": {"API_KEY": "x"}}}, "always.query.API_KEY",
     "This looks like a key.", "Put it in .env, and its variable's name under keys."),
    ({"always": {"query": {"appid": "0123456789abcdef"}}}, "always.query.appid",
     "This looks like a key.", "Put it in .env, and its variable's name under keys."),
    ({"always": {"query": {"q": KEY}}}, "always.query.q",
     "This looks like a key.", "Put it in .env, and its variable's name under keys."),
    ({"always": {"headers": {"Host": "x"}}}, "always.headers.Host",
     "This header is set by AgentFlow.", "Remove it."),
    ({"always": {"headers": {"X-A": "a\nb"}}}, "always.headers.X-A", "This has a line break in it.",
     "Remove it."),
    ({"always": {"headers": {"X A": "b"}}}, "always.headers.X A", "This can't be a header's name.",
     "Use letters, numbers and '-'."),
    ({"always": {"headers": {"X-A": "é"}}}, "always.headers.X-A",
     "A header can't have accents or symbols.", "Use plain letters."),
    ({"always": {"body": {"a": 1}}}, "always.body", "A GET request has no message to put this in.",
     "Use query."),
    ({"always": {"query": {"a": {"b": 1}}}}, "always.query.a",
     "Settings inside settings only fit in a message sent as JSON.", "Put it in always.body."),
    ({"always": {"path": {}}}, "always.path", "There is no setting 'path'.",
     "Use query, headers and body."),
    ({"always": {"query": {True: "x"}}}, "always.query.True", "This name isn't read as text.",
     "Put quotes around it."),
    ({"keys": [{"variable": KEY, "header": "X"}]}, "keys.0.variable",
     "It must be a variable's name, such as WEATHER_API_KEY, not the key itself.", "Change it."),
    ({"keys": [{"variable": "abcdef0123456789abcd", "header": "X"}]}, "keys.0.variable",
     "It must be a variable's name, such as WEATHER_API_KEY, not the key itself.", "Change it."),
    ({"keys": [{"variable": "A_KEY"}]}, "keys.0", "Say where the key goes.",
     "Add header or query, and not both."),
    ({"keys": [{"variable": "A_KEY", "header": "X", "query": "y"}]}, "keys.0",
     "Say where the key goes.", "Add header or query, and not both."),
    ({"keys": [{"variable": "A_KEY", "query": "y", "before": "Bearer "}]}, "keys.0.before",
     "Only a header can have text before the key.", "Remove it."),
    ({"keys": [{"variable": "A_KEY", "header": "X", "before": f"Bearer {KEY}"}]}, "keys.0.before",
     "This looks like a key.", "Put it in .env, and its variable's name under keys."),
    ({"keys": [{"variable": "A_KEY", "header": "X"}, {"variable": "B_KEY", "header": "x"}]},
     "keys.1", "`x` is sent twice.", "Remove one."),
    ({"keys": {"variable": "A_KEY", "header": "X"}}, "keys", "This isn't a list.",
     "Start each key with '- '."),
    ({"take": {"a": {"each": {"b": "c"}}}}, "take.a.from", "This setting is required.", "Add it."),
    ({"take": {"a": "b..c"}}, "take.a", "This isn't a place in an answer.",
     "Write it like current.temp_c, or . for the whole answer."),
    ({"take": {"a b": "c"}}, "take.a b", "This name can't be used.",
     "Use up to 60 letters without accents, numbers, '-' and '_', starting with a letter or "
     "number."),
    ({"send": "xml"}, "send", "A message can't be sent this way.", "Use json or form."),
    ({"method": "FETCH"}, "method", "There is no method 'FETCH'.",
     "Use GET, POST, PUT, PATCH or DELETE."),
    ({"approval": "no"}, "approval", "This has to be true or false.",
     "Without it, the tool asks before each use."),
    ({"approval": None}, "approval", "This has to be true or false.",
     "Without it, the tool asks before each use."),
    ({"seconds": 301}, "seconds", "This has to be a number from 1 to 300.", "Change it."),
    ({"seconds": True}, "seconds", "This has to be a number from 1 to 300.", "Change it."),
    ({"aproval": False}, "aproval", "There is no setting 'aproval'.", "Did you mean 'approval'?"),
    ({"name": "get forecast"}, "name", "This name can't be used.",
     "Use up to 60 letters without accents, numbers, '-' and '_', starting with a letter or "
     "number."),
])
def test_each_mistake(changes, place, message, fix):
    found = mistakes(**changes)
    assert (place, message, fix) in found
    assert len(found) == 1, found
    assert KEY not in str(found)


def test_it_has_to_say_what_it_does():
    assert mistakes(about=" \n") == [
        ("", "Nothing says what this tool does.", "Write it below the settings. The model reads it.")]


def test_a_form_has_nothing_inside_anything():
    assert mistakes(method="POST", send="form", always={"body": {"a": {"b": 1}}}) == [
        ("always.body.a", "Settings inside settings only fit in a message sent as JSON.",
         "Remove send: form, or write it without them.")]


def test_an_input_beside_what_is_always_inside_the_same():
    always = {"body": {"filter": {"country": "NO"}}}
    inputs = {"city": "text", "near": {"kind": "text", "as": "filter.city"}}
    assert read(method="POST", inputs=inputs, always=always).always.body == always["body"]
    inputs["near"]["as"] = "filter"
    assert [found[0] for found in mistakes(method="POST", inputs=inputs, always=always)] == [
        "inputs.near"]


def test_all_mistakes_are_found_at_once():
    assert {found[0] for found in mistakes(method="X", approval="no", take=3)} == {
        "method", "approval", "take"}


# ── Keys ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("value, message", [
    (None, "WEATHER_API_KEY isn't set."), ("", "WEATHER_API_KEY isn't set."),
    ("abc1234", "WEATHER_API_KEY is too short to hide safely."),
    ("abcd12345\n", "WEATHER_API_KEY has a space or line break at its start or end."),
    (" abcd12345", "WEATHER_API_KEY has a space or line break at its start or end."),
    ("abcd\n12345", "WEATHER_API_KEY has a line break in it."),
    ("abcdé12345", "WEATHER_API_KEY has accents or symbols that can't be sent in a header."),
])
def test_keys_that_cant_be_used(value, message):
    (setting, found, fix), = key_problems(read(), {} if value is None else {"WEATHER_API_KEY": value})
    assert (setting, found) == ("keys.0.variable", message)
    assert fix
    assert not value or value.strip() not in found + fix


def test_a_key_that_can_be_used():
    assert key_problems(read(), {"WEATHER_API_KEY": "abcd1234"}) == []


RANDOM = "9f8e7d6c5b4a39281706f5e4d3c2b1a0"


def keys_found(settings, about="Looks it up."):
    """Where something looks like a key."""
    try:
        read_tool("x", {"address": "https://x.example/a", **settings}, about)
    except ValidationError as exc:
        return [".".join(map(str, e["loc"])) for e in exc.errors() if "looks like a key" in e["msg"]]
    return []


@pytest.mark.parametrize("name", [
    "api_token", "subscription-key", "access_key", "client_secret", "auth", "sig", "apiKey", "accessToken", "X-RapidAPI-Key",
    "Ocp-Apim-Subscription-Key", "X-Auth-Token", "PRIVATE-TOKEN", "Cookie", "X-Subscription-Token", "Proxy-Authorization", "pwd", "x-goog-signature",
])
@pytest.mark.parametrize("where", ["query", "headers"])
def test_keys_under_other_names(name, where):
    assert keys_found({"always": {where: {name: "abc"}}}) == [f"always.{where}.{name}"]


@pytest.mark.parametrize("settings, place", [
    ({"always": {"headers": {"X-Custom": RANDOM}}}, "always.headers.X-Custom"),
    ({"always": {"query": {"project_key": RANDOM}}}, "always.query.project_key"),
    ({"always": {"query": {"q": "hf_abcdefghijklmnop"}}}, "always.query.q"),
    ({"keys": [{"variable": "A_KEY", "header": "X", "before": f"Bearer {RANDOM}"}]}, "keys.0.before"),
    ({"label": f"Mine {'sk-' + RANDOM}"}, "label"),
    ({"inputs": {"a": {"kind": "text", "about": f"Use (sk-{RANDOM})"}}}, "inputs.a.about"),
    ({"inputs": {"a": {"kind": "choice", "choices": [f"sk-{RANDOM}", "b"]}}}, "inputs.a.choices"),
    ({"address": "https://x.example/bot123456789:AAE-abcdefghijklmnopqrstuvwxyz01234/send"}, "address"),
])
def test_keys_in_other_settings(settings, place):
    assert keys_found(settings) == [place]


def test_a_key_in_what_a_tool_does():
    assert keys_found({}, f"Use sk-{RANDOM} for this.") == [""]


@pytest.mark.parametrize("always", [
    {"query": {"sort_key": "created_at", "max_tokens": 200, "author": "a", "keyword": "tea", "monkey": "b", "session": 5,
               "playlist": "PL0123456789abcdefghij0123456789ab", "token_type": "bearer"}},
    {"headers": {"Accept": "application/vnd.github.v3+json", "X-GitHub-Api-Version": "2022-11-28", "Notion-Version": "2022-06-28",
                 "User-Agent": "Mozilla/5.0 (Macintosh) AppleWebKit/537.36"}},
])
def test_what_is_not_a_key(always):
    assert keys_found({"always": always}) == []


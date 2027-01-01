"""Changing one setting in a file must leave everything else exactly as it was."""
import pytest

from agentflow.config.parser import parse_prompt_string
from agentflow.project.settings_text import REMOVE, CantEdit, change, new_file, read_settings

SOURCE = """---
# Who it is
name: writer   # shown in the list
description: "Writes: things"
notes: |
  Two lines
  of notes

# What it may use
tools:
  # The main one
  - search  # slow
  - read
context_files: [a.context.md,  b.context.md]
empty:
steps:
- id: one
  agent: writer  # the same one
house_rule: kept
---


You write.
---
Carefully.
"""


@pytest.fixture(params=["\n", "\r\n"], ids=["lf", "crlf"])
def newline(request):
    return request.param


@pytest.mark.parametrize("path, value, before, after", [
    (("name",), "author", "name: writer   #", "name: author   #"),
    (("description",), "New", '"Writes: things"', "New"),
    (("notes",), "One\nTwo", "|\n  Two lines\n  of notes\n\n#", '"One\\nTwo"\n\n#'),
    (("context_files",), ["c"], "[a.context.md,  b.context.md]", "[c]"),
    (("context_files", 1), "c", "  b.context.md]", "  c]"),
    (("tools", 1), "write", "  - read\n", "  - write\n"),
    (("steps", 0, "agent"), "author", "agent: writer  #", "agent: author  #"),
    (("empty",), ["search"], "empty:\n", "empty: [search]\n"),
    # Items that stay keep their comments, and so do those that move
    (("tools",), ["read", "search"], "  # The main one\n  - search  # slow\n  - read\n",
     "  - read\n  # The main one\n  - search  # slow\n"),
    (("tools",), ["search", "new"], "  - read\n", "  - new\n"),
    (("tools",), ["read"], "  - search  # slow\n", ""),
    (("steps",), "none", "steps:\n- id: one\n  agent: writer  # the same one\n", "steps: none  # the same one\n"),
    (("tools",), [], "tools:\n  # The main one\n  - search  # slow\n  - read\n",
     "tools: []\n  # The main one\n"),
])
def test_replacing_a_value_keeps_everything_else(path, value, before, after, newline):
    source = SOURCE.replace("\n", newline)
    before, after = before.replace("\n", newline), after.replace("\n", newline)
    assert source.count(before) == 1
    assert change(source, {path: value}) == source.replace(before, after)


def test_setting_the_value_it_already_has_changes_nothing():
    assert change(SOURCE, {("description",): "Writes: things", ("tools",): ["search", "read"]},
                  "You write.\n---\nCarefully.") == SOURCE


def test_adding_goes_at_the_end_of_the_settings(newline):
    source = SOURCE.replace("\n", newline)
    last = f"house_rule: kept{newline}"
    assert change(source, {("model",): "m", ("max_tokens",): 5}) == source.replace(
        last, f"{last}model: m{newline}max_tokens: 5{newline}"
    )


@pytest.mark.parametrize("name, lines", [
    ("notes", "notes: |\n  Two lines\n  of notes\n"),
    ("tools", "tools:\n  # The main one\n  - search  # slow\n  - read\n"),
    ("empty", "empty:\n"),
    ("name", "name: writer   # shown in the list\n"),
])
def test_removing_takes_its_lines_and_no_others(name, lines):
    assert change(SOURCE, {(name,): REMOVE}) == SOURCE.replace(lines, "")


def test_removing_what_is_not_there_changes_nothing():
    assert change(SOURCE, {("model",): REMOVE}) == SOURCE


def test_replacing_the_text_below(newline):
    source = SOURCE.replace("\n", newline)
    old = "You write.\n---\nCarefully.".replace("\n", newline)
    assert change(source, {}, "New\ntext") == source.replace(old, f"New{newline}text")
    assert change("---\nname: a\n---", {}, "New") == "---\nname: a\n---\n\nNew\n"
    assert change("---\nname: a\n---\nOld", {}, "New") == "---\nname: a\n---\nNew"
    assert change("---\nname: a\n---\n\nOld\n", {}, "") == "---\nname: a\n---\n\n\n"


def test_text_without_settings_can_be_replaced():
    assert change("Be kind.\n", {}, "Be brief.") == "Be brief.\n"
    assert read_settings("Be kind.\n") == ({}, "Be kind.")
    with pytest.raises(CantEdit):
        change("Be kind.\n", {("name",): "a"})
    with pytest.raises(CantEdit):  # It would be read as settings
        change("Be kind.\n", {}, "---\nname: a\n---\nx")


@pytest.mark.parametrize("value", [
    "yes", "1.0", "# no", "a: b", "", "é\n---\nx", "  spaces  ", "{{topic}}", "- x", "'", "🙂", "a\tb",
    "null", "2026-12-31", "\u2028x\x85",
])
def test_values_that_look_like_something_else(value):
    for source in (SOURCE, new_file({"name": "x"}, "Text")):
        changed = change(source, {("name",): value, ("added",): [value]})
        settings, body = parse_prompt_string(changed)
        assert (settings["name"], settings["added"]) == (value, [value])
        assert body == read_settings(source)[1]


def test_several_changes_at_once():
    changes = {("name",): "a", ("tools",): ["read"], ("model",): "m", ("empty",): REMOVE}
    one_by_one = SOURCE
    for path, value in changes.items():
        one_by_one = change(one_by_one, {path: value})
    assert change(SOURCE, changes, "New") == change(one_by_one, {}, "New")


@pytest.mark.parametrize("source", [
    "---\nname: &a x\n---\n", "---\nname: &a x\nother: *a\n---\n",
    "---\nbase: {a: 1}\n<<: {b: 2}\n---\n", "---\nname: a\nname: b\n---\n",
    "\ufeff---\nname: a\n---\n", "---\nname: [a\n---\n", "---\njust text\n---\n",
    "---\nname: a\n",
])
def test_what_cannot_be_edited(source):
    with pytest.raises(CantEdit, match=r"Edit this file by hand\.$"):
        change(source, {("model",): "m"})


def test_a_new_file():
    text = new_file({"name": "News writer", "tools": ["search"]}, "Write.\n")
    assert text == "---\nname: News writer\ntools: [search]\n---\n\nWrite.\n"

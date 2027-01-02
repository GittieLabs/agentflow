"""Changing one setting in a file must leave everything else exactly as it was."""
import copy

import pytest

from agentflow.config.parser import parse_prompt_string
from agentflow.project.settings_text import (
    REMOVE,
    CantEdit,
    change,
    change_blocks,
    change_named,
    change_steps,
    new_file,
    read_settings,
)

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


# ── The steps of a workflow ──────────────────────────────────────────────────

ON_ONE_LINE = """---
name: report
nodes:
  - {id: draft, agent: writer, next: check}  # first
  # About the check
  - {id: check, agent: checker, inputs: {message: draft.text, extra: "a, b"}}
  - {id: last, handler: tidy}
# The end
trigger: api
---
Notes
"""
ON_MANY_LINES = """---
# Top
nodes:
- id: draft   # the first
  agent: writer
  # Why it goes on
  next:
    - check
    # And
    - other

# About the check
- agent: checker
  id: check
  inputs:
    # A note
    message: draft.text  # from the draft
    other: |
      two
      lines

- id: other
  handler: tidy
  house_rule: kept
name: report
---
Notes
"""
OVER_TWO_LINES = """---
nodes:
  - {id: draft, agent: writer,
     next: [check]}
  - id: check
    agent: checker
    inputs: {}
    next:
name: report
---
"""
WORKFLOWS = [
    ON_ONE_LINE, ON_MANY_LINES, ON_MANY_LINES.replace("\n", "\r\n"), OVER_TWO_LINES,
]
NEW_STEP = {"id": "new", "agent": "News: writer", "inputs": {"message": "Be brief, please"}, "next": ["a"]}


@pytest.fixture(params=WORKFLOWS, ids=["one line", "many lines", "crlf", "two lines"])
def workflow(request):
    return request.param


def steps_in(text):
    return list(enumerate(copy.deepcopy(read_settings(text)[0]["nodes"])))


def edits():
    """Return ways to change one step."""
    def setting(**values):
        return lambda step: step.update(values)

    def dropping(name):
        return lambda step: step.pop(name, None)

    def swap(step):
        step["handler" if step.pop("agent", None) or not step.pop("handler", None) else "agent"] = "x y"

    def inputs(change):
        def edit(step):
            step["inputs"] = change(dict(step.get("inputs") or {}))
        return edit

    def everything(step):
        step.pop("next", None)
        swap(step)
        step.update(id="renamed", mode="async", inputs={"b": "c.text", "message": "d"})

    return {
        "name": setting(id="re-named"), "next": setting(next=["a", "b"]), "no next": dropping("next"),
        "parallel": setting(mode="parallel"), "stops": setting(on_error="abort"),
        "repeats": setting(foreach="a.artifacts.items"), "swap": swap, "everything": everything,
        "text with a comma": setting(inputs={"message": "Short, and: \"clear\" # really"}),
        "no inputs": dropping("inputs"),
        "one input more": inputs(lambda now: {**now, "more": "One, two."}),
        "one input fewer": inputs(lambda now: dict(list(now.items())[1:])),
        "inputs the other way round": inputs(lambda now: dict(reversed(now.items()))),
        "input renamed": inputs(lambda now: {f"{name}2": value for name, value in now.items()}),
    }


def comments_on_their_own(text):
    return [line.strip() for line in text.splitlines() if line.strip().startswith("#")]


def check_steps(before, steps):
    """Change the steps, and check that they and everything else are as they should be."""
    after = change_steps(before, steps)
    old, new = read_settings(before), read_settings(after)
    assert new[0].pop("nodes") == [step for _, step in steps]
    for (_, wanted), got in zip(steps, read_settings(after)[0]["nodes"]):
        assert list((got.get("inputs") or {}).items()) == list((wanted.get("inputs") or {}).items())
    del old[0]["nodes"]
    assert new == old
    assert ("\r\n" in after) == ("\r\n" in before)
    assert after.count("\r\n") in (0, after.count("\n"))
    return after


@pytest.mark.parametrize("name", edits())
def test_changing_one_step_leaves_the_others(workflow, name):
    for number, was in steps_in(workflow):
        steps = steps_in(workflow)
        edits()[name](steps[number][1])
        after = check_steps(workflow, steps)
        # Every line of the other steps is still there, in the same order
        others = [line for line in workflow.splitlines() if line in after.splitlines()]
        untouched = [step for place, step in steps_in(workflow) if place != number]
        for step in untouched:
            assert any(f"id: {step['id']}" in line for line in others)
        if name not in ("no next", "next", "everything", "no inputs", "inputs the other way round",
                        "one input fewer", "input renamed", "text with a comma"):
            assert comments_on_their_own(after) == comments_on_their_own(workflow)


def test_a_change_to_a_step_touches_only_its_lines():
    steps = steps_in(ON_MANY_LINES)
    steps[1][1]["inputs"]["message"] = "other.text"
    after = change_steps(ON_MANY_LINES, steps)
    assert after == ON_MANY_LINES.replace("message: draft.text ", "message: other.text ")
    steps = steps_in(ON_ONE_LINE)
    steps[1][1]["inputs"]["extra"] = "c, d"
    steps[0][1]["mode"] = "parallel"
    assert change_steps(ON_ONE_LINE, steps) == ON_ONE_LINE.replace(
        '"a, b"', "'c, d'").replace("next: check}", "next: check, mode: parallel}")


def test_unchanged_steps_give_the_same_file(workflow):
    assert change_steps(workflow, steps_in(workflow)) == workflow


def test_adding_a_step_anywhere(workflow):
    for place in range(len(steps_in(workflow)) + 1):
        steps = steps_in(workflow)
        steps.insert(place, (None, NEW_STEP))
        after = check_steps(workflow, steps)
        assert comments_on_their_own(after) == comments_on_their_own(workflow)
        lines = after.splitlines()
        for line in workflow.splitlines():
            lines.remove(line)  # Nothing that was there has changed


def test_a_new_step_is_written_like_the_others():
    add = [(None, {"id": "new", "agent": "writer"})]
    assert "\n  - {id: new, agent: writer}\n  # About the check\n" in change_steps(
        ON_ONE_LINE, steps_in(ON_ONE_LINE)[:1] + add + steps_in(ON_ONE_LINE)[1:])
    assert "    - other\n- id: new\n  agent: writer\n\n# About" in change_steps(
        ON_MANY_LINES, steps_in(ON_MANY_LINES)[:1] + add + steps_in(ON_MANY_LINES)[1:])


def test_removing_steps(workflow):
    count = len(steps_in(workflow))
    for place in range(count):
        steps = steps_in(workflow)
        del steps[place]
        assert "# About the check" in check_steps(workflow, steps) or "# About" not in workflow
        check_steps(workflow, [steps_in(workflow)[place]])  # Every other one
        check_steps(workflow, [*steps_in(workflow)[:place], (None, NEW_STEP)])
    check_steps(workflow, [])
    check_steps(workflow, [(None, NEW_STEP)])


@pytest.mark.parametrize("nodes", ["", "nodes:\n", "nodes: []  # none yet\n", "nodes: null\n"])
def test_the_first_steps(nodes):
    source = f"---\nname: report\n{nodes}trigger: api\n---\nNotes\n"
    after = change_steps(source, [(None, NEW_STEP), (None, {"id": "b", "handler": "c"})])
    settings, body = read_settings(after)
    assert settings == {
        "name": "report", "nodes": [NEW_STEP, {"id": "b", "handler": "c"}], "trigger": "api"}
    assert body == "Notes" and ("# none yet" in after) == ("# none yet" in source)
    assert "\n  - id: b\n    handler: c\n" in after


def test_steps_all_on_one_line():
    source = "---\nnodes: [{id: a, agent: b}, {id: c, agent: d}]  # all\nname: x\n---\n"
    steps = [(0, {"id": "a", "agent": "new"}), (None, NEW_STEP), (1, {"id": "c", "agent": "d"})]
    assert "# all" in check_steps(source, steps)


def test_removing_the_first_setting_of_a_step():
    source = "---\nnodes:\n  - next: b  # on\n    # Who\n    id: a\n    agent: c\n---\n"
    after = check_steps(source, [(0, {"id": "a", "agent": "c"})])
    assert "# Who" in after


def test_steps_that_cannot_be_changed():
    with pytest.raises(CantEdit):
        change_steps(ON_ONE_LINE, steps_in(ON_ONE_LINE)[::-1])
    for source in (
        "---\nnodes:\n  - &a {id: a, agent: b}\n  - *a\n---\n",
        "---\nnodes: many\n---\n", "---\nnodes:\n  - 5\n---\n",
    ):
        with pytest.raises(CantEdit):
            change_steps(source, [(None, NEW_STEP)])


# ── What an agent gives back ─────────────────────────────────────────────────

VERDICT = {"kind": "choice", "choices": ["yes", "no"], "about": "Is it ready: yes or no?"}
SECTIONS = {"kind": "list", "each": {"heading": "text", "words": {"kind": "number", "about": "# of"}}}
NAMED = """---
name: plan
returns:  # For the writer
  # The name of it
  title: text  # short

  verdict: {kind: text, about: Why}
  'yes':
    kind: list
    # Each one
    each: text
# Costs
max_tokens: 9
---
Plan.
"""


def check_results(source, results, expected):
    """Change the results, and check that nothing else changed."""
    after = change_named(source, "returns", results)
    (settings, body), (was, old_body) = read_settings(after), read_settings(source)
    got, _ = settings.pop("returns", None), was.pop("returns", None)
    assert got == expected and list(got or ()) == list(expected or ())
    assert (settings, body) == (was, old_body) and list(settings) == list(was)
    return after


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_adding_results(newline):
    source = "---\nname: plan  # It\n---\nPlan.\n".replace("\n", newline)
    after = check_results(
        source, [(None, "title", "text"), (None, "verdict", VERDICT), (None, "sections", SECTIONS)],
        {"title": "text", "verdict": VERDICT, "sections": SECTIONS})
    lines = after.split(newline)
    assert lines[:2] == ["---", "name: plan  # It"] and lines[-3:] == ["---", "Plan.", ""]
    assert lines[2:-3] == [
        "returns:", "  title: text", "  verdict:", "    kind: choice", "    choices: ['yes', 'no']",
        "    about: 'Is it ready: yes or no?'", "  sections:", "    kind: list", "    each:",
        "      heading: text", "      words:", "        kind: number", "        about: '# of'",
    ]
    assert after.replace(newline, "").count("\n") == 0


def test_results_that_stay_keep_their_lines():
    was = read_settings(NAMED)[0]["returns"]
    same = [(name, name, None) for name in was]
    assert check_results(NAMED, same, was) == NAMED

    after = check_results(NAMED, [*same, (None, "new", "number")], {**was, "new": "number"})
    assert after == NAMED.replace("# Costs", "  new: number\n# Costs")

    after = check_results(NAMED, same[1:], {name: was[name] for name in ("verdict", "yes")})
    assert after == NAMED.replace("  # The name of it\n  title: text  # short\n", "")

    after = check_results(NAMED, [same[2], same[0]], {"yes": was["yes"], "title": "text"})
    assert "    # Each one\n    each: text\n  # The name of it\n  title: text  # short\n# Costs" in after

    renamed = [("title", "heading", None), ("verdict", "title", None), ("yes", "no", None)]
    after = check_results(
        NAMED, renamed, {"heading": "text", "title": was["verdict"], "no": was["yes"]})
    assert after == NAMED.replace("title: text", "heading: text").replace(
        "verdict:", "title:").replace("'yes':", "'no':")

    after = check_results(NAMED, [("title", "title", "number"), *same[1:]], {**was, "title": "number"})
    assert after == NAMED.replace("title: text  # short", "title: number")


@pytest.mark.parametrize("line", [
    "returns: {title: text}  # Here", "returns: {\n  title: text\n  }  # Here", "returns:  # Here",
    "returns: null  # Here",
])
def test_results_that_were_on_one_line(line):
    source = f"---\nname: plan\n{line}\nmax_tokens: 9\n---\nPlan.\n"
    has = "title" in line
    results = [("title", "title", None)] if has else [(None, "title", "text")]
    after = check_results(source, [*results, (None, "score", "number")],
                          {"title": "text", "score": "number"})
    assert after == source.replace(line, "returns:  # Here\n  title: text\n  score: number")


def test_taking_results_away():
    after = check_results(NAMED, [], None)
    assert after == "---\nname: plan\n# Costs\nmax_tokens: 9\n---\nPlan.\n"
    assert change_named("---\nname: a\n---\n", "returns", []) == "---\nname: a\n---\n"


def test_results_at_the_end_of_settings_all_on_one_line():
    source = "---\n{name: plan, returns: {title: text}}\n---\nPlan.\n"
    check_results(source, [("title", "title", None), (None, "x", VERDICT)],
                  {"title": "text", "x": VERDICT})
    check_results("---\nreturns:\n    title: text\n---\n", [("title", "a", None), (None, "b", "text")],
                  {"a": "text", "b": "text"})


def test_results_that_cannot_be_changed():
    for source in ("---\nreturns: &a {t: text}\nother: *a\n---\n", "---\nname: [\n---\n"):
        with pytest.raises(CantEdit):
            change_named(source, "returns", [(None, "x", "text")])
    with pytest.raises(CantEdit):
        change_named("No settings.", "returns", [(None, "x", "text")])


# ── Settings with others inside them ─────────────────────────────────────────

KEYS = [{"variable": "A_KEY", "header": "X-Key"}]
BLOCKS = """---
name: look_up  # It
always:
  # Metric, please
  query:
    units: metric  # not miles
    lang: en
  headers: {X-A: b}
# Keys
keys:
  - variable: A_KEY  # from them
    header: X-Key
take: a.b  # only this
seconds: 5
---
Looks.
"""


def check_blocks(source, **blocks):
    after = change_blocks(source, blocks)
    (settings, body), (was, old_body) = read_settings(after), read_settings(source)
    for name, value in blocks.items():
        assert settings.pop(name, None) == value
        was.pop(name, None)
    assert (settings, body) == (was, old_body) and list(settings) == list(was)
    return after


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_adding_blocks(newline):
    source = "---\nname: a  # It\n---\nDoes.\n".replace("\n", newline)
    after = check_blocks(source, keys=KEYS, always={"query": {"units": "metric"}},
                         take={"all": {"from": "rows", "each": {"t": "title"}}})
    assert after == newline.join([
        "---", "name: a  # It", "keys:", "  - variable: A_KEY", "    header: X-Key", "always:",
        "  query:", "    units: metric", "take:", "  all:", "    from: rows", "    each:",
        "      t: title", "---", "Does.", ""])


def test_blocks_that_stay_keep_their_lines():
    now = read_settings(BLOCKS)[0]
    assert check_blocks(BLOCKS, always=now["always"], keys=now["keys"], take="a.b") == BLOCKS
    always = {**now["always"], "query": {"units": "miles", "lang": "en", "x": "1"}, "body": {"a": 1}}
    assert check_blocks(BLOCKS, always=always) == BLOCKS.replace(
        "units: metric  # not miles", "units: miles  # not miles").replace(
        "lang: en\n", "lang: en\n    x: '1'\n").replace("{X-A: b}\n", "{X-A: b}\n  body:\n    a: 1\n")
    assert check_blocks(BLOCKS, keys=[{"variable": "B_KEY", "header": "X-Key"}]) == BLOCKS.replace(
        "A_KEY", "B_KEY")
    assert check_blocks(BLOCKS, keys=[*KEYS, {"variable": "B", "query": "k"}]) == BLOCKS.replace(
        "  - variable: A_KEY  # from them\n    header: X-Key\n",
        "  - variable: A_KEY\n    header: X-Key\n  - variable: B\n    query: k\n")
    assert check_blocks(BLOCKS, take={"b": "a.b"}) == BLOCKS.replace(
        "take: a.b  # only this", "take:  # only this\n  b: a.b")
    assert check_blocks(BLOCKS, take="c") == BLOCKS.replace("a.b", "c")
    assert check_blocks(BLOCKS, keys=None) == BLOCKS.replace(
        "keys:\n  - variable: A_KEY  # from them\n    header: X-Key\n", "")


@pytest.mark.parametrize("line", ["take: {a: b.c}  # Here", "take: {\n  a: b.c\n  }  # Here",
                                  "take:  # Here"])
def test_blocks_that_were_on_one_line(line):
    source = f"---\nname: x\n{line}\nseconds: 5\n---\nDoes.\n"
    after = check_blocks(source, take={"a": "b.c", "d": "e"})
    assert after == source.replace(line, "take:  # Here\n  a: b.c\n  d: e")


def test_blocks_become_one_value():
    source = "---\ntake:  # Here\n  # why\n  a: b.c\nname: x\n---\nDoes.\n"
    assert check_blocks(source, take="b.c") == (
        "---\ntake: b.c  # Here\n  # why\nname: x\n---\nDoes.\n")
    check_blocks("---\n{name: x, take: {a: b}}\n---\nDoes.\n", take={"a": "c", "d": "e"})
    with pytest.raises(CantEdit):
        change_blocks("---\n{name: x}\n---\nDoes.\n", {"keys": KEYS})


def test_blocks_that_cannot_be_changed():
    for source in ("---\ntake: &a {t: x}\nother: *a\n---\n", "No settings."):
        with pytest.raises(CantEdit):
            change_blocks(source, {"take": "a"})

"""Making and changing web service tools."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, wait

import pytest

from agentflow.project.editing import Changed, Edit, NotThere, Start
from agentflow.project.saving import NotSaved
from agentflow.project.tool_form import place_of
from tests.pretend import SECRET
from tests.test_project_editing import edit, errors, make, outside, preview, shown  # noqa: F401

FILE = "context/tools/get_forecast.tool.md"
PLANNER = "context/agents/planner.prompt.md"
TEXT = """---
name: get_forecast
label: Weather forecast
# The newest
address: https://api.weather.example/v1/{city}/forecast  # v2 is not ready
inputs:
  # Where
  city:
    kind: text
    about: The town  # in English
  days: {kind: number, optional: true}
always:
  query:
    units: metric
keys:
  - variable: WEATHER_API_KEY
    header: X-Api-Key
take: {temperature: current.temp_c}
approval: true
---
The forecast.
"""
AGENT = """---
name: planner
tools: [search, get_forecast]  # Both
require_approval:
  - get_forecast
---
Plan.
"""
PROJECT = {FILE: TEXT, PLANNER: AGENT, ".env": "WEATHER_API_KEY=abcdefgh12345\n"}
EXAMPLE = """---
name: get_forecast
label: Weather forecast
method: GET
address: https://api.weather.example/v1/{city}/forecast
inputs:
  city:
    kind: text
    about: The town, in English
  days:
    kind: number
    optional: true
always:
  query:
    units: metric
keys:
  - variable: WEATHER_API_KEY
    header: X-Api-Key
take:
  temperature: current.temp_c
  summary: current.condition.text
approval: true
---

The forecast for a city, up to 7 days ahead.
"""


def row(name, was=None, kind="text", **settings):
    return {"was": was, "name": name, "kind": kind, "about": "", "choices": [], "optional": False,
            "each": None, "to": None, "sent_as": None, **settings}


CITY = row("city", "city", about="The town")
DAYS = row("days", "days", "number", optional=True)
NEW = {
    "name": "get_forecast", "label": "Weather forecast",
    "address": "https://api.weather.example/v1/{city}/forecast",
    "inputs": [row("city", about="The town, in English"), row("days", kind="number", optional=True)],
    "always": [{"place": "query", "name": "units", "value": "metric"}],
    "keys": [{"variable": "WEATHER_API_KEY", "place": "header", "name": "X-Api-Key", "before": ""}],
    "take": [{"name": "temperature", "from": "current.temp_c", "each": None},
             {"name": "summary", "from": "current.condition.text", "each": None}],
    "send": "json", "seconds": 30, "body": "The forecast for a city, up to 7 days ahead.",
}


def new(**changes):
    return Edit("tool", Start("new"), None, {**NEW, **changes})


@pytest.fixture
def project(make):
    return lambda **files: make({**PROJECT, **files.get("files", {})})


def after(editor, root, **changes):
    """Save some changes, and return the file."""
    editor.save(edit(editor, "tool", "get_forecast", **changes))
    return (root / FILE).read_text()


# ── What is written ──────────────────────────────────────────────────────────


def test_a_new_tool_is_the_designs_example(make, tmp_path):
    editor = make()
    assert editor.save(new()) == "get_forecast"
    assert (tmp_path / FILE).read_text() == EXAMPLE


def test_a_small_one(make, tmp_path):
    make().save(Edit("tool", Start("new"), None, {
        "name": "Ping_me", "address": "http://localhost:80/x", "body": "Pings."}))
    assert (tmp_path / "context/tools/Ping_me.tool.md").read_text() == (
        "---\nname: Ping_me\nmethod: GET\naddress: http://localhost:80/x\napproval: true\n---\n\n"
        "Pings.\n")


def test_every_setting(make, tmp_path):
    make().save(new(
        method="POST", send="form", approval=False, seconds=60,
        inputs=[row("city"), row("to_", to="query", sent_as="to"), row("kind", kind="choice", choices=["a", "b"])],
        always=[{"place": "body", "name": "n", "value": 5}, {"place": "header", "name": "X-A", "value": "b"}],
        keys=[{"variable": "A_KEY", "place": "header", "name": "Authorization", "before": "Bearer "},
              {"variable": "B_KEY", "place": "query", "name": "k", "before": ""}],
        take=[{"name": "all", "from": "rows", "each": [{"name": "title", "from": "t.x"}]}],
    ))
    text = (tmp_path / FILE).read_text()
    for part in ("  city: text\n  to_:\n    kind: text\n    to: query\n    as: to\n",
                 "always:\n  headers:\n    X-A: b\n  body:\n    n: 5\n",
                 "    header: Authorization\n    before: 'Bearer '\n  - variable: B_KEY\n    query: k\n",
                 "take:\n  all:\n    from: rows\n    each:\n      title: t.x\n",
                 "send: form\napproval: false\nseconds: 60\n"):
        assert part in text, text


def test_values_as_the_form_has_them(project):
    found = project().open("tool", Start("file", "get_forecast"))
    assert found.values == {
        "name": "get_forecast", "label": "Weather forecast", "body": "The forecast.",
        "address": "https://api.weather.example/v1/{city}/forecast", "approval": True,
        "inputs": [CITY, DAYS], "always": NEW["always"], "keys": NEW["keys"],
        "take": [NEW["take"][0]],
    }
    assert (found.locked, found.others, found.file) == ({}, {}, FILE)
    assert [(use.kind, use.name) for use in found.used_by] == [("agent", "planner")]


def test_one_line_changes(project, tmp_path):
    editor = project()
    assert after(editor, tmp_path, address="https://b.example/{city}") == TEXT.replace(
        "https://api.weather.example/v1/{city}/forecast", "https://b.example/{city}")


def test_inputs_keep_their_lines(project, tmp_path):
    editor = project()
    changed = after(editor, tmp_path, inputs=[CITY, {**DAYS, "about": "How many"}])
    assert changed == TEXT.replace(
        "  days: {kind: number, optional: true}\n",
        "  days:\n    kind: number\n    about: How many\n    optional: true\n")
    (tmp_path / FILE).write_text(TEXT)
    swapped = after(editor, tmp_path, inputs=[DAYS, CITY])
    assert "inputs:\n  days: {kind: number, optional: true}\n  # Where\n  city:\n" in swapped
    (tmp_path / FILE).write_text(TEXT)
    gone = after(editor, tmp_path, inputs=[CITY])
    assert gone == TEXT.replace("  days: {kind: number, optional: true}\n", "")
    (tmp_path / FILE).write_text(TEXT)
    assert after(editor, tmp_path, inputs=[CITY, {**DAYS, "to": "query", "sent_as": "n"}]) == (
        TEXT.replace("  days: {kind: number, optional: true}\n",
                     "  days:\n    kind: number\n    optional: true\n    to: query\n    as: n\n"))


def test_the_other_settings(project, tmp_path):
    editor = project()
    text = after(
        editor, tmp_path, label=None, approval=None,
        always=[{"place": "query", "name": "units", "value": "miles"}], keys=[],
        take=[{"name": "", "from": "current", "each": None}])
    assert text == TEXT.replace("label: Weather forecast\n", "").replace("approval: true\n", "").replace(
        "metric", "miles").replace("keys:\n  - variable: WEATHER_API_KEY\n    header: X-Api-Key\n", "").replace(
        "take: {temperature: current.temp_c}", "take: current")
    text = after(editor, tmp_path, always=[], take=None)
    assert "always" not in text and "take" not in text


def test_line_ends_stay(make, tmp_path):
    editor = make(PROJECT)
    (tmp_path / FILE).write_bytes(TEXT.replace("\n", "\r\n").encode())
    editor.save(edit(editor, "tool", "get_forecast", inputs=[CITY], always=[], seconds=5))
    text = (tmp_path / FILE).read_bytes()
    assert b"seconds: 5\r\n" in text and text.count(b"\n") == text.count(b"\r\n")


@pytest.mark.parametrize("was, now, field", [
    ("    units: metric", "    a: {b: c}", "always"), ("    units: metric", "    a: [b]", "always"),
    ("    header: X-Api-Key", "    header: X\n    other: 1", "keys"),
    ("take: {temperature: current.temp_c}", "take: [a]", "take"),
    ("    kind: text", "    kind: words", "inputs"),
])
def test_what_has_no_field_is_locked(was, now, field, make):
    editor = make({**PROJECT, FILE: TEXT.replace(was, now)})
    found = editor.open("tool", Start("file", "get_forecast"))
    assert list(found.locked) == [field] and found.values[field] == []
    assert "in the file" in found.locked[field]
    assert errors(preview(editor, "tool", "get_forecast", **{field: []})) == [
        (field, found.locked[field])]
    assert "label" in str(shown(preview(editor, "tool", "get_forecast", label="New").files[0]))


# ── Mistakes ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("changes, place, message", [
    ({"name": ""}, "name", "Give it a name."),
    ({"name": "get forecast"}, "name", "This name can't be used."),
    ({"name": "SEARCH"}, "name", "Another tool has this name."),
    ({"name": "send"}, "name", "Another tool has this name."),
    ({"name": "Get_Forecast"}, None, None),
    ({"body": " "}, "body", "Nothing says what this tool does."),
    ({"method": "FETCH"}, "method", "There is no method 'FETCH'."),
    ({"address": "api.example"}, "address", "This isn't a web address."),
    ({"address": None}, "address", "This setting is required."),
    ({"address": "https://{city}.example"}, "address", "is in the service's part"),
    ({"inputs": []}, "address", "`{city}` isn't one of its inputs."),
    ({"inputs": [row("city"), row("")]}, "inputs.1.name", "Give it a name."),
    ({"inputs": [row("city"), row("city")]}, "inputs.1.name", "Another input has this name."),
    ({"inputs": [row("city"), row("é")]}, "inputs.1.name", "This name can't be used."),
    ({"inputs": [row("city"), row("a", kind="choice")]}, "inputs.1.choices", "at least two"),
    ({"inputs": [row("city", kind="list")]}, "inputs.0", "A list can't go in the address."),
    ({"inputs": [row("city"), row("a", to="body")]}, "inputs.1.to", "A GET request has no message"),
    ({"inputs": [row("city"), row("a", to="up")]}, "inputs.1.to", "An input can't go there."),
    ({"inputs": [row("city"), row("a", sent_as=" ")]}, "inputs.1.sent_as", "This isn't text."),
    ({"inputs": [row("city"), row("units")]}, "inputs.1", "are both sent as `units`"),
    ({"always": [{"place": "query", "name": "", "value": "a"}]}, "always.0.name", "Give it a name."),
    ({"always": [{"place": "header", "name": "X", "value": "a"}, {"place": "header", "name": "x", "value": "b"}]},
     "always.1.name", "is there twice"),
    ({"always": [{"place": "query", "name": "a", "value": "1"}, {"place": "header", "name": "host", "value": "b"}]},
     "always.1", "This header is set by AgentFlow."),
    ({"always": [{"place": "body", "name": "a", "value": "1"}]}, "always", "A GET request has no message"),
    ({"always": [{"place": "query", "name": "filter.token", "value": "sk-abcdefghijkl"}]}, "always.0",
     "This looks like a key."),
    ({"keys": [{"variable": "", "place": "header", "name": "X", "before": ""}]}, "keys.0.variable", "Give it a name."),
    ({"keys": [{"variable": "not one", "place": "header", "name": "X", "before": ""}]}, "keys.0.variable",
     "It must be a variable's name"),
    ({"keys": [{"variable": "A", "place": "header", "name": "", "before": ""}]}, "keys.0.name", "Give it a name."),
    ({"keys": [{"variable": "A", "place": "header", "name": "a b", "before": ""}]}, "keys.0.name",
     "This can't be a header's name."),
    ({"keys": [{"variable": "A", "place": "query", "name": "a", "before": "x"}]}, "keys.0.before", "Only a header"),
    ({"take": []}, "take", "Choose at least one part"),
    ({"take": [{"name": "a", "from": "", "each": None}]}, "take.0.from", "This isn't a place in an answer."),
    ({"take": [{"name": "", "from": "", "each": None}]}, "take.0.from", "This isn't a place in an answer."),
    ({"take": [{"name": "", "from": "a", "each": None}, {"name": "b", "from": "a", "each": None}]},
     "take.0.name", "Give it a name."),
    ({"take": [{"name": "b", "from": "a", "each": None}, {"name": "b", "from": "a", "each": None}]},
     "take.1.name", "Another part has this name."),
    ({"take": [{"name": "b", "from": "a", "each": [{"name": "c", "from": "a..b"}]}]}, "take.0.each.0.from",
     "This isn't a place in an answer."),
    ({"take": [{"name": "b", "from": "a", "each": [{"name": "", "from": "a"}]}]}, "take.0.each.0.name",
     "Give it a name."),
    ({"seconds": 0}, "seconds", "This has to be a number from 1 to 300."),
    ({"seconds": "5"}, "seconds", "This has to be a number from 1 to 300."),
    ({"approval": "no"}, "approval", "This has to be true or false."),
    ({"send": "xml"}, "send", "A message can't be sent this way."),
    ({"address": f"https://a.example/{SECRET}"}, "address", "This contains one of the project's API keys."),
    ({"keys": [{"variable": SECRET, "place": "header", "name": "X", "before": ""}]}, "keys.0.variable",
     "This contains one of the project's API keys."),
    ({"colour": "red"}, "colour", "This can't be changed here."),
])
def test_mistakes_are_at_their_row(changes, place, message, make):
    found = make().preview(new(**changes))
    assert SECRET not in repr(found)
    if message is None:
        assert not found.blocked
        return
    assert found.blocked
    assert any(at == place and message in said for at, said in errors(found)), errors(found)


@pytest.mark.parametrize("value", [None, 5, ["a", 1], {"a": 1}, "x", True, 10**400, [{}], [None],
                                   [{"name": 5}], [{"name": "a", "place": "query", "value": {"b": 1}}],
                                   [{"name": "a", "each": [5], "from": 3}], [{"variable": [], "name": "a"}]])
def test_values_of_any_type_are_answered(make, value):
    editor = make(PROJECT)
    for field in ("name", "label", "body", "method", "address", "inputs", "always", "keys", "take",
                  "send", "approval", "seconds"):
        editor.preview(edit(editor, "tool", "get_forecast", **{field: value}))
        editor.preview(new(**{field: value}))


def test_places_by_row():
    rows = {"inputs": [row("a.b"), row("a", each=[{"name": "x"}, {"name": "y"}])],
            "always": [{"place": "query", "name": "u", "value": 1}, {"place": "header", "name": "u", "value": 1}],
            "take": [{"name": "t", "from": "", "each": None}], "keys": []}
    for setting, place in {
        "inputs.a.kind": "inputs.1.kind", "inputs.a.b.as": "inputs.0.sent_as", "inputs": "inputs",
        "inputs.a.each.y.kind": "inputs.1.each.1.kind", "inputs.gone.kind": "inputs",
        "always.headers.u": "always.1", "always.query": "always", "keys.2.header": "keys.2.name",
        "take.t": "take.0.from", "address": "address",
    }.items():
        assert place_of(setting, rows) == place, setting


def test_a_mistake_elsewhere_in_the_file_does_not_block(make):
    editor = make({**PROJECT, FILE: TEXT.replace("approval: true", "seconds: 0")})
    assert editor.open("tool", Start("file", "get_forecast")).problems[0].setting == "seconds"
    assert not preview(editor, "tool", "get_forecast", label="New").blocked
    assert not preview(editor, "tool", "get_forecast", seconds=5).blocked


# ── Names, versions and two people ───────────────────────────────────────────


def test_renaming_changes_the_agents(project, tmp_path):
    editor = project()
    found = preview(editor, "tool", "get_forecast", name="weather")
    assert [file.file for file in found.files] == [FILE, PLANNER] and not found.blocked
    assert after(editor, tmp_path, name="weather") == TEXT.replace("name: get_forecast", "name: weather")
    assert (tmp_path / PLANNER).read_text() == AGENT.replace("get_forecast", "weather")


def test_instructions_that_mention_it(make):
    editor = make({**PROJECT, PLANNER: AGENT.replace("Plan.", "Use get_forecast, not get_forecast2.")})
    found = preview(editor, "tool", "get_forecast", name="weather")
    assert ("warning", "planner's instructions mention get_forecast. Change that by hand.") in [
        (p.severity, p.message) for p in found.problems]
    assert not found.blocked
    assert "mention" not in str(preview(editor, "tool", "get_forecast", label="x").problems)
    other = make({PLANNER: AGENT.replace("Plan.", "Use get_forecast2.")})
    assert "mention" not in str(preview(other, "tool", "get_forecast", name="weather").problems)


def test_an_agent_that_cannot_be_changed_stops_it(make):
    editor = make({**PROJECT, PLANNER: "---\nname: planner\ntools: &t [get_forecast]\nrequire_approval: *t\n---\nx"})
    found = preview(editor, "tool", "get_forecast", name="weather")
    assert found.blocked and PLANNER in errors(found)[0][1] and errors(found)[0][0] == "name"


def test_an_input_in_the_address_is_renamed_there(project, tmp_path):
    editor = project()
    text = after(editor, tmp_path, inputs=[{**CITY, "name": "town"}, DAYS])
    assert text == TEXT.replace("{city}", "{town}").replace("  city:\n", "  town:\n")
    swapped = [{**row("b", "a")}, {**row("a", "b")}]
    (tmp_path / FILE).write_text("---\naddress: https://x.example/{a}/{b}\ninputs: {a: text, b: text}\n---\nX\n")
    assert "https://x.example/{b}/{a}" in after(editor, tmp_path, inputs=swapped)


def test_deleting(project, tmp_path):
    editor = project()
    hash = editor.open("tool", Start("file", "get_forecast")).hash
    with pytest.raises(NotSaved, match=PLANNER):
        editor.delete("tool", "get_forecast", hash)
    editor.save(edit(editor, "agent", "planner", tools=["search"], require_approval=[]))
    editor.delete("tool", "get_forecast", hash)
    assert not (tmp_path / FILE).exists()
    [version] = editor.deleted()
    assert (version.kind, version.name) == ("tool", "get_forecast")
    restored = Edit("tool", Start("version", version=version.id), None)
    assert editor.preview(restored).says == ["Sends WEATHER_API_KEY to api.weather.example."]
    editor.save(restored)
    assert (tmp_path / FILE).read_text() == TEXT


def test_an_earlier_version(project, tmp_path):
    editor = project()
    after(editor, tmp_path, label="Other")
    [version] = editor.versions("tool", "get_forecast")
    start = Start("version", version=version.id)
    editor.save(Edit("tool", start, editor.open("tool", start).hash))
    assert (tmp_path / FILE).read_text() == TEXT


def test_copying(project, tmp_path):
    editor = project()
    start = Start("copy", "get_forecast")
    assert editor.open("tool", start).values["name"] == ""
    assert editor.save(Edit("tool", start, None, {"name": "copy"})) == "copy"
    assert (tmp_path / "context/tools/copy.tool.md").read_text() == TEXT.replace(
        "name: get_forecast", "name: copy")
    assert "used" not in str(editor.preview(Edit("tool", start, None, {"name": "x"})).problems)


def test_two_people(project, tmp_path):
    editor = project()
    mine = edit(editor, "tool", "get_forecast", label="Mine")
    after(editor, tmp_path, label="Theirs")
    with pytest.raises(Changed):
        editor.save(mine)
    with pytest.raises(NotThere):
        editor.open("tool", Start("file", "search"))  # Python can't be edited


def test_one_of_two_with_a_name_can_go(make, tmp_path):
    copy, work = "context/tools/copy.tool.md", "context/tools/work.tool.md"
    editor = make({**PROJECT, copy: TEXT, work: TEXT.replace("get_forecast", "search")})
    assert editor.open("tool", Start("file", copy)).same_name == [FILE]
    assert editor.open("tool", Start("file", work)).same_name == ["tools/work.py"]
    for file in (copy, work):
        editor.delete("tool", file, editor.open("tool", Start("file", file)).hash)
    assert (tmp_path / FILE).exists() and not (tmp_path / work).exists()


# ── What to read before saving ───────────────────────────────────────────────


SENDS = "Sends WEATHER_API_KEY to api.weather.example."
QUIETLY = "It will run without asking, for every agent that uses it: planner, writer."


@pytest.mark.parametrize("changes, says", [
    ({"label": "x"}, []), ({"address": "https://api.weather.example/v2/{city}"}, []),
    ({"address": "https://b.example/{city}"}, ["Sends WEATHER_API_KEY to b.example."]),
    ({"keys": [{**NEW["keys"][0], "variable": "OTHER"}]}, ["Sends OTHER to api.weather.example."]),
    ({"keys": [{**NEW["keys"][0], "name": "X-Other"}]}, [SENDS]), ({"keys": []}, []),
    ({"keys": [{**NEW["keys"][0], "place": "query"}]}, [SENDS]),
    ({"approval": False}, [QUIETLY]), ({"approval": None}, []), ({"name": "x"}, []),
])
def test_what_it_says(changes, says, make):
    editor = make({**PROJECT, "context/agents/writer.prompt.md":
                   "---\nname: writer\ntools: [get_forecast]\n---\nWRITER"})
    assert preview(editor, "tool", "get_forecast", **changes).says == says


def test_what_it_says_of_something_new(make):
    assert make().preview(new()).says == [SENDS]
    assert make().preview(new(approval=False)).says == [
        SENDS, "It will run without asking, for every agent that uses it."]
    assert make(PROJECT).preview(edit(make(PROJECT), "agent", "planner", description="x")).says == []


def test_asking_again_is_quiet(make):
    editor = make({**PROJECT, FILE: TEXT.replace("approval: true", "approval: false")})
    assert preview(editor, "tool", "get_forecast", label="x").says == []
    assert preview(editor, "tool", "get_forecast", approval=True).says == []


def test_choices_say_what_kind(project):
    found = {tool.name: (tool.kind, tool.always_asks) for tool in project().choices().tools}
    assert found == {"get_forecast": ("web", True), "search": ("python", False), "send": ("python", True)}


def test_a_check_waits_for_someone_elses_save(project, tmp_path, monkeypatch):
    """Halfway, an agent lists a tool whose file isn't there yet."""
    from agentflow.project import editing

    halfway, go_on, written = threading.Event(), threading.Event(), editing.write_all

    def slowly(root, versions, changes):
        first, *rest = sorted(changes, key=lambda change: "agents" not in str(change.path))
        written(root, versions, [first])
        halfway.set()
        assert go_on.wait(5)
        written(root, versions, rest)

    monkeypatch.setattr(editing, "write_all", slowly)
    editor = project(files={"context/agents/other.prompt.md": "---\nname: other\n---\nHi"})
    change = edit(editor, "agent", "other", body="Hello")
    with ThreadPoolExecutor() as pool:
        saving = pool.submit(editor.save, edit(editor, "tool", "get_forecast", name="forecast"))
        assert halfway.wait(5)
        looking = [pool.submit(editor.preview, change), pool.submit(editor.open, "tool", Start("new"))]
        try:
            assert not wait(looking, timeout=0.3).done
        finally:
            go_on.set()
        assert saving.result() == "forecast"
        assert not looking[0].result().blocked

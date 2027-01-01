"""Reading agents and shared text for editing, and checking changes before they are saved."""
from __future__ import annotations

import pytest

from agentflow import Project
from agentflow.project import models
from agentflow.project.editing import Changed, Edit, Start
from tests.pretend import FILES, REPORT, SECRET, workflow

WRITER, CHECKER = "context/agents/writer.prompt.md", "context/agents/checker.prompt.md"
STYLE, WHEN = "context/shared/style.context.md", "context/shared/when.context.md"
REPORT_FILE = "context/workflows/report.workflow.md"
COMMENTED = """---
name: writer
# Keep this low
temperature: 0.2   # tested
tools: [search]
house_rule: kept
---
WRITER {{topic}}
"""


@pytest.fixture(autouse=True)
def outside(monkeypatch):
    monkeypatch.setattr(models, "is_installed", lambda kind: kind != "openai")
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)


@pytest.fixture
def make(tmp_path):
    def build(files=None):
        for name, text in {**FILES, **REPORT, **(files or {})}.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return Project(tmp_path).editor

    return build


def edit(editor, kind, name, /, **changes):
    start = Start("file", name)
    return Edit(kind, start, editor.open(kind, start).hash, changes)


def preview(editor, kind, name, /, **changes):
    return editor.preview(edit(editor, kind, name, **changes))


def shown(change):
    return [line for line in change.lines if line[0] != "same"]


def errors(found):
    return [(p.setting, p.message) for p in found.problems if p.severity == "error"]


# ── Opening ──────────────────────────────────────────────────────────────────


def test_an_agents_values_are_those_in_its_file(make):
    found = make({WRITER: COMMENTED}).open("agent", Start("file", "writer"))
    assert found.values == {"name": "writer", "tools": ["search"], "body": "WRITER {{topic}}"}
    assert found.others == {"temperature": 0.2, "house_rule": "kept"}
    assert (found.file, found.locked, found.unreadable) == (WRITER, {}, None)
    assert [(use.kind, use.name) for use in found.used_by] == [("workflow", "report")]


def test_wrong_values_are_shown_with_what_is_wrong(make):
    found = make({WRITER: "---\nname: writer\nmax_tokens: lots\n---\nHi"}).open(
        "agent", Start("file", "writer"))
    assert found.values["max_tokens"] == "lots"
    assert [p.setting for p in found.problems] == ["max_tokens"]


def test_settings_that_cannot_be_read(make):
    found = make({WRITER: f"---\nname: [writer\n---\nHi {SECRET}"}).open(
        "agent", Start("file", "writer"))
    assert "name: [writer" in found.unreadable and SECRET not in repr(found)
    assert found.problems and set(found.locked) >= {"name", "body"}


def test_a_field_holding_a_key_is_locked_and_hidden(make):
    editor = make({WRITER: f"---\nname: writer\ndescription: d\n---\nUse {SECRET}"})
    found = editor.open("agent", Start("file", "writer"))
    assert list(found.locked) == ["body"] and "key" in found.locked["body"]
    assert SECRET not in repr(found)
    assert not editor.preview(edit(editor, "agent", "writer", description="new")).blocked
    assert SECRET not in repr(editor.preview(edit(editor, "agent", "writer", description="new")))


@pytest.mark.parametrize("name, text", [
    (WHEN, None), (STYLE, "---\na: &x 1\nb: *x\n---\nHi"),
])
def test_files_that_cannot_be_edited_are_locked(make, name, text):
    key = name.removeprefix("context/")
    editor = make({name: text} if text else None)
    found = editor.open("text", Start("file", key))
    assert set(found.locked) == {"name", "body"} and all(found.locked.values())
    assert editor.preview(Edit("text", Start("file", key), found.hash, {"body": "x"})).blocked


def test_shared_text_and_what_uses_it(make):
    editor = make({"context/agents/own.context.md": "Own", "context/more/x.context.md": "X"})
    found = editor.open("text", Start("file", "shared/blog.context.md"))
    assert found.values == {"name": "blog", "body": "BLOG RULES"}
    assert [(use.kind, use.name) for use in found.used_by] == [("text", "shared/when.context.md")]
    assert {(text.name, text.label) for text in editor.texts()} >= {
        ("own.context.md", "agents/own"), ("more/x.context.md", "more/x"),
        ("shared/blog.context.md", "blog"),
    }


def test_what_does_not_exist(make):
    for start in (Start("file", "nobody"), Start("version", version="../../.env"), Start("copy", "x")):
        for kind in ("agent", "text"):
            with pytest.raises(KeyError):
                make().open(kind, start)


def test_choices(make):
    editor = make({
        "agentflow.yaml": "name: H\nprovider: google\nmodel: gemini-x\n",
        CHECKER: "---\nname: checker\nprovider: anthropic\nmodel: claude-x\n---\nHi",
    })
    found = editor.choices()
    why = {provider.name: provider.why_not for provider in found.providers}
    assert why["google"] is None and "ANTHROPIC_API_KEY" in why["anthropic"]
    assert "package" in why["openai"]
    assert found.models == {"google": ["gemini-x"], "anthropic": ["claude-x"]}
    assert {tool.name: tool.always_asks for tool in found.tools} == {"search": False, "send": True}
    assert found.defaults["max_tool_rounds"] == 6 and found.defaults["provider"] == "google"


# ── Previewing ───────────────────────────────────────────────────────────────


def test_a_preview_shows_only_what_changes_and_writes_nothing(make, tmp_path):
    editor = make({WRITER: COMMENTED})
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    found = preview(editor, "agent", "writer", description="Writes", tools=["search", "send"])
    [change] = found.files
    assert (change.file, change.was, found.blocked) == (WRITER, None, False)
    assert shown(change) == [
        ("removed", "tools: [search]"), ("added", "tools: [search, send]"),
        ("added", "description: Writes"),
    ]
    assert [(t.name, t.variables) for t in found.tries] == [("writer", ["topic"])]
    assert before == {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}


def test_clearing_a_setting_goes_back_to_the_default(make):
    editor = make({WRITER: "---\nname: writer\nmax_tokens: 5\n---\nHi"})
    [change] = preview(editor, "agent", "writer", max_tokens=None).files
    assert shown(change) == [("removed", "max_tokens: 5")]


def test_nothing_changed(make):
    found = preview(make(), "agent", "writer", tools=["search"], description="", provider=None)
    assert (found.files, found.blocked) == ([], False)


def test_require_approval_keeps_the_spelling_it_has(make):
    editor = make({WRITER: "---\nname: writer\ntools: [search]\nrequireApproval: [search]\n---\nHi"})
    assert editor.open("agent", Start("file", "writer")).values["require_approval"] == ["search"]
    [change] = preview(editor, "agent", "writer", require_approval=[]).files
    assert shown(change)[1] == ("added", "requireApproval: []")


@pytest.mark.parametrize("changes, field", [
    ({"tools": ["nothing"]}, "tools"), ({"max_tokens": 0}, "max_tokens"),
    ({"max_tokens": "5"}, "max_tokens"), ({"max_tokens": True}, "max_tokens"),
    ({"tools": "search"}, "tools"), ({"body": 5}, "body"), ({"temperature": 1}, "temperature"),
    ({"name": ""}, "name"), ({"name": "../x"}, "name"), ({"name": "checker"}, "name"),
    ({"name": "x" * 61}, "name"), ({"name": "-x"}, "name"),
    ({"body": f"Use {SECRET}"}, "body"), ({"body": "Use [hidden]"}, "body"),
    ({"provider": "openai", "model": "m"}, None),
    ({"tools": [], "require_approval": ["send"]}, "require_approval"),
])
def test_a_mistake_blocks_saving_and_names_its_field(make, changes, field):
    found = preview(make(), "agent", "writer", **changes)
    assert found.blocked and field in [setting for setting, _ in errors(found)]
    assert SECRET not in repr(found)


def test_a_missing_key_is_only_a_warning(make):
    found = preview(make(), "agent", "writer", provider="anthropic", model="m")
    assert not found.blocked and "ANTHROPIC_API_KEY" in [p.setting for p in found.problems]


def test_taking_away_a_tool_that_needs_approval_here_is_blocked(make):
    editor = make({WRITER: "---\nname: writer\ntools: [send]\nrequire_approval: [send]\n---\nHi"})
    found = preview(editor, "agent", "writer", tools=[])
    assert found.blocked and [setting for setting, _ in errors(found)] == ["require_approval"]


def test_fixing_one_mistake_can_reveal_another(make):
    editor = make({WRITER: "---\nname: writer\nmax_tokens: lots\ntools: [nothing]\n---\nHi"})
    found = preview(editor, "agent", "writer", max_tokens=5)
    assert not found.blocked and [setting for setting, _ in errors(found)] == ["tools"]


def test_mistakes_elsewhere_do_not_block(make):
    editor = make({CHECKER: "---\nname: checker\ntools: [nothing]\n---\nHi"})
    found = preview(editor, "agent", "writer", description="new")
    assert not found.blocked and errors(found) == []


def test_a_change_made_elsewhere_is_noticed(make, tmp_path):
    editor = make()
    change = edit(editor, "agent", "writer", description="new")
    (tmp_path / WRITER).write_text(COMMENTED)
    with pytest.raises(Changed):
        editor.preview(change)
    (tmp_path / WRITER).unlink()
    with pytest.raises(Changed):
        editor.preview(change)


# ── New, copied and renamed ──────────────────────────────────────────────────


def test_a_new_agent(make):
    editor = make({"context/agents/news-writer.prompt.md": "---\nname: taken\n---\nHi"})
    found = editor.preview(Edit("agent", Start("new"), None, {
        "name": "News Writer", "body": "Write {{topic}}", "tools": ["search"], "max_tokens": None}))
    [change] = found.files
    assert (found.name, change.file) == ("News Writer", "context/agents/news-writer-2.prompt.md")
    assert [text for _, text in change.lines] == [
        "---", "name: News Writer", "tools: [search]", "---", "", "Write {{topic}}"]
    assert not found.blocked


def test_any_mistake_blocks_something_new(make):
    found = make({"agentflow.yaml": "name: H\n"}).preview(
        Edit("agent", Start("new"), None, {"name": "a", "body": "Hi"}))
    assert found.blocked and "provider" in [setting for setting, _ in errors(found)]
    found = make().preview(Edit("agent", Start("new"), None, {"body": "Hi"}))
    assert found.blocked and [setting for setting, _ in errors(found)] == ["name"]


def test_new_shared_text(make):
    editor = make()
    found = editor.preview(Edit("text", Start("new"), None, {"name": "tone", "body": "Calm\n"}))
    [change] = found.files
    assert (found.name, change.file) == ("shared/tone.context.md", "context/shared/tone.context.md")
    assert change.lines == [("added", "Calm")]
    for bad in ("two words", "Style", "a/b"):
        assert editor.preview(Edit("text", Start("new"), None, {"name": bad, "body": "x"})).blocked


def test_copying_keeps_comments_and_settings_without_a_field(make):
    editor = make({WRITER: COMMENTED})
    found = editor.preview(Edit("agent", Start("copy", "writer"), None, {"name": "author"}))
    assert "\n".join(text for _, text in found.files[0].lines) + "\n" == COMMENTED.replace(
        "name: writer", "name: author")
    assert editor.preview(Edit("agent", Start("copy", "writer"), None, {})).blocked


def test_renaming_an_agent_updates_workflows(make):
    editor = make(workflow("more", "id: writer, agent: writer, next: b",
                           "id: b, agent: writer, inputs: {message: writer.text}"))
    found = preview(editor, "agent", "writer", name="author")
    assert {change.file for change in found.files} == {
        WRITER, REPORT_FILE, "context/workflows/more.workflow.md"}
    more = next(change for change in found.files if "more" in change.file)
    assert [text for kind, text in shown(more) if kind == "added"] == [
        "  - {id: writer, agent: author, next: b}",
        "  - {id: b, agent: author, inputs: {message: writer.text}}"]
    assert not found.blocked


def test_renaming_shared_text_moves_it_and_updates_profiles(make):
    editor = make({CHECKER: "---\nname: checker\ncontext_files:\n  - shared/blog.context.md  # why\n---\nHi"})
    found = preview(editor, "text", "shared/blog.context.md", name="articles")
    assert found.name == "shared/articles.context.md" and not found.blocked
    moved = next(change for change in found.files if change.was)
    assert (moved.file, moved.was) == (
        "context/shared/articles.context.md", "context/shared/blog.context.md")
    assert {change.file for change in found.files} == {moved.file, CHECKER, WHEN}


@pytest.mark.parametrize("file, text", [
    ("context/router.prompt.md", "---\nroutingRules:\n  - {if: a, routeTo: writer}\n---\n"),
    ("context/domains/x.domain.md", "---\nname: x\nagents: [writer]\n---\n"),
    ("context/agents/writer.memory.md", "---\nagent: writer\n---\n"),
    ("context/router.prompt.md", "---\nbad: [\n---\n"),
    ("context/workflows/bad.workflow.md", "---\nbad: [writer\n---\n"),
    ("context/workflows/bad.workflow.md",
     "---\nname: bad\nx: &a 1\nnodes:\n  - {id: a, agent: writer}\n---\n"),
])
def test_files_that_cannot_be_updated_stop_a_rename(make, file, text):
    found = preview(make({file: text}), "agent", "writer", name="author")
    assert found.blocked and file in " ".join(message for _, message in errors(found))


def test_renaming_one_of_two_with_the_same_name_leaves_the_workflows(make):
    editor = make({"context/agents/also.prompt.md": "---\nname: writer\n---\nHi"})
    found = preview(editor, "agent", "writer", name="author")
    assert len(found.files) == 1 and not found.blocked


def test_trying_shared_text_offers_the_agents_that_use_it(make):
    found = preview(make(), "text", "shared/blog.context.md", body="About {{thing}}")
    assert [(t.name, t.variables) for t in found.tries] == [("checker", ["thing"])]

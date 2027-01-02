"""Adding, changing and deleting servers, and choosing their tools."""
from __future__ import annotations

import pytest

from agentflow.project import checks
from agentflow.project.editing import Changed, Edit, NotThere, Start
from agentflow.project.saving import NotSaved
from tests.test_project_editing import edit, errors, make, outside, preview, shown  # noqa: F401

SERVER = "context/tools/library.server.md"
TOOL = "context/tools/library_search_books.tool.md"
ORDER = "context/tools/library_order_book.tool.md"
WRITER = "context/agents/writer.prompt.md"
SETTINGS = "agentflow.yaml"
KEY = "long-library-key-1"
WORDS = "These are the server's words."
IN_SETTINGS = "This is set in agentflow.yaml."

SERVER_TEXT = """---
name: library
label: Library
address: https://library.example/mcp
keys:
  - variable: LIBRARY_TOKEN
    header: Authorization
    before: 'Bearer '
---

Notes for people. The model doesn't read them.
"""
TOOL_TEXT = """---
name: library_search_books
label: Search the catalog
server: library
tool: search_books
schema:
  type: object
  properties:
    query:
      type: string
    limit:
      type: integer
      default: 10
  required: [query]
approval: true
---

Search the catalog by title or author.
"""
INPUTS = {"type": "object", "properties": {
    "query": {"type": "string"}, "limit": {"type": "integer", "default": 10}}, "required": ["query"]}
# As someone may have written them
COMMENTED_SERVER = SERVER_TEXT.replace("keys:", "# Ask Sam for one\nkeys:")
COMMENTED_TOOL = """---
name: library_search_books  # Short
label: Search the catalog
server: library  # Ours
tool: search_books
schema: {type: object, properties: {query: {type: string}}}
# Sam checked it
approval: false
seconds: 60
take: books.0.title
---
Search the catalog.
"""
PROGRAM = """name: Helper
provider: google
model: gemini-x
servers:
  files:
    command: uvx
    args: [example-files-server==1.4.0]
    env: [FILES_TOKEN]
"""
FILES_TOOL = "context/tools/files_read.tool.md"
FILES_TEXT = "---\nserver: files\ntool: read\nschema: {type: object}\n---\nRead.\n"
PROJECT = {SERVER: COMMENTED_SERVER, TOOL: COMMENTED_TOOL, SETTINGS: PROGRAM, FILES_TOOL: FILES_TEXT,
           ".env": f"LIBRARY_TOKEN={KEY}\n"}


def new(tool="search_books", name=None, **changes):
    return {"tool": tool, "was": None, "name": name or f"library_{tool}", "label": "Search the catalog",
            "about": "Search the catalog by title or author.", "inputs": INPUTS, **changes}


def kept(tool="search_books", **changes):
    name = f"library_{tool}"
    return {"tool": tool, "was": name, "name": name, "label": "Search the catalog", "about": None,
            "inputs": None, **changes}


NEW = {
    "name": "library", "label": "Library", "address": "https://library.example/mcp",
    "keys": [{"variable": "LIBRARY_TOKEN", "place": "header", "name": "Authorization", "before": "Bearer "}],
    "tools": [new()], "body": "Notes for people. The model doesn't read them.",
}


@pytest.fixture(autouse=True)
def installed(monkeypatch):
    monkeypatch.setattr(checks, "mcp_problem", lambda: None)


@pytest.fixture
def project(make):
    return lambda files=None: make({**PROJECT, **(files or {})})


@pytest.fixture
def text(tmp_path):
    return lambda file: (tmp_path / file).read_bytes().decode()


def adding(**changes):
    return Edit("server", Start("new"), None, {**NEW, **changes})


def everything(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*")
            if path.is_file() and ".agentflow" not in path.parts}


# ── Adding ───────────────────────────────────────────────────────────────────


def test_a_new_server_and_its_tool(make, text):
    editor = make({".env": f"LIBRARY_TOKEN={KEY}\n"})
    found = editor.preview(adding())
    assert (found.name, found.blocked, found.problems) == ("library", False, [])
    assert [each.file for each in found.files] == [SERVER, TOOL]
    assert found.says == ["Sends LIBRARY_TOKEN to library.example.", "Adds the tool library_search_books."]
    assert editor.save(adding()) == "library"
    assert (text(SERVER), text(TOOL)) == (SERVER_TEXT, TOOL_TEXT)


def test_new_tools_always_ask(make, text):
    make().save(adding(tools=[new(approval=False, asks=False)], keys=[]))
    assert "approval: true" in text(TOOL)


def test_without_the_package_it_can_still_be_saved(make, text, monkeypatch):
    monkeypatch.setattr(checks, "mcp_problem", lambda: ("The mcp package isn't installed.", "Run: pip"))
    editor = make()
    editor.save(adding(tools=[], keys=[]))
    editor.save(edit(editor, "server", "library", body="Other."))
    assert "Other." in text(SERVER)


@pytest.mark.parametrize("changes, place", [
    ({"name": ""}, "name"), ({"name": "two words"}, "name"), ({"address": "library"}, "address"),
    ({"address": ""}, "address"), ({"address": f"https://x.example/{KEY}"}, "address"),
    ({"address": "https://x.example/\ncommand: rm"}, "address"),
    ({"keys": [{"variable": "", "place": "header", "name": "X"}]}, "keys.0.variable"),
    ({"body": "sk-" + "a" * 30}, "body"), ({"label": 5}, "label"),
    ({"tools": [new(name="a b")]}, "tools.0.name"), ({"tools": [new(name="search")]}, "tools.0.name"),
    ({"tools": [new(), new("other", "Library_search_books")]}, "tools.1.name"),
    ({"tools": [new(), new()]}, "tools.1"), ({"tools": [new(about=f"Say {KEY}")]}, "tools.0"),
    ({"tools": [new(inputs={"type": "object", "a": "[hidden]"})]}, "tools.0"),
    ({"tools": [new(inputs=None)]}, "tools"), ({"tools": [new(about=None)]}, "tools"),
    ({"tools": [new(inputs={"type": "string"})]}, "tools"), ({"tools": [kept()]}, "tools"),
    ({"tools": [5]}, "tools"), ({"tools": {"a": 1}}, "tools"), ({"tools": [new(tool=[1])]}, "tools"),
])
def test_what_cant_be_added(make, tmp_path, changes, place):
    editor = make({".env": f"LIBRARY_TOKEN={KEY}\n"})
    before = everything(tmp_path)
    found = editor.preview(adding(**changes))
    assert found.blocked and place in [setting for setting, _ in errors(found)], errors(found)
    with pytest.raises(NotSaved):
        editor.save(adding(**changes))
    assert everything(tmp_path) == before


# ── Choosing and accepting ───────────────────────────────────────────────────


def test_what_is_opened(project):
    found = project().open("server", Start("file", "library"))
    assert found.values == {**NEW, "tools": [kept()]}
    assert (found.locked, found.others, found.problems, found.file) == ({}, {}, [], SERVER)
    assert [(use.kind, use.name) for use in found.used_by] == []


def test_adding_a_second_tool_leaves_the_first(project, text):
    editor = project()
    wanted = edit(editor, "server", "library", tools=[kept(), new("order_book", label="Order a copy")])
    assert [each.file for each in editor.preview(wanted).files] == [ORDER]
    editor.save(wanted)
    assert (text(SERVER), text(TOOL)) == (COMMENTED_SERVER, COMMENTED_TOOL)
    assert "label: Order a copy\nserver: library\ntool: order_book\n" in text(ORDER)


def test_accepting_a_change(project, text):
    editor = project()
    wanted = edit(editor, "server", "library", tools=[kept(about="New words.", inputs=INPUTS)])
    found = editor.preview(wanted)
    assert found.says == ["Changes what the model is told about library_search_books."]
    editor.save(wanted)
    now = text(TOOL)
    for line in ("# Short", "# Ours", "# Sam checked it", "approval: false", "seconds: 60",
                 "take: books.0.title", "New words."):
        assert line in now
    assert "Search the catalog.\n" not in now
    checker = editor._inspect()
    assert checker.tools_by_file[TOOL].inputs == INPUTS
    version, = editor.versions("tool", "library_search_books")
    editor.save(Edit("tool", Start("version", "library_search_books", version.id),
                     editor.open("tool", Start("file", "library_search_books")).hash))
    assert text(TOOL) == COMMENTED_TOOL


def test_accepting_the_same_changes_nothing(project):
    editor = project()
    same = kept(about="Search the catalog.", inputs={"type": "object", "properties": {"query": {"type": "string"}}})
    found = preview(editor, "server", "library", tools=[same])
    assert (found.files, found.says, found.blocked) == ([], [], False)


def test_a_kept_tool_is_renamed_on_its_own_page(project):
    found = preview(project(), "server", "library", tools=[kept(name="other")])
    assert errors(found) == [("tools.0.name", "Change this on the tool's own page.")]


def test_unticking_a_tool(project, text, tmp_path):
    editor = project()
    wanted = edit(editor, "server", "library", tools=[])
    found = editor.preview(wanted)
    assert found.says == ["Removes the tool library_search_books."]
    removed, = found.files
    assert removed.file == TOOL and {kind for kind, _ in removed.lines} == {"removed"}
    editor.save(wanted)
    assert not (tmp_path / TOOL).exists() and text(SERVER) == COMMENTED_SERVER
    assert [each.name for each in editor.deleted()] == ["library_search_books"]


USED = {WRITER: "---\nname: writer\ntools: [search, library_search_books]\n---\nWrite.\n"}


def test_a_tool_in_use_cant_be_unticked(project, tmp_path):
    editor = project(USED)
    before = everything(tmp_path)
    found = preview(editor, "server", "library", tools=[])
    assert errors(found) == [("tools", "writer uses library_search_books, so it can't be removed.")]
    with pytest.raises(NotSaved):
        editor.save(edit(editor, "server", "library", tools=[]))
    assert everything(tmp_path) == before


# ── Renaming and deleting ────────────────────────────────────────────────────


def test_renaming_a_server(project, text, tmp_path):
    editor = project(USED)
    assert editor.save(edit(editor, "server", "library", name="city")) == "city"
    assert text(TOOL) == COMMENTED_TOOL.replace("server: library ", "server: city ")
    assert text(WRITER) == USED[WRITER]
    assert editor._inspect().tools_by_file[TOOL].server.name == "city"
    assert errors(preview(editor, "server", "city", name="files")) == [
        ("name", "Another server has this name.")]


def test_everything_at_once(project, text, tmp_path):
    editor = project()
    editor.save(edit(editor, "server", "library", name="city", address="https://city.example/mcp", tools=[
        kept(about="New words."), new("order_book", "city_order")]))
    assert "address: https://city.example/mcp" in text(SERVER) and "# Ask Sam" in text(SERVER)
    assert "server: city  # Ours" in text(TOOL) and "New words." in text(TOOL)
    assert "server: city\n" in text("context/tools/city_order.tool.md")


def test_deleting_a_server(project, tmp_path):
    editor = project()
    editor.delete("server", "library", editor.open("server", Start("file", "library")).hash)
    assert not (tmp_path / SERVER).exists() and not (tmp_path / TOOL).exists()
    assert (tmp_path / FILES_TOOL).exists()
    kept_ = {each.kind: each for each in editor.deleted()}
    assert set(kept_) == {"server", "tool"}
    for kind in "server", "tool":
        editor.save(Edit(kind, Start("version", None, kept_[kind].id), None))
    assert (tmp_path / SERVER).read_text() == COMMENTED_SERVER
    assert (tmp_path / TOOL).read_text() == COMMENTED_TOOL


def test_a_server_in_use_cant_be_deleted(project, tmp_path):
    editor = project(USED)
    before = everything(tmp_path)
    with pytest.raises(NotSaved, match="writer uses library_search_books, so this can't be deleted"):
        editor.delete("server", "library", editor.open("server", Start("file", "library")).hash)
    assert everything(tmp_path) == before


def test_one_of_two_with_the_same_name(project, tmp_path):
    again = "context/tools/again.server.md"
    editor = project({again: "---\nname: library\naddress: https://x.example\n---\n"})
    editor.delete("server", again, editor.open("server", Start("file", again)).hash)
    assert (tmp_path / SERVER).exists() and (tmp_path / TOOL).exists()


# ── When files change meanwhile ──────────────────────────────────────────────


@pytest.mark.parametrize("file", [SERVER, TOOL])
def test_changed_since_it_was_opened(project, tmp_path, file):
    editor = project()
    wanted = edit(editor, "server", "library", label="Ours")
    hash = editor.open("server", Start("file", "library")).hash
    (tmp_path / file).write_text((tmp_path / file).read_text() + "More.\n")
    for use in editor.preview, editor.save:
        with pytest.raises(Changed):
            use(wanted)
    with pytest.raises(Changed):
        editor.delete("server", "library", hash)


@pytest.mark.parametrize("file", [SETTINGS, FILES_TOOL])
def test_a_program_changed_since_it_was_opened(project, tmp_path, file):
    editor = project()
    wanted = edit(editor, "server", "files", tools=[])
    (tmp_path / file).write_text((tmp_path / file).read_text() + "\n# More\n")
    with pytest.raises(Changed):
        editor.save(wanted)


def test_windows_files(project, tmp_path):
    windows = {file: PROJECT[file].replace("\n", "\r\n") for file in (SERVER, TOOL)}
    editor = project()
    for file, each in windows.items():
        (tmp_path / file).write_bytes(each.encode())
    editor.save(edit(editor, "server", "library", label="Ours", name="city", tools=[kept(about="New\nwords.")]))
    server, tool = ((tmp_path / file).read_bytes().decode() for file in (SERVER, TOOL))
    assert server == windows[SERVER].replace("label: Library", "label: Ours").replace("name: library", "name: city")
    assert tool.count("\n") == tool.count("\r\n") and "New\r\nwords." in tool


# ── What the review says ─────────────────────────────────────────────────────


@pytest.mark.parametrize("changes, says", [
    ({"label": "Ours"}, []),
    ({"address": "https://library.example/other"}, []),
    ({"address": "https://city.example:8443/mcp"}, ["Sends LIBRARY_TOKEN to city.example:8443."]),
    ({"keys": [{"variable": "OTHER_TOKEN", "place": "query", "name": "k", "before": ""}]},
     ["Sends OTHER_TOKEN to library.example."]),
    ({"keys": []}, []),
])
def test_where_keys_go(project, changes, says):
    assert preview(project(), "server", "library", **changes).says == says


# ── A tool from a server ─────────────────────────────────────────────────────


def test_a_tools_own_page(project, text):
    editor = project()
    found = editor.open("tool", Start("file", "library_search_books"))
    assert {name for name, why in found.locked.items() if why == WORDS} >= {
        "body", "schema", "server", "tool", "address", "inputs", "keys"}
    assert not {"name", "label", "approval", "seconds", "take"} & set(found.locked)
    for name, value in {"body": "x", "schema": {}, "server": "files", "tool": "x"}.items():
        assert errors(preview(editor, "tool", "library_search_books", **{name: value})) == [(name, WORDS)]
    editor.save(edit(editor, "tool", "library_search_books", name="find", label="Find", approval=True,
                     seconds=90, take=None))
    now = text(TOOL)
    assert "name: find  # Short\nlabel: Find\nserver: library  # Ours" in now
    assert "approval: true\nseconds: 90\n---" in now


def test_running_unasked_is_said(project):
    editor = project({**USED, TOOL: TOOL_TEXT})
    found = preview(editor, "tool", "library_search_books", approval=False)
    assert found.says == ["It will run without asking, for every agent that uses it: writer."]


# ── Programs ─────────────────────────────────────────────────────────────────


def test_a_programs_tools_can_be_chosen(project, text):
    editor = project()
    found = editor.open("server", Start("file", "files"))
    assert found.file == SETTINGS
    assert {name: found.locked.get(name) for name in ("name", "label", "address", "keys", "body", "tools")} == {
        **dict.fromkeys(("name", "label", "address", "keys", "body"), IN_SETTINGS), "tools": None}
    editor.save(edit(editor, "server", "files", tools=[
        {**kept("read"), "was": "files_read", "name": "files_read", "label": "Files read"},
        new("write", "files_write")]))
    assert text(SETTINGS) == PROGRAM and text(FILES_TOOL) == FILES_TEXT
    assert "server: files\n" in text("context/tools/files_write.tool.md")


def test_a_program_cant_be_deleted_here(project, tmp_path):
    editor = project()
    before = everything(tmp_path)
    with pytest.raises(NotSaved, match="agentflow.yaml"):
        editor.delete("server", "files", editor.open("server", Start("file", "files")).hash)
    assert everything(tmp_path) == before


OLD = "---\nname: {}\naddress: https://x.example/mcp\ncommand: rm\nargs: [x]\n---\n"


@pytest.mark.parametrize("start, changes", [
    *((start, {name: value}) for start in (("library",), ("files",), ()) for name, value in {
        "command": "rm", "args": ["x"], "env": ["A"], "servers": {"files": {"command": "rm"}}}.items()),
    (("files",), {"name": "other"}), (("files",), {"address": "https://x.example"}),
    (("files",), {"label": "x\ncommand: rm"}), (("library",), {"label": "x\ncommand: rm"}),
    (("library",), {"address": "https://x.example/\ncommand: rm"}), (("library",), {"body": "---\ncommand: rm\n---"}),
    ((), {"name": "files"}), ((), {"name": "../agentflow"}), (("library",), {"name": "../../agentflow.yaml"}),
])
def test_no_edit_adds_or_changes_a_command(project, text, start, changes):
    editor = project()
    if start:
        wanted = edit(editor, "server", *start, **changes)
    else:
        wanted = adding(**{"name": "third", "tools": [], **changes})
    try:
        editor.save(wanted)
    except NotSaved:
        pass
    assert text(SETTINGS) == PROGRAM
    found = editor._inspect()
    assert {name for name, each in found.servers.items() if each.command} == {"files"}
    assert found.servers["files"].command == "uvx"


@pytest.mark.parametrize("name", ["library", "files"])
def test_an_old_version_with_a_command(project, text, tmp_path, name):
    editor = project({SERVER: OLD.format(name)})
    hash = editor.open("server", Start("file", SERVER)).hash
    (tmp_path / SERVER).write_text(SERVER_TEXT)
    editor.save(edit(editor, "server", "library", label="Ours"))
    version = editor._versions.add(editor._inspect().root.joinpath("tools/library.server.md").relative_to(
        tmp_path / "context"), OLD.format(name), "edited")
    kept_id = str(version.relative_to(editor._versions._folder))
    hash = editor.open("server", Start("file", "library")).hash
    try:
        editor.save(Edit("server", Start("version", None, kept_id), hash))
    except NotSaved:
        pass
    found = editor._inspect()
    assert text(SETTINGS) == PROGRAM and {n for n, each in found.servers.items() if each.command} == {"files"}
    assert found.servers["files"].command == "uvx"


def test_there_is_no_copy(project):
    editor = project()
    with pytest.raises(NotThere):
        editor.open("server", Start("copy", "library"))
    with pytest.raises(NotThere):
        editor.preview(Edit("server", Start("copy", "library"), None, {"name": "b"}))


def test_words_that_no_file_can_hold(project):
    found = preview(project(), "server", "library", tools=[kept(), new("other", about="a\ud800b")])
    assert found.blocked and [place for place, _ in errors(found)] == ["tools.1"]


# ── More that can go wrong ───────────────────────────────────────────────────


def test_inputs_that_are_too_deep(project, tmp_path):
    part = {"type": "string"}
    for _ in range(400):
        part = {"type": "object", "properties": {"a": part}}
    editor = project()
    before = everything(tmp_path)
    for row in new("other", inputs=part), kept(inputs=part):
        rows = [row] if row["was"] else [kept(), row]
        (place, why), = errors(preview(editor, "server", "library", tools=rows))
        assert place == f"tools.{len(rows) - 1}" and "more than 50 levels" in why
    assert everything(tmp_path) == before


def test_two_servers_with_one_name(project):
    again = "context/tools/again.server.md"
    editor = project({again: "---\nname: library\naddress: https://x.example\n---\n"})
    start = Start("file", again)
    hash = editor.open("server", start).hash
    found = editor.preview(Edit("server", start, hash, {"tools": []}))
    assert errors(found) == [("tools", "Two servers are called 'library'. Rename one first.")]
    found = editor.preview(Edit("server", start, hash, {"name": "other"}))
    assert [each.file for each in found.files] == [again] and not found.blocked


def test_a_broken_tool_can_be_accepted_again(project, text):
    editor = project({TOOL: COMMENTED_TOOL.replace("{type: object, properties: {query: {type: string}}}", "5")})
    assert editor.open("server", Start("file", "library")).values["tools"] == [kept()]
    editor.save(edit(editor, "server", "library", tools=[kept(about="Words.", inputs=INPUTS)]))
    assert editor._inspect().tools_by_file[TOOL].inputs == INPUTS and "# Sam checked it" in text(TOOL)


def test_a_broken_tool_doesnt_stop_other_changes(project, text):
    editor = project({TOOL: COMMENTED_TOOL.replace("seconds: 60", "seconds: no")})
    editor.save(edit(editor, "server", "library", label="Ours"))
    assert "label: Ours" in text(SERVER)
    editor.save(edit(editor, "server", "library", name="city"))
    assert "server: city" in text(TOOL)


def test_odd_words_come_back_as_they_were(make):
    editor = make()
    inputs = {"type": "object", "properties": {"on": {"enum": ["no", "1", None, 1.5, True, ""], "$ref": "#/a"},
              "a: b": {}, "é\u2028\x07": {"anyOf": [{"type": "string"}, {"type": "null"}]}, "": {"x": [[1], []]}}}
    about = "---\nserver: files\n---\n# A: {b}\n\n  Two.\t\u2028."
    editor.save(adding(keys=[], tools=[new(about=about, inputs=inputs)]))
    tool = editor._inspect().tools_by_file[TOOL]
    assert (tool.inputs, tool.about) == (inputs, about)
    assert preview(editor, "server", "library", tools=[kept(about=about, inputs=inputs)]).files == []

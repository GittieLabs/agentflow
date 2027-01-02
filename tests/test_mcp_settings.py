"""An MCP server's settings, and those of a tool chosen from it."""
from __future__ import annotations

import copy
import importlib.util

import pytest
import yaml
from pydantic import ValidationError

from agentflow.project.settings import load_settings, value_problem
from agentflow.tools.mcp_server import (
    McpServer,
    ServerInputs,
    is_same,
    is_server_tool,
    package_problem,
    read_server,
    read_server_tool,
    secrets_of,
    server_problems,
)

LIBRARY = {
    "name": "library", "label": "Library", "address": "https://library.example/mcp",
    "keys": [{"variable": "LIBRARY_TOKEN", "header": "Authorization", "before": "Bearer "}],
}
INPUTS = {
    "type": "object",
    "properties": {"query": {"type": "string"}, "limit": {"type": "integer", "default": 10}},
    "required": ["query"],
}
SEARCH = {
    "name": "library_search_books", "label": "Search the catalog", "server": "library",
    "tool": "search_books", "schema": INPUTS, "approval": True,
}
ABOUT = "Search the catalog by title or author."
TOKEN = "ghp_" + "a1B2" * 9
ONLY_IN_YAML = (
    "A program can only be set in agentflow.yaml.", "Ask someone who can edit that file.")


def changed(settings, changes):
    return {name: value for name, value in {**copy.deepcopy(settings), **changes}.items()
            if value is not ...}


def server(notes="", **changes):
    return read_server("library", changed(LIBRARY, changes), notes)


def tool(about=ABOUT, **changes):
    return read_server_tool(
        "library_search_books", changed(SEARCH, changes), about, {"library": server()})


def mistakes(read, *args, **changes):
    with pytest.raises(ValidationError) as caught:
        read(*args, **changes)
    return [
        (".".join(map(str, error["loc"])), *value_problem(error)) for error in caught.value.errors()
    ]


# ── A server ─────────────────────────────────────────────────────────────────


def test_the_example_server():
    library = server("For people.")
    assert (library.name, library.label, library.address, library.notes) == (
        "library", "Library", "https://library.example/mcp", "For people.")
    assert (library.keys[0].header, library.keys[0].before) == ("Authorization", "Bearer ")
    assert library.variables == ("LIBRARY_TOKEN",)
    assert library.place == "https://library.example/mcp"
    assert library.command is None


def test_a_server_needs_only_an_address():
    library = read_server("my_library", {"address": "http://127.0.0.1:8000/mcp"}, "")
    assert (library.name, library.label, library.keys) == ("my_library", "My library", ())


@pytest.mark.parametrize("name, value", [
    ("command", "uvx"), ("args", ["x"]), ("env", ["A"])])
def test_a_file_cant_have_a_program(name, value):
    assert mistakes(server, **{name: value}) == [(name, *ONLY_IN_YAML)]
    assert mistakes(server, **{name: value, "address": ...})[0] == (name, *ONLY_IN_YAML)


@pytest.mark.parametrize("address, message", [
    (..., "This setting is required."),
    ("library.example/mcp", "This isn't a web address."),
    ("https://{name}.example/mcp", "The address has a { or } in it."),
    ("https://library.example/{name}", "The address has a { or } in it."),
    ("https://library.example/mcp#top", "The address has a # in it."),
    ("https://me:word@library.example/mcp", "The address has a user name or password in it."),
    ("https://library.example/mcp?token=abcdefgh1", "The address has something that looks like a key in it."),
    (f"https://library.example/mcp?x={TOKEN}", "The address has something that looks like a key in it."),
    (f"https://library.example/{TOKEN}/mcp", "This looks like a key."),
])
def test_addresses_that_cant_be_used(address, message):
    (place, said, fix), = mistakes(server, address=address)
    assert (place, said) == ("address", message)
    assert TOKEN not in said + fix


def test_an_address_can_have_settings_after_it():
    """Some servers choose a project, or which tools to offer, this way."""
    assert server(address="https://library.example/mcp?project=a1&read_only=true").address.endswith("true")


def test_keys_in_what_people_write_about_a_server():
    assert mistakes(server, f"Use {TOKEN}")[0][:2] == (
        "", "These notes have something that looks like a key in them.")
    assert mistakes(server, label=TOKEN)[0][0] == "label"


def test_unknown_settings():
    assert mistakes(server, adress="x") == [
        ("adress", "There is no setting 'adress'.", "Did you mean 'address'?")]


# ── A tool ───────────────────────────────────────────────────────────────────


def test_the_example_tool():
    search = tool(f"{ABOUT}\n")
    assert (search.name, search.label, search.about, search.tool) == (
        "library_search_books", "Search the catalog", ABOUT, "search_books")
    assert search.inputs == INPUTS and isinstance(search.inputs, ServerInputs)
    assert (search.approval, search.seconds, search.take) == (True, 30, None)
    assert search.server.name == "library" and search.keys == search.server.keys
    assert search.calls == "search_books at https://library.example/mcp"


def test_a_tool_of_a_program():
    files = McpServer("files", "Files", command="uvx")
    assert files.place == "a program on this computer"
    search = read_server_tool("files_read", {**SEARCH, "server": "files"}, ABOUT, {"files": files})
    assert search.calls == "search_books in a program on this computer (files)"


def test_what_a_tool_must_have():
    required = ("This setting is required.", "Add it.")
    assert mistakes(tool, tool=..., schema=...) == [("tool", *required), ("schema", *required)]
    assert mistakes(tool, schema=[])[0][:2] == ("schema", "This has to describe the inputs.")
    assert mistakes(tool, schema={"type": "string"})[0][:2] == ("schema", "This has to describe the inputs.")
    assert tool("").about == ""  # Nobody here can write what a server left out
    assert mistakes(tool, tool=3)[0] == ("tool", "This isn't text.", "Put quotes around it.")
    assert mistakes(tool, method="GET")[0][:2] == ("method", "There is no setting 'method'.")


def test_a_server_that_doesnt_exist():
    assert mistakes(tool, server="libary") == [
        ("server", "There is no server 'libary'.", "Did you mean 'library'?")]


def test_asking_is_the_default():
    assert tool(approval=...).approval is True
    assert tool(approval=False).approval is False
    assert mistakes(tool, approval="no")[0][0] == "approval"
    assert mistakes(tool, seconds=301)[0][0] == "seconds"


def test_made_up_keys_in_a_servers_words_are_fine():
    """People can't reword them."""
    words = "Needs a token such as sk-1234567890abcdef."
    assert tool(words).about == words


@pytest.mark.parametrize("settings, is_one", [
    (SEARCH, True), ({"tool": "a"}, True), ({"schema": {}}, True), ({}, False),
    ({"address": "https://a.example"}, False), ({"server": "a", "method": "GET"}, True),
])
def test_telling_the_two_kinds_apart(settings, is_one):
    assert is_server_tool(settings) is is_one


# ── Comparing ────────────────────────────────────────────────────────────────


def test_what_counts_as_the_same():
    said = tool("a\nb")
    assert is_same(said, "a\r\nb  \n", INPUTS)
    assert is_same(said, " a\nb", dict(reversed(INPUTS.items())))
    with_break = {**INPUTS, "description": "one\r\ntwo"}
    assert is_same(tool("a", schema={**INPUTS, "description": "one\ntwo"}), "a", with_break)


@pytest.mark.parametrize("about, inputs", [
    ("a\nB", INPUTS),
    ("a\nb", {**INPUTS, "properties": {**INPUTS["properties"], "new": {}}}),
    ("a\nb", {**INPUTS, "required": ["query", "limit"]}),
    ("a\nb", {**INPUTS, "properties": {**INPUTS["properties"], "limit": {"type": "integer", "default": True}}}),
    ("a\nb", None),
])
def test_what_counts_as_different(about, inputs):
    assert not is_same(tool("a\nb"), about, inputs)


def test_true_is_not_one():
    one = {"type": "object", "properties": {"a": {"default": 1}}}
    assert not is_same(tool(schema=one), ABOUT, {"type": "object", "properties": {"a": {"default": True}}})


# ── Keys and the package ─────────────────────────────────────────────────────


def test_keys_that_arent_set():
    assert server_problems(server(), {}) == [
        ("keys.0.variable", "LIBRARY_TOKEN isn't set.", "Add it to .env, then restart.")]
    assert server_problems(server(), {"LIBRARY_TOKEN": "long-enough"}) == []
    files = McpServer("files", "Files", command="uvx", env=("FILES_TOKEN", "LEVEL"))
    assert server_problems(files, {"LEVEL": "low"}) == [
        ("env.0", "FILES_TOKEN isn't set.", "Add it to .env, then restart.")]


def test_what_is_hidden():
    assert secrets_of(server(), {"LIBRARY_TOKEN": "plainword"}) == ["plainword"]
    files = McpServer("files", "Files", command="uvx", env=("A", "B", "C", "D", "MY_PASSWORD", "E"))
    assert secrets_of(files, {
        "A": "/project/documents", "B": "production", "C": "8080", "D": "Zx81kq02mm",
        "MY_PASSWORD": "correcthorse", "E": "postgres://me:word@place/db",
    }) == ["Zx81kq02mm", "correcthorse", "postgres://me:word@place/db"]


def test_when_the_package_is_missing(monkeypatch):
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    assert package_problem() == (
        "The mcp package isn't installed.", "Run: pip install 'gittielabs-agentflow[mcp]'")


# ── Programs, in agentflow.yaml ──────────────────────────────────────────────

FILES = {"command": "uvx", "args": ["example-files-server==1.4.0", "./documents"], "env": ["FILES_TOKEN"]}


def settings(tmp_path, servers):
    (tmp_path / "agentflow.yaml").write_text(yaml.safe_dump({"name": "A", "servers": servers}))
    found, problems = load_settings(tmp_path)
    return found, [(p.setting, p.message, p.fix) for p in problems]


def test_a_program(tmp_path):
    found, problems = settings(tmp_path, {"files": FILES})
    assert problems == []
    assert found.servers["files"].model_dump() == FILES
    assert settings(tmp_path, {"files": {"command": "a"}})[0].servers["files"].args == []


@pytest.mark.parametrize("change, place, message", [
    ({"command": ""}, "command", "This is empty."),
    ({"command": ...}, "command", "This setting is required."),
    ({"command": 3}, "command", "This isn't text."),
    ({"args": [3]}, "args", "This isn't text."),
    ({"args": "--all"}, "args", "This isn't a list."),
    ({"args": ["a\0b"]}, "args", "This has a character that can't be used."),
    ({"args": ["--token", TOKEN]}, "args", "This looks like a key."),
    ({"args": ["--token", "abcdefgh1"]}, "args", "This looks like a key."),
    ({"args": ["--api-key=abcdefgh1"]}, "args", "This looks like a key."),
    ({"command": TOKEN}, "command", "This looks like a key."),
    ({"env": ["FILES_TOKEN=abcdefgh1"]}, "env",
     "It must be a variable's name, such as FILES_TOKEN, and not its value."),
    ({"env": {"FILES_TOKEN": "abcdefgh1"}}, "env", "This isn't a list."),
])
def test_mistakes_in_a_program(tmp_path, change, place, message):
    found, ((setting, said, fix),) = settings(tmp_path, {"files": changed(FILES, change)})
    assert found is None
    assert (setting, said) == (f"servers.files.{place}", message)
    assert TOKEN not in said + fix and "abcdefgh1" not in said + fix


def test_arguments_that_arent_keys(tmp_path):
    args = ["--token-file", "/run/secrets/a", "--auth", "none", "--token", "--all", "-y", "@scope/files@1.2.3"]
    assert settings(tmp_path, {"files": {**FILES, "args": args}})[1] == []


def test_other_mistakes_in_programs(tmp_path):
    assert settings(tmp_path, {"my files": FILES})[1][0][0] == "servers.my files"
    assert settings(tmp_path, {"files": {**FILES, "comand": "a"}})[1][0][1:] == (
        "There is no setting called 'comand'.", "Did you mean 'command'?")
    (setting, said, fix), = settings(tmp_path, {"files": {**FILES, "token": TOKEN}})[1]
    assert (said, fix) == (
        "Keys don't belong in this file.", "Put the key in .env, and its variable's name here under env.")

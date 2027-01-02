"""An MCP server, and the tools chosen from it: what their settings mean, and what is wrong with them.

Nothing here connects to a server or needs the ``mcp`` package. See ``_connect.py`` for that.
"""
from __future__ import annotations

import difflib
import importlib.util
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl

import httpx
from pydantic import ValidationError

from agentflow.results import joined
from agentflow.tools.web_service import (
    KEY_STARTS,
    LOOKS_LIKE_A_KEY,
    NO_ADDRESS,
    NOT_TEXT,
    REQUIRED,
    SHORTEST_KEY,
    FileReader,
    Key,
    Taken,
    key_problem,
    looks_like_a_key,
    split_address,
)

SERVER_SETTINGS = ("name", "label", "address", "keys")
SERVER_TOOL_SETTINGS = (
    "name", "label", "server", "tool", "schema", "take", "approval", "seconds",
)
PROGRAM_SETTINGS = ("command", "args", "env")
NOT_INSTALLED = "The mcp package isn't installed."
KEY_IN_NOTES = "These notes have something that looks like a key in them."

# What a program is given that is no secret, such as a folder, a number or a word
_PLAIN = re.compile(r"[A-Za-z]+|[\d.,:-]+|(~|\.{0,2})/[^@:]*|[A-Za-z]:\\[^@]*")


class ServerInputs(dict[str, Any]):
    """A tool's inputs as JSON Schema, in the server's own words.

    Providers can accept less of it than a server may send, and tell by this type.
    """


@dataclass(frozen=True)
class McpServer:
    """A server at an address, or a program on this computer."""

    name: str
    label: str
    address: str | None = None  # None for a program
    keys: tuple[Key, ...] = ()
    command: str | None = None
    args: tuple[str, ...] = ()
    env: tuple[str, ...] = ()  # Names of the variables that a program is given
    notes: str = ""

    @property
    def place(self) -> str:
        """What a person is told about where it is."""
        return self.address or "a program on this computer"

    @property
    def service(self) -> str:
        """Where its keys go, as a browser would ask for it."""
        return httpx.URL(self.address).netloc.decode() if self.address else ""

    @property
    def variables(self) -> tuple[str, ...]:
        return self.env if self.address is None else tuple(key.variable for key in self.keys)


@dataclass(frozen=True)
class ServerTool:
    """A tool that someone chose from a server, as they accepted it."""

    name: str
    label: str
    about: str
    server: McpServer
    tool: str  # What the server calls it
    inputs: ServerInputs
    take: str | dict[str, Taken] | None = None  # None for the whole answer
    approval: bool = True
    seconds: float = 30

    @property
    def calls(self) -> str:
        """What a person is told that it uses."""
        if self.server.address is None:
            return f"{self.tool} in {self.server.place} ({self.server.name})"
        return f"{self.tool} at {self.server.place}"

    @property
    def keys(self) -> tuple[Key, ...]:
        return self.server.keys


# ── Reading ──────────────────────────────────────────────────────────────────


def read_server(name: str, settings: Mapping[str, Any], notes: str) -> McpServer:
    """Read the settings of a server that has an address.

    Args:
        name: What it's called if the settings don't say.
        notes: The text below the settings.

    Raises:
        ValidationError: with every mistake, and where it is.
    """
    reader = FileReader(settings)
    for setting in PROGRAM_SETTINGS:  # Anyone who can edit this file could otherwise run anything
        if setting in settings:
            reader.add((setting,), (
                "A program can only be set in agentflow.yaml.", "Ask someone who can edit that file."))
    reader.check_names(
        {name: value for name, value in settings.items() if name not in PROGRAM_SETTINGS},
        SERVER_SETTINGS, ())
    name, label = reader.naming(name)
    address = settings.get("address")
    if address is None:
        reader.add(("address",), REQUIRED)
    elif not isinstance(address, str):
        reader.add(("address",), NOT_TEXT)
    elif problem := address_problem(address.strip()):
        reader.add(("address",), problem)
    keys = reader.keys()
    for at, key in enumerate(keys):
        if [(key.header or "").lower(), key.query] in [
            [(each.header or "").lower(), each.query] for each in keys[:at]
        ]:
            reader.add(("keys", str(at)), (f"`{key.header or key.query}` is sent twice.", "Remove one."))
    reader.check_written("label")
    if KEY_STARTS.search(notes):
        reader.add((), (KEY_IN_NOTES, LOOKS_LIKE_A_KEY[1]))
    if reader.mistakes.found:
        raise ValidationError.from_exception_data("server", reader.mistakes.found)
    return McpServer(name, label, str(address).strip(), tuple(keys), notes=notes.strip())


def address_problem(address: str) -> tuple[str, str] | None:
    """Say why a server's address can't be used."""
    start, rest = split_address(address)
    path, _, query = rest.partition("?")
    if not start.lower().startswith(("http://", "https://")):
        return NO_ADDRESS
    if "@" in start:
        return ("The address has a user name or password in it.",
                "Name the key under keys, and put it in .env.")
    if "#" in rest:
        return "The address has a # in it.", "Remove it, and what comes after it."
    if re.search("[{}]", address):
        return "The address has a { or } in it.", "Write the whole address."
    if KEY_STARTS.search(path.replace("/", " ")):
        return LOOKS_LIKE_A_KEY
    if any(looks_like_a_key(*each) for each in parse_qsl(query, keep_blank_values=True)):
        return ("The address has something that looks like a key in it.",
                "Remove it, and name its variable under keys, with query.")
    try:
        return None if httpx.URL(address).host else NO_ADDRESS
    except (httpx.InvalidURL, ValueError):
        return NO_ADDRESS


def is_server_tool(settings: Mapping[str, Any]) -> bool:
    """Whether a tool's file is about a tool from a server, rather than a web service."""
    return "server" in settings or "schema" in settings or (
        "tool" in settings and "address" not in settings)


def read_server_tool(
    name: str, settings: Mapping[str, Any], about: str, servers: Mapping[str, McpServer]
) -> ServerTool:
    """Read the settings of a tool that was chosen from a server.

    What the server wrote isn't searched for what only looks like a key, as documentation
    often has made-up ones and people can't reword it.

    Raises:
        ValidationError: with every mistake, and where it is.
    """
    reader = FileReader(settings)
    reader.check_names(settings, SERVER_TOOL_SETTINGS, ())
    name, label = reader.naming(name)
    for setting in ("server", "tool", "schema"):
        if settings.get(setting) is None:
            reader.add((setting,), REQUIRED)
    server = servers.get(reader.text("server", settings.get("server")))
    if server is None and isinstance(settings.get("server"), str):
        match = difflib.get_close_matches(settings["server"], servers, n=1)
        reader.add(("server",), (
            f"There is no server '{settings['server']}'.",
            f"Did you mean '{match[0]}'?" if match
            else f"Use {joined(sorted(servers), 'or')}." if servers else "Add the server first."))
    tool = reader.text("tool", settings.get("tool"))
    inputs = settings.get("schema")
    if inputs is not None and not can_be_inputs(inputs):
        reader.add(("schema",), (
            "This has to describe the inputs.", "Look at the server's tools again, and accept this one."))
    take, approval, seconds = reader.take(), reader.approval(), reader.seconds()
    reader.check_written("label", "take")
    if reader.mistakes.found or server is None:
        raise ValidationError.from_exception_data("tool", reader.mistakes.found)
    return ServerTool(
        name, label, about.strip(), server, tool, ServerInputs(inputs or {}), take, approval, seconds)


def can_be_inputs(inputs: Any) -> bool:
    return isinstance(inputs, Mapping) and inputs.get("type") == "object"


# ── Comparing ────────────────────────────────────────────────────────────────


def is_same(tool: ServerTool, about: str, inputs: Any) -> bool:
    """Whether a server still says what a person accepted.

    Files don't keep white space at the ends of a description, or line breaks from Windows.
    """
    return _as_kept(tool.about).strip() == _as_kept(about).strip() and _in_order(
        tool.inputs) == _in_order(inputs)


def _as_kept(value: Any) -> Any:
    if isinstance(value, str):
        return value.replace("\r\n", "\n")
    if isinstance(value, Mapping):
        return {_as_kept(name): _as_kept(each) for name, each in value.items()}
    return [_as_kept(each) for each in value] if isinstance(value, list) else value


def _in_order(inputs: Any) -> str:
    return json.dumps(_as_kept(inputs), sort_keys=True, default=str)


# ── Keys and the package ─────────────────────────────────────────────────────


def server_problems(server: McpServer, env: Mapping[str, str]) -> list[tuple[str, str, str]]:
    """Say which variables can't be used: the setting, what is wrong, and what to do."""
    found = [
        (f"keys.{at}.variable", *problem) for at, key in enumerate(server.keys)
        if (problem := key_problem(key, env.get(key.variable)))
    ]
    return found + [
        (f"env.{at}", f"{name} isn't set.", "Add it to .env, then restart.")
        for at, name in enumerate(server.env) if not env.get(name)
    ]


def secrets_of(server: McpServer, env: Mapping[str, str]) -> list[str]:
    """Return the values to hide in what a server says.

    Every key is one. A program can also be given a folder or a number, and hiding those would
    blank out ordinary text.
    """
    if server.address is not None:
        return [value for name in server.variables if (value := env.get(name))]
    return [
        value for name in server.env
        if len(value := env.get(name, "")) >= SHORTEST_KEY
        and (looks_like_a_key(name, value) or not _PLAIN.fullmatch(value))
    ]


def key_in_arguments(args: Iterable[str]) -> bool:
    """Whether something that looks like a key is in what a program is started with."""
    before = ""
    for each in args:
        name, has_value, value = each.partition("=")
        if not has_value:
            name, value = before, each
        before = each if each.startswith("-") and not has_value else ""
        if KEY_STARTS.search(each):
            return True
        if name.startswith("-") and len(value) >= SHORTEST_KEY and not value.startswith("-") and (
            looks_like_a_key(name, value)
        ):
            return True
    return False


def package_problem() -> tuple[str, str] | None:
    """Say so if the package that speaks to servers isn't installed."""
    if importlib.util.find_spec("mcp") is None:
        return NOT_INSTALLED, "Run: pip install 'gittielabs-agentflow[mcp]'"
    return None

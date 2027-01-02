"""The tools chosen from a server, as rows of its form, and the files that they lead to."""
from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agentflow.project.checks import ProjectChecker
from agentflow.project.runs import HIDDEN
from agentflow.project.saving import FileChange
from agentflow.project.settings_text import CantEdit, change, change_blocks, new_file
from agentflow.results import name_problem
from agentflow.tools.mcp_server import ServerTool, can_be_inputs, is_same

SERVER_FIELDS = ("name", "label", "address", "keys", "tools", "body")
NOT_READ = "This change couldn't be read."
MOST_LEVELS = 50  # Far more than people can follow, and few enough to be written and read again
_OWN_PAGE = "Change this on the tool's own page."
_HAS_A_KEY = "The server's words have one of the project's API keys in them, so this can't be used."

_TOO_DEEP = f"Its inputs have more than {MOST_LEVELS} levels inside each other, so it can't be used."

Row = Mapping[str, Any]


@dataclass(frozen=True)
class Chosen:
    """The file of a tool that was chosen from a server."""

    path: Path
    file: str
    text: str
    name: str
    label: str
    tool: str  # What the server calls it
    now: ServerTool | None  # None if its file has a mistake


def chosen_from(found: ProjectChecker, server: str, read: Callable[[Path], str]) -> list[Chosen]:
    """Return the tools that were chosen from a server, also those with mistakes."""
    chosen = []
    for name, files in found.tool_files.items():
        for file in files:
            if found.server_of.get(file) == server:
                tool = found.tools_by_file[file]
                chosen.append(Chosen(
                    found.paths[file], file, read(found.paths[file]), name, found.labels[file],
                    found.called_there[file], tool if isinstance(tool, ServerTool) else None))
    return chosen


def row_of(tool: Chosen) -> dict[str, Any]:
    """Return a tool's row. Without words or inputs, those that were accepted stay."""
    return {"tool": tool.tool, "was": tool.name, "name": tool.name, "label": tool.label,
            "about": None, "inputs": None}


def can_read_rows(rows: Any, chosen: list[Chosen]) -> bool:
    """Whether some rows from the page are ones that it could have made."""
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return False
    known = {tool.name: tool.tool for tool in chosen}
    old = [row["was"] for row in rows if isinstance(row.get("was"), str)]
    return len(set(old)) == len(old) and all(
        all(isinstance(row.get(name), str) for name in ("tool", "name", "label"))
        and isinstance(row.get("about"), (str, type(None)))
        and (row.get("inputs") is None or can_be_inputs(row["inputs"]))
        and (known.get(row["was"]) == row["tool"] if isinstance(row.get("was"), str)
             else row.get("was") is None and row["tool"] and None not in (
                 row.get("about"), row.get("inputs")))
        for row in rows
    )


def wrong_tools(
    rows: list[Row], chosen: list[Chosen], taken: set[str], not_allowed: Callable[[Any], str | None]
) -> Iterator[tuple[str, str]]:
    """Yield what stops some rows from being saved, and where it is.

    Args:
        taken: The names of all the project's tools, in lower case.
    """
    labels = {tool.name: tool.label for tool in chosen}
    names, tools = set(taken), {row["tool"] for row in rows if row.get("was")}
    for number, row in enumerate(rows):
        if _is_deep(row.get("inputs")):
            yield str(number), _TOO_DEEP
            continue
        if not _is_plain(row):
            yield str(number), "The server's words can't be written to a file, so this can't be used."
            continue
        if _has_a_key(row, not_allowed):
            yield str(number), _HAS_A_KEY
        if was := row.get("was"):
            if row["name"] != was:
                yield f"{number}.name", _OWN_PAGE
            if row["label"] != labels[was]:
                yield f"{number}.label", _OWN_PAGE
            continue
        name = row["name"]
        if problem := name_problem(name, of_part=True) if name else ("Give it a name.",):
            yield f"{number}.name", " ".join(problem)
        elif name.lower() in names:
            yield f"{number}.name", "Another tool has this name."
        names.add(name.lower())
        if row["tool"] in tools:
            yield str(number), "This is chosen twice."
        tools.add(row["tool"])
        if why := not_allowed(name) or not_allowed(row["label"]):
            yield f"{number}.label" if not not_allowed(name) else f"{number}.name", why


def _is_plain(row: Row) -> bool:
    try:
        json.dumps(row, default=str, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:  # Half of a character, which JSON allows
        return False
    return True


def _is_deep(value: Any) -> bool:
    level = [value]
    for _ in range(MOST_LEVELS + 1):
        level = [inside for each in level if isinstance(each, (dict, list))
                 for inside in (each.values() if isinstance(each, dict) else each)]
    return bool(level)


def _has_a_key(row: Row, not_allowed: Callable[[Any], str | None]) -> bool:
    words = [row.get("about"), row.get("inputs"), row["tool"]]
    return bool(not_allowed(words)) or HIDDEN in json.dumps(words, default=str, ensure_ascii=False)


def removed_from(chosen: list[Chosen], rows: list[Row] | None) -> list[Chosen]:
    """Return the tools that have no row any more."""
    kept = {row.get("was") for row in rows or ()}
    return [] if rows is None else [tool for tool in chosen if tool.name not in kept]


def kept_changes(
    chosen: list[Chosen], rows: list[Row] | None, server: str, renamed: bool
) -> Iterator[tuple[int | None, FileChange | CantEdit]]:
    """Yield each change to a tool that stays, or why it can't be made, with the number of its row."""
    numbers = {row.get("was"): number for number, row in enumerate(rows or ())}
    for tool in chosen:
        number = numbers.get(tool.name)
        if rows is not None and number is None:
            continue
        row = rows[number] if rows is not None and number is not None else {}
        try:
            text = _accepted(tool, row)
            text = change(text, {("server",): server}) if renamed else text
        except CantEdit as exc:
            yield number, exc
        else:
            if text != tool.text:
                yield number, FileChange(tool.path, tool.text, text, why="edited")


def _accepted(tool: Chosen, row: Row) -> str:
    """Return a tool's text with the server's new words and inputs, if they were accepted."""
    about, inputs = row.get("about"), row.get("inputs")
    if about is None and inputs is None:
        return tool.text
    if tool.now and is_same(tool.now, tool.now.about if about is None else about,
                            tool.now.inputs if inputs is None else inputs):
        return tool.text
    text = change(tool.text, {}, about)
    if inputs is None:
        return text
    try:
        return change_blocks(text, {"schema": inputs})
    except CantEdit:  # The way that it's written can't be kept
        return change(text, {("schema",): inputs})


def new_tool(row: Row, server: str) -> str:
    """Return the file of a tool that someone chose. It asks before each use.

    Raises:
        CantEdit: if it can't be written.
    """
    settings = {
        "name": row["name"], "label": row["label"], "server": server, "tool": row["tool"],
        "schema": row["inputs"], "approval": True,
    }
    return ended(new_file(
        {name: value for name, value in settings.items() if value != ""}, row["about"], spread=True))


def ended(text: str) -> str:
    """Return a new file's text without empty lines at its end."""
    return text.rstrip("\n") + "\n"

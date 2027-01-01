"""Changing one setting in a config file, and leaving every other character alone.

The settings are the lines between ``---`` marks at the top of a file. Writing
them all again would lose comments and layout, so only the text of a changed
setting is replaced. The result is then read back, and refused if anything else
changed.
"""
from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from typing import Any

import yaml

from agentflow.config.parser import parse_prompt_string

SettingPath = tuple[str | int, ...]  # Such as ("tools",) or ("context_files", 0)

REMOVE: Any = object()
_MARKS = re.compile(r"\A(\s*-{3,}[ \t]*\r?\n)(.*?)(^-{3,}[ \t]*(?:\r?\n|\Z))", re.S | re.M)
_BY_HAND = "Edit this file by hand."


class CantEdit(Exception):
    """A file can't be changed safely. The message is for a person."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"{reason} {_BY_HAND}")


def read_settings(text: str) -> tuple[dict[str, Any], str]:
    """Return a file's settings, and the text below them.

    Raises:
        CantEdit: if the settings can't be read.
    """
    _, block, _, _ = _split(text)
    _compose(block)
    return _read(text)


def new_file(settings: Mapping[str, Any], body: str) -> str:
    """Return the text of a new file."""
    lines = "".join(f"{_written(name)}: {_written(value)}\n" for name, value in settings.items())
    text = f"---\n{lines}---\n\n{body.strip()}\n"
    if not _same(_read(text), (dict(settings), _lines(body))):
        raise CantEdit("This text can't be written to a file.")
    return text


def change(text: str, settings: Mapping[SettingPath, Any], body: str | None = None) -> str:
    """Return a file's text with some settings changed.

    Args:
        settings: New values. ``REMOVE`` takes a setting out.
        body: New text to go below the settings, or None to leave it alone.

    Raises:
        CantEdit: if it can't be done without changing something else.
    """
    opening, block, closing, below = _split(text)
    root = _compose(block)
    before, old_body = _read(text)
    wanted = copy.deepcopy(before)
    newline = "\r\n" if "\r\n" in text else "\n"

    edits: list[tuple[int, int, str]] = []
    added = ""
    for path, value in settings.items():
        holder, key = _find(wanted, path[:-1]), path[-1]
        exists = key in holder if isinstance(holder, dict) else True
        if value is REMOVE:
            if exists:
                del holder[key]
                edits.append(_removal(block, _node(root, path[:-1]), key))
        elif not exists:
            if len(path) > 1 or not opening:
                raise CantEdit("There is nowhere to put this setting.")
            holder[key] = value
            indent = " " * root.start_mark.column if root else ""
            added += f"{indent}{_written(key)}: {_written(value)}{newline}"
        elif not _same(holder[key], value):
            holder[key] = value
            edits.append(_replacement(block, _node(root, path[:-1]), key, value, newline))

    for start, end, new in sorted(edits, reverse=True):
        block = block[:start] + new + block[end:]
    if added and block and not block.endswith("\n"):
        block += newline
    if body is not None and _lines(body) != old_body:
        written = _lines(body).replace("\n", newline)
        below = _new_body(below, written, newline) if opening or below else written + newline
        if closing and not closing.endswith("\n"):
            closing += newline
    else:
        body = old_body

    result = opening + block + added + closing + below
    try:
        safe = _same(_read(result), (wanted, _lines(body)))
    except CantEdit:
        safe = False
    if not safe:
        raise CantEdit("This can't be changed without changing something else in the file.")
    return result


# ── Reading ──────────────────────────────────────────────────────────────────


def _split(text: str) -> tuple[str, str, str, str]:
    """Return the first mark, the settings, the second mark and the text below."""
    if text.startswith("\ufeff"):
        raise CantEdit("This file starts with an invisible character.")
    if match := _MARKS.match(text):
        return match[1], match[2], match[3], text[match.end():]
    if re.match(r"\s*-{3,}[ \t]*\r?\n", text):
        raise CantEdit("The settings have no '---' line after them.")
    return "", "", "", text


def _read(text: str) -> tuple[dict[str, Any], str]:
    """Read a file the way a run does."""
    try:
        settings, body = parse_prompt_string(text)
    except (yaml.YAMLError, ValueError, TypeError) as exc:
        raise CantEdit("The settings can't be read.") from exc
    return settings, _lines(body)


def _compose(block: str) -> Any:
    """Return the settings with their positions, or None if there are none."""
    try:
        for event in yaml.parse(block, yaml.SafeLoader):
            if getattr(event, "anchor", None):
                raise CantEdit("Some settings refer to each other, with '&' or '*'.")
        root = yaml.compose(block, yaml.SafeLoader)
    except yaml.YAMLError as exc:
        raise CantEdit("The settings can't be read.") from exc
    if root is not None and not isinstance(root, yaml.MappingNode):
        raise CantEdit("The settings can't be read.")
    _check_names(root)
    return root


def _check_names(node: Any) -> None:
    if isinstance(node, yaml.MappingNode):
        names = [key.value for key, _ in node.value]
        if len({str(name) for name in names}) < len(names):
            raise CantEdit("A setting appears twice.")
        if any(key.tag.endswith(":merge") for key, _ in node.value):
            raise CantEdit("Some settings are merged, with '<<'.")
        for _, value in node.value:
            _check_names(value)
    elif isinstance(node, yaml.SequenceNode):
        for item in node.value:
            _check_names(item)


def _find(settings: Any, path: SettingPath) -> Any:
    for part in path:
        settings = settings[part]
    return settings


def _node(root: Any, path: SettingPath) -> Any:
    for part in path:
        root = _entry(root, part)[1]
    return root


def _entry(node: Any, key: str | int) -> tuple[Any, Any]:
    """Return a setting's name and value. An item in a list has no name."""
    if isinstance(node, yaml.SequenceNode) and isinstance(key, int):
        return None, node.value[key]
    return next((name, value) for name, value in node.value if name.value == key)


def _lines(text: str) -> str:
    return text.replace("\r\n", "\n").strip()


def _same(one: Any, other: Any) -> bool:
    return repr(one) == repr(other)  # Unlike ==, this tells 1 from 1.0 and True


# ── Writing ──────────────────────────────────────────────────────────────────


class _Dumper(yaml.SafeDumper):
    """Keeps every value on one line."""


def _string(dumper: _Dumper, value: str) -> yaml.ScalarNode:
    style = '"' if len(value.splitlines()) > 1 else None  # Writes line breaks as codes
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _string)


def _written(value: Any) -> str:
    text = yaml.dump(
        value, Dumper=_Dumper, default_flow_style=True, allow_unicode=True, width=10**9,
        sort_keys=False,
    )
    return text.strip().removesuffix("\n...")


def _replacement(
    block: str, holder: Any, key: Any, value: Any, newline: str
) -> tuple[int, int, str]:
    name, node = _entry(holder, key)
    start, end = node.start_mark.index, _end(block, node)
    if not isinstance(node, yaml.ScalarNode) and not node.flow_style and name is not None:
        if value and isinstance(value, list):
            if lines := _list_lines(block, node, value, newline):
                return lines
        # Goes on the setting's own line, in place of the lines below it
        colon = block.index(":", name.end_mark.index) + 1
        beside = block[colon:_line_end(block, colon)].rstrip()
        new = f" {_written(value)}{beside if '#' in beside else ''}"
        comments = _comments(block[_line_end(block, colon):end])
        return colon, end, (new + newline + comments).rstrip() if comments else new
    if start == end and block[start - 1:start] == ":":
        return start, end, f" {_written(value)}"
    return start, end, _written(value)


def _list_lines(
    block: str, node: Any, values: list[Any], newline: str
) -> tuple[int, int, str] | None:
    """Rewrite a list that has one item to a line, keeping the lines of items that stay."""
    if not all(isinstance(item, yaml.ScalarNode) for item in node.value):
        return None
    start = at = _after_name(block, node)
    kept: dict[str, list[str]] = {}  # Each item's lines, with the comments above it
    old = yaml.safe_load(block[_line_start(block, node.start_mark.index):_end(block, node)])
    for item, was in zip(node.value, old):
        end = _line_end(block, _end(block, item))
        kept.setdefault(repr(was), []).append(block[at:end])
        at = end
    indent = " " * node.start_mark.column
    lines = [
        kept[repr(value)].pop(0) if kept.get(repr(value)) else f"{indent}- {_written(value)}{newline}"
        for value in values
    ]
    removed = "".join(_comments(text) for texts in kept.values() for text in texts)
    text = "".join(line if line.endswith("\n") else line + newline for line in lines)
    return start, at, removed + text


def _comments(text: str) -> str:
    """Return the lines that only hold a comment."""
    return "".join(
        line for line in text.splitlines(keepends=True) if line.lstrip().startswith("#")
    )


def _after_name(block: str, node: Any) -> int:
    """Return where a list's lines begin, including comments above its first item."""
    at = _line_start(block, node.start_mark.index)
    while at:
        above = _line_start(block, at - 1)
        if not block[above:at].lstrip().startswith("#"):
            break
        at = above
    return at


def _removal(block: str, holder: Any, key: Any) -> tuple[int, int, str]:
    name, node = _entry(holder, key)
    start = (name or node).start_mark.index
    return _line_start(block, start), _line_end(block, max(start, _end(block, node))), ""


def _end(block: str, node: Any) -> int:
    """Return where a value's text ends.

    A list's own end runs on over the comments after it, and that of a value with
    several lines includes the blank lines after it.
    """
    if not isinstance(node, yaml.ScalarNode) and not node.flow_style and node.value:
        last = node.value[-1]
        return _end(block, last[1] if isinstance(last, tuple) else last)
    start, end = node.start_mark.index, node.end_mark.index
    return start + len(block[start:end].rstrip())


def _line_start(block: str, at: int) -> int:
    return block.rfind("\n", 0, at) + 1


def _line_end(block: str, at: int) -> int:
    end = block.find("\n", at)
    return len(block) if end < 0 else end + 1


def _new_body(below: str, body: str, newline: str) -> str:
    old = below.strip()
    if not old:
        return f"{below or newline}{body}{newline}"
    before, _, after = below.partition(old)
    return before + body + after

"""Changing one setting in a config file, and leaving every other character alone.

The settings are the lines between ``---`` marks at the top of a file. Writing
them all again would lose comments and layout, so only the text of a changed
setting is replaced. The result is then read back, and refused if anything else
changed.
"""
from __future__ import annotations

import copy
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import yaml

from agentflow.config.parser import parse_prompt_string
from agentflow.project.choice_values import likeness, pair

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


def new_file(settings: Mapping[str, Any], body: str, *, spread: bool = False) -> str:
    """Return the text of a new file.

    Args:
        spread: Give everything inside a setting a line of its own.
    """
    lines = _rows(settings, "", "\n") if spread else "".join(
        f"{_written(name)}: {_written(value)}\n" for name, value in settings.items())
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


def change_steps(text: str, steps: Sequence[tuple[int | None, Mapping[str, Any]]]) -> str:
    """Return a file's text with its ``nodes`` changed.

    Args:
        steps: Every step that should be there, in order: its place in the file now, or
            None for a new one, and its settings. Steps that stay can't change places.

    Raises:
        CantEdit: if it can't be done without changing something else.
    """
    before, body = read_settings(text)
    old = before.get("nodes") or []
    if not isinstance(old, list) or not all(isinstance(step, dict) for step in old):
        raise CantEdit("The steps can't be read.")
    places = [place for place, _ in steps if place is not None]
    if places != sorted(set(places)):
        raise CantEdit("Steps can't change places.")
    wanted = [dict(step) for _, step in steps]
    if [_ordered(step) for step in wanted] == [_ordered(step) for step in old]:
        return text

    nodes = _node(_compose(_split(text)[1]), ("nodes",)) if old else None
    if not old:
        result = _edited(text, lambda *found: _first_steps(*found, wanted)) if wanted else text
    elif not wanted or nodes.flow_style:
        result = change(text, {("nodes",): wanted})
    else:
        result = _change_each_step(text, old, steps)

    after, body_after = _read(result)
    got = after.pop("nodes", [])
    before.pop("nodes", None)
    if (
        [_ordered(step) for step in got] != [_ordered(step) for step in wanted]
        or not _same(after, before) or body_after != body
    ):
        raise CantEdit("This can't be changed without changing something else in the file.")
    return result


def change_named(
    text: str, setting: str, rows: Sequence[tuple[str | None, str, Any]]
) -> str:
    """Return a file's text with named things under a setting changed, such as ``returns``.

    Args:
        rows: Everything that should be there, in order: its name in the file now, or
            None for something new, its name, and its setting. None as a setting keeps what
            it has, with its lines and comments.

    Raises:
        CantEdit: if it can't be done without changing something else.
    """
    before, body = read_settings(text)
    old = before.pop(setting, None)
    if not rows:
        return text if old is None else change(text, {(setting,): REMOVE})
    if not isinstance(old or {}, dict):
        raise CantEdit(f"What is under {setting} can't be read.")
    wanted = {name: old[was] if new is None else new for was, name, new in rows}

    opening, block, closing, below = _split(text)
    root = _compose(block)
    newline = "\r\n" if "\r\n" in text else "\n"
    if not opening:
        raise CantEdit("There is nowhere to put this setting.")
    if root is not None and root.flow_style:
        result = change(text, {(setting,): wanted})
    else:
        start, end, new = _named_lines(block, root, setting, rows, wanted, newline)
        result = opening + block[:start] + new + block[end:] + closing + below

    after, body_after = _read(result)
    if not _same(after.pop(setting, None), wanted) or not _same(after, before) or (
        body_after != body
    ):
        raise CantEdit("This can't be changed without changing something else in the file.")
    return result


def change_blocks(text: str, blocks: Mapping[str, Any]) -> str:
    """Return a file's text with settings changed that may have others inside them.

    What stays the same keeps its lines and comments. Anything new gets a line for each
    thing inside it.

    Args:
        blocks: New values. None takes a setting out.

    Raises:
        CantEdit: if it can't be done without changing something else.
    """
    wanted, body = read_settings(text)
    result = text
    for name, value in blocks.items():
        if name in wanted and value is not None and _same(wanted[name], value):
            continue
        if value is None:
            result = change(result, {(name,): REMOVE})
            wanted.pop(name, None)
            continue
        root = _compose(_split(result)[1])
        if root is None or root.flow_style or not _split(result)[0]:
            result = change(result, {(name,): value})
        elif name in wanted:
            result = _change_block(result, (name,), wanted[name], value)
        else:
            result = _edited(result, lambda *found: _new_block(*found, (), name, value))
        wanted[name] = value
    after, body_after = _read(result)
    if not _same(after, wanted) or body_after != body:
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


def _ordered(step: dict[Any, Any]) -> list[tuple[str, str]]:
    """Return a step to compare. Only the order of what is inside its settings matters."""
    return sorted((str(name), repr(value)) for name, value in step.items())


# ── Steps ────────────────────────────────────────────────────────────────────

# Each change is made alone, and the result read again, so that none can overlap
_Edit = tuple[int, int, str]
_FindEdit = Callable[[str, Any, str], _Edit]  # Given the settings, their positions, and a newline


def _edited(text: str, find: _FindEdit) -> str:
    opening, block, closing, below = _split(text)
    start, end, new = find(block, _compose(block), "\r\n" if "\r\n" in text else "\n")
    return opening + block[:start] + new + block[end:] + closing + below


def _change_each_step(
    text: str, old: list[dict[str, Any]], steps: Sequence[tuple[int | None, Mapping[str, Any]]]
) -> str:
    """Add new steps, then change those that stay, then remove the rest."""
    stay = {place for place, _ in steps}
    line_up: list[tuple[int | None, Mapping[str, Any] | None]] = []
    at = 0
    for place, step in [*steps, (len(old), None)]:
        if place is not None:
            line_up += [(gone, None) for gone in range(at, place) if gone not in stay]
            at = place + 1
        if step is not None:
            line_up.append((place, step))
    for number, (place, step) in enumerate(line_up):
        if place is None and step is not None:
            text = _edited(text, lambda *found: _new_step(*found, number, step))
    for number, (place, step) in enumerate(line_up):
        if place is not None and step is not None:
            text = _change_settings(text, ("nodes", number), old[place], step)
    for number, (_, step) in reversed(list(enumerate(line_up))):
        if step is None:
            text = _edited(text, lambda block, root, _: _removed_step(
                block, _node(root, ("nodes", number))))
    return text


def _change_settings(
    text: str, path: SettingPath, now: dict[str, Any], new: Mapping[str, Any]
) -> str:
    """Change the settings inside a step, or inside its inputs."""
    for name, other in (("agent", "handler"), ("handler", "agent")):
        if name in now and name not in new and other in new and other not in now:
            text = _edited(text, lambda _, root, __: _renamed(_node(root, path), name, other))
            now = {other if key == name else key: value for key, value in now.items()}
    for name, value in new.items():
        if name in now and _same(now[name], value):
            continue
        if _has_rows(value) and _in_lines(text, path) and (
            not now.get(name) or _in_lines(text, (*path, name))
        ):
            text = _change_block(text, (*path, name), now[name], value) if name in now else (
                _edited(text, lambda *found: _new_block(*found, path, name, value)))
        elif name in now and _keeps_order(now[name], value):
            text = _change_settings(text, (*path, name), now[name], value)
        elif name in now:
            text = _edited(text, lambda block, root, newline: _replacement(
                block, _node(root, path), name, value, newline))
        else:
            text = _edited(text, lambda block, root, newline: _addition(
                block, _node(root, path), name, value, newline))
    for name in now:
        if name not in new:
            text = _edited(text, lambda block, root, _: _dropped(block, _node(root, path), name))
    return text


def _keeps_order(now: Any, new: Any) -> bool:
    """Whether some settings can be changed one by one, with new ones going last."""
    if not (isinstance(now, dict) and isinstance(new, dict)):
        return False
    stay = [name for name in now if name in new]
    return bool(stay) and list(new)[:len(stay)] == stay and all(isinstance(n, str) for n in now)


def _first_steps(block: str, root: Any, newline: str, steps: list[dict[str, Any]]) -> _Edit:
    rows = "".join(_step_lines(step, "  ", newline) for step in steps)
    if root is None or all(name.value != "nodes" for name, _ in root.value):
        end = "" if not block or block.endswith("\n") else newline
        return len(block), len(block), f"{end}nodes:{newline}{rows}"
    name, node = _entry(root, "nodes")
    colon = block.index(":", name.end_mark.index) + 1
    end = _line_end(block, max(colon, _end(block, node)))
    beside = block[max(colon, _end(block, node)):end].rstrip()
    return colon, end, f"{beside}{newline}{rows}"


def _step_lines(step: Mapping[str, Any], indent: str, newline: str) -> str:
    return "".join(
        f"{indent}{'  ' if number else '- '}" + (
            _rows({name: value}, f"{indent}  ", newline).lstrip(" ") if _has_rows(value)
            else f"{_written(name)}: {_written(value)}{newline}")
        for number, (name, value) in enumerate(step.items())
    )


def _new_step(
    block: str, root: Any, newline: str, number: int, step: Mapping[str, Any]
) -> _Edit:
    nodes = _node(root, ("nodes",))
    if number:
        at = _line_end(block, _end(block, nodes.value[number - 1]))
    else:
        at = _after_name(block, nodes)
    indent = " " * nodes.start_mark.column
    if all(other.flow_style for other in nodes.value) and not any(map(_has_rows, step.values())):
        return at, at, f"{indent}- {_written(dict(step))}{newline}"
    return at, at, _step_lines(step, indent, newline)


def _removed_step(block: str, step: Any) -> _Edit:
    return _line_start(block, step.start_mark.index), _line_end(block, _end(block, step)), ""


def _renamed(holder: Any, name: str, new: str) -> _Edit:
    found = _entry(holder, name)[0]
    return found.start_mark.index, found.end_mark.index, new


def _addition(block: str, holder: Any, name: str, value: Any, newline: str) -> _Edit:
    at = _end(block, holder.value[-1][1])
    if holder.flow_style:
        return at, at, f", {_written({name: value})[1:-1]}"
    at = _line_end(block, at)
    indent = " " * holder.value[0][0].start_mark.column
    return at, at, f"{indent}{_written(name)}: {_written(value)}{newline}"


def _dropped(block: str, holder: Any, name: str) -> _Edit:
    number = next(n for n, (key, _) in enumerate(holder.value) if key.value == name)
    key, node = holder.value[number]
    if not holder.flow_style and number:
        return _removal(block, holder, name)
    if number + 1 < len(holder.value):
        end = holder.value[number + 1][0].start_mark.index
        between = "" if holder.flow_style else block[_line_end(block, _end(block, node)):end]
        # The first setting shares its line with the step's dash
        comments = _comments(between).lstrip()
        return key.start_mark.index, end, comments and comments + " " * key.start_mark.column
    if number:
        return _end(block, holder.value[number - 1][1]), _end(block, node), ""
    return key.start_mark.index, _end(block, node), ""


# ── Settings with others inside them ─────────────────────────────────────────


def _change_block(text: str, path: SettingPath, now: Any, new: Any) -> str:
    """Change only what differs inside a setting, if it can be done line by line."""
    node = _node(_compose(_split(text)[1]), path)
    in_lines = not isinstance(node, yaml.ScalarNode) and not node.flow_style
    if in_lines and _keeps_order(now, new):
        for name, value in new.items():
            if name not in now:
                text = _edited(text, lambda *found: _new_block(*found, path, name, value))
            elif not _same(now[name], value):
                text = _change_block(text, (*path, name), now[name], value)
        for name in now:
            if name not in new:
                text = _edited(text, lambda block, root, _: _dropped(block, _node(root, path), name))
        return text
    if in_lines and _has_rows(now) and _has_rows(new):
        return _change_items(text, path, now, new)
    return _edited(text, lambda *found: _whole_block(*found, path, new))


def _in_lines(text: str, path: SettingPath) -> bool:
    """Whether a setting has lines of its own, and not brackets."""
    return not _node(_compose(_split(text)[1]), path).flow_style


def _has_rows(value: Any) -> bool:
    """Whether a value is a list of things with settings, such as paths."""
    return isinstance(value, list) and _has_lines(value)


def _change_items(text: str, path: SettingPath, now: list[Any], new: list[Any]) -> str:
    """Change a list of things with settings. Each one that stays keeps its lines and comments."""
    places = pair(now, new, _same, lambda one, other: likeness(one, other) if _keeps_order(one, other) else 0)

    def put_in_order(block: str, root: Any, newline: str) -> _Edit:
        node = _node(root, path)
        start = at = _after_name(block, node)
        lines = []  # Of each one there is now, with the comments above it
        for item in node.value:
            end = _line_end(block, _end(block, item))
            lines.append(block[at:end] if block[at:end].endswith("\n") else block[at:end] + newline)
            at = end
        indent = " " * node.start_mark.column
        gone = "".join(_comments(each) for place, each in enumerate(lines) if place not in places)
        return start, at, gone + "".join(
            _inside([value], indent, newline) if place is None else lines[place]
            for place, value in zip(places, new))

    text = _edited(text, put_in_order)
    for number, (place, value) in enumerate(zip(places, new)):
        if place is not None and not _same(now[place], value):
            text = _change_settings(text, (*path, number), now[place], value)
    return text


def _whole_block(block: str, root: Any, newline: str, path: SettingPath, value: Any) -> _Edit:
    """Write a setting again, with the comments that were inside it."""
    name, node = _entry(_node(root, path[:-1]), path[-1])
    colon = block.index(":", name.end_mark.index) + 1
    last = max(colon, _end(block, node))
    end, comments = _line_end(block, last), ""
    if not isinstance(node, yaml.ScalarNode) and not node.flow_style:
        first = _line_end(block, colon)
        beside, comments = block[colon:first].rstrip(), _comments(block[first:end])
    else:
        beside = block[last:end].rstrip()
    if _has_lines(value):
        rows = _inside(value, " " * (name.start_mark.column + 2), newline)
        return colon, end, f"{beside}{newline}{comments}{rows}"
    return colon, end, f" {_written(value)}{beside}{newline}{comments}"


def _new_block(
    block: str, root: Any, newline: str, path: SettingPath, name: str, value: Any
) -> _Edit:
    """Add a setting after the others beside it."""
    holder = _node(root, path)
    at = _line_end(block, _end(block, holder.value[-1][1])) if path else len(block)
    start = "" if not at or block[:at].endswith("\n") else newline
    indent = " " * holder.value[0][0].start_mark.column
    return at, at, start + _rows({name: value}, indent, newline)


def _named_lines(
    block: str, root: Any, setting: str, results: Sequence[tuple[str | None, str, Any]],
    wanted: Mapping[str, Any], newline: str,
) -> _Edit:
    """Write named things, one setting to a line."""
    if root is None or all(name.value != setting for name, _ in root.value):
        beside = "" if not block or block.endswith("\n") else newline
        outer = " " * root.start_mark.column if root else ""
        rows = _rows(wanted, f"{outer}  ", newline)
        return len(block), len(block), f"{beside}{outer}{setting}:{newline}{rows}"

    name, node = _entry(root, setting)
    colon = block.index(":", name.end_mark.index) + 1
    indent = " " * (name.start_mark.column + 2)
    lines: dict[str, str] = {}  # Of each one there is now, with the comments above it
    start, end = colon, _line_end(block, max(colon, _end(block, node)))
    beside = block[max(colon, _end(block, node)):end].rstrip()
    if isinstance(node, yaml.MappingNode) and not node.flow_style and node.value:
        indent = " " * node.value[0][0].start_mark.column
        beside = block[colon:_line_end(block, colon)].rstrip()
        at = _line_end(block, colon)
        names = {was: new for was, new, _ in results}
        for key, value in node.value:
            until = _line_end(block, _end(block, value))
            renamed = names.get(key.value, key.value)
            kept = block[key.start_mark.index:key.end_mark.index]
            lines[key.value] = (
                block[at:key.start_mark.index] + (kept if renamed == key.value else _written(renamed))
                + block[key.end_mark.index:until]
            )
            at = until
        end = at

    rows = ""
    for was, called, new in results:
        if new is None and was in lines:
            rows += lines[was]
        else:
            comments = _comments(_above(lines.get(was or "", "")))
            rows += comments + _rows({called: wanted[called]}, indent, newline)
        rows += "" if rows.endswith("\n") else newline
    return start, end, f"{beside}{newline}{rows}"


def _above(lines: str) -> str:
    """Return the comments and blank lines at the top of some lines."""
    kept = []
    for line in lines.splitlines(keepends=True):
        if line.strip() and not line.lstrip().startswith("#"):
            break
        kept.append(line)
    return "".join(kept)


def _rows(settings: Mapping[str, Any], indent: str, newline: str) -> str:
    """Write settings with each one on its own line, and those inside them below."""
    return "".join(
        f"{indent}{_written(name)}:{newline}{_inside(value, f'{indent}  ', newline)}"
        if _has_lines(value)
        else f"{indent}{_written(name)}: {_written(value)}{newline}"
        for name, value in settings.items()
    )


def _has_lines(value: Any) -> bool:
    """Whether a value is written on lines of its own."""
    return bool(value) and (isinstance(value, Mapping) or (
        isinstance(value, list) and all(isinstance(item, Mapping) and item for item in value)))


def _inside(value: Any, indent: str, newline: str) -> str:
    if isinstance(value, Mapping):
        return _rows(value, indent, newline)
    return "".join(
        f"{indent}- {_rows(item, f'{indent}  ', newline)[len(indent) + 2:]}" for item in value)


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
    if holder.flow_style:  # Commas and brackets mean something here
        new = _written([value])[1:-1]
        return start, end, f" {new}" if start == end and block[start - 1:start] == ":" else new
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

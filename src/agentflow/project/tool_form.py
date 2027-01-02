"""A web service tool's settings as the fields of a form, and the other way round.

Settings with others inside them are rows in the form, so that a row can be half
filled in, and a mistake can be shown beside it.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from typing import Any

from pydantic import ValidationError

from agentflow.project.settings import value_problem
from agentflow.results import INPUTS, read_results, rows_of, setting_of
from agentflow.tools.web_service import TOOL_SETTINGS

TOOL_FIELDS = (*TOOL_SETTINGS, "body")
ROWS = ("inputs", "always", "keys", "take")  # Fields that are rows
IN_THE_FILE = "This has to be changed in the file."
BY_HAND = "This has a mistake that has to be fixed in the file:"

_DEFAULTS = {"send": "json", "seconds": 30}
_PLACES = {"query": "query", "header": "headers", "body": "body"}  # As in always
_MISSING = "Give it a name."


class NoForm(Exception):
    """A setting doesn't fit in the form. The message is for a person."""


# ── From the file ────────────────────────────────────────────────────────────


def values_of(settings: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Return the fields for some settings, and why some can't be changed in the form."""
    values = {name: settings[name] for name in TOOL_SETTINGS if name in settings}
    locked = {}
    for name in ROWS:
        if name in values:
            try:
                values[name] = _READERS[name](values[name])
            except NoForm as exc:
                values[name], locked[name] = [], str(exc)
    return values, locked


def _inputs_from(value: Any) -> list[dict[str, Any]]:
    try:
        rows = rows_of(read_results(value, INPUTS))
    except ValidationError as exc:
        raise NoForm(" ".join([BY_HAND, *value_problem(exc.errors()[0])])) from exc
    for row in rows:
        own = value[row["name"]]
        own = own if isinstance(own, Mapping) else {}
        to, sent_as = own.get("to"), own.get("as")
        if not all(each is None or isinstance(each, str) for each in (to, sent_as)):
            raise NoForm(IN_THE_FILE)
        row.update(was=row["name"], to=to, sent_as=sent_as)
    return rows


def _always_from(value: Any) -> list[dict[str, Any]]:
    rows = []
    for where, values in _mapping(value or {}).items():
        place = next((place for place, name in _PLACES.items() if name == where), None)
        if place is None:
            raise NoForm(IN_THE_FILE)
        for name, each in _mapping(values or {}).items():
            if isinstance(each, (Mapping, list)) or each is None:
                raise NoForm(IN_THE_FILE)
            each = each if isinstance(each, (str, int, float)) else str(each)
            rows.append({"place": place, "name": name, "value": each})
    return rows


def _keys_from(value: Any) -> list[dict[str, Any]]:
    rows = []
    for key in value or [] if isinstance(value or [], list) else [None]:
        if not isinstance(key, Mapping) or not set(key) <= {"variable", "header", "query", "before"}:
            raise NoForm(IN_THE_FILE)
        if not all(isinstance(each or "", str) for each in key.values()) or (
            key.get("header") and key.get("query")
        ):
            raise NoForm(IN_THE_FILE)
        rows.append({
            "variable": key.get("variable") or "", "place": "query" if key.get("query") else "header",
            "name": key.get("header") or key.get("query") or "", "before": key.get("before") or "",
        })
    return rows


def _take_from(value: Any) -> list[dict[str, Any]] | None:
    if value is None:
        return None
    if isinstance(value, str):
        return [{"name": "", "from": value, "each": None}]
    rows = []
    for name, given in _mapping(value).items():
        each = None
        if isinstance(given, Mapping):
            if not set(given) <= {"from", "each"}:
                raise NoForm(IN_THE_FILE)
            if given.get("each") is not None:
                each = [{"name": part, "from": _text(at)} for part, at in _mapping(given["each"]).items()]
            given = given.get("from") or ""
        rows.append({"name": name, "from": _text(given), "each": each})
    return rows


def _mapping(value: Any) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or not all(isinstance(name, str) for name in value):
        raise NoForm(IN_THE_FILE)
    return value


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise NoForm(IN_THE_FILE)
    return value


_READERS: dict[str, Callable[[Any], Any]] = {
    "inputs": _inputs_from, "always": _always_from, "keys": _keys_from, "take": _take_from,
}


# ── To the file ──────────────────────────────────────────────────────────────


def settings_from(values: Mapping[str, Any]) -> dict[str, Any]:
    """Return the settings for some fields, without the body. None means that it isn't there."""
    settings = {
        name: values[name] for name in TOOL_SETTINGS if name in values and name not in ROWS
    }
    if "inputs" in values:
        settings["inputs"] = {row["name"]: input_setting(row) for row in values["inputs"]} or None
    if "always" in values:
        always: dict[str, dict[str, Any]] = {name: {} for name in _PLACES.values()}
        for row in values["always"] or ():
            always[_PLACES[row["place"]]][row["name"]] = row["value"]
        settings["always"] = {name: each for name, each in always.items() if each} or None
    if "keys" in values:
        settings["keys"] = [
            {"variable": row["variable"], row["place"]: row["name"],
             **({"before": row["before"]} if row.get("before") else {})}
            for row in values["keys"] or ()
        ] or None
    if "take" in values:
        settings["take"] = _take_to(values["take"])
    return {name: settings[name] for name in TOOL_SETTINGS if name in settings}


def settings_for_new(values: Mapping[str, Any]) -> dict[str, Any]:
    """Return the settings of a new tool. It asks before each use, unless someone chose not to."""
    settings = {"method": "GET", "approval": True}
    for name, value in settings_from(values).items():
        if value is not None and (value != "" or name in ROWS) and not (
            type(value) is type(_DEFAULTS.get(name)) and value == _DEFAULTS[name]
        ):
            settings[name] = value
    return {name: settings[name] for name in TOOL_SETTINGS if name in settings}


def input_setting(row: Mapping[str, Any]) -> Any:
    """Return an input's row as the file has it."""
    setting = setting_of(row)
    more = {"to": row.get("to"), "as": row.get("sent_as")}
    if more := {name: value for name, value in more.items() if value}:
        return {**(setting if isinstance(setting, dict) else {"kind": setting}), **more}
    return setting


def _take_to(rows: list[dict[str, Any]] | None) -> Any:
    if not rows:
        return None
    if len(rows) == 1 and not rows[0]["name"]:
        return rows[0]["from"]
    return {
        row["name"]: row["from"] if row.get("each") is None else {
            "from": row["from"], "each": {part["name"]: part["from"] for part in row["each"]}}
        for row in rows
    }


# ── Mistakes ─────────────────────────────────────────────────────────────────


def can_read(field: str, rows: Any) -> bool:
    """Whether some rows from the page have the form that they should."""
    if field == "take" and rows is None:
        return True
    return isinstance(rows, list) and all(
        isinstance(row, dict) and _SHAPES[field](row) for row in rows)


def _is_text(row: Mapping[str, Any], *names: str) -> bool:
    return all(isinstance(row.get(name), str) for name in names)


_SHAPES: dict[str, Callable[[dict[str, Any]], bool]] = {
    "inputs": lambda row: all(isinstance(row.get(name) or "", str) for name in ("to", "sent_as")),
    "always": lambda row: _is_text(row, "place", "name") and row["place"] in _PLACES and (
        isinstance(row.get("value"), (str, int, float))),
    "keys": lambda row: _is_text(row, "variable", "place", "name") and (
        row["place"] in ("header", "query") and isinstance(row.get("before") or "", str)),
    "take": lambda row: _is_text(row, "name", "from") and (row.get("each") is None or (
        isinstance(row["each"], list) and all(
            isinstance(part, dict) and _is_text(part, "name", "from") for part in row["each"]))),
}


def wrong_rows(
    field: str, rows: list[dict[str, Any]] | None, not_allowed: Callable[[Any], str | None]
) -> Iterator[tuple[str, str]]:
    """Yield what stops some rows from being written to a file, and where it is.

    Everything else is found by reading the file that they lead to.
    """
    if rows is None:
        return
    if field == "take" and not rows:
        yield "", "Choose at least one part, or the whole answer."
    seen: set[tuple[str, str]] = set()
    for number, row in enumerate(rows):
        secret = False
        for name, value in row.items():
            if name != "each" and (why := not_allowed(value)):
                secret = True
                yield f"{number}.{name}", why
        if secret:
            continue
        called, place = row["name"], row.get("place", "")
        needed = ("variable", "name") if field == "keys" else ("name",)
        alone = field == "take" and len(rows) == 1 and row.get("each") is None
        for name in needed:
            if not row[name].strip() and not alone:
                yield f"{number}.{name}", _MISSING
        same = (place, called.lower() if place == "header" else called)
        if called and field != "keys" and same in seen:
            yield f"{number}.name", (
                "Another part has this name." if field == "take" else f"'{called}' is there twice.")
        seen.add(same)
        if row.get("each") is not None:
            if not row["each"]:
                yield f"{number}.each", "Choose at least one part of each item."
            for at, why in wrong_rows("take", row["each"], not_allowed) if row["each"] else ():
                yield f"{number}.each.{at}", why
            if len(row["each"]) == 1 and not row["each"][0]["name"].strip():
                yield f"{number}.each.0.name", _MISSING


def place_of(setting: str, values: Mapping[str, Any]) -> str:
    """Return where a setting is in the form, such as ``inputs.0.kind`` for ``inputs.city.kind``."""
    field, _, rest = setting.partition(".")
    rows = values.get(field)
    if field not in ROWS or not rest or not isinstance(rows, list):
        if field == "take" and isinstance(rows, list) and len(rows) == 1 and not rows[0]["name"]:
            return "take.0.from"
        return setting if field not in ROWS else field
    if field == "keys":
        number, _, part = rest.partition(".")
        return ".".join(filter(None, [
            field, number, "name" if part in ("header", "query") else part]))
    if field == "always":
        where, _, rest = rest.partition(".")
        rows = [row if _PLACES.get(row["place"]) == where else {} for row in rows]
    number, rest = _row_called(rest, rows)
    if number is None:
        return field
    part, _, inside = rest.partition(".")
    if part == "each" and inside:
        inner, left = _row_called(inside, rows[number].get("each") or [])
        if inner is not None:
            left = left or ("from" if field == "take" else "")
            return ".".join(filter(None, [field, str(number), "each", str(inner), left]))
    if field == "take" and rows[number].get("each") is None:
        rest = "from"
    return ".".join(filter(None, [field, str(number), "sent_as" if rest == "as" else rest]))


def _row_called(place: str, rows: list[dict[str, Any]]) -> tuple[int | None, str]:
    """Find the row that a place begins with, as a name can have dots in it."""
    found = [
        (len(str(row["name"])), number) for number, row in enumerate(rows)
        if row.get("name") and f"{place}.".startswith(f"{row['name']}.")
    ]
    if not found:
        return None, ""
    length, number = max(found)
    return number, place[length + 1:]

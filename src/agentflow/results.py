"""Named results: what an agent or a Python function says that it gives back.

What a web service tool needs is described with the same kinds. Everything that
depends on them is here: reading the ``returns``
setting, the form that providers hold an answer to, describing it to a model,
checking an answer, and writing values as text for people and later steps.
"""
from __future__ import annotations

import difflib
import json
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError
from pydantic_core import InitErrorDetails, PydanticCustomError

from agentflow.parsing import parse_json_response

Kind = Literal["text", "choice", "yes or no", "number", "list"]

KINDS: tuple[Kind, ...] = ("text", "choice", "yes or no", "number", "list")
REPEATED = "results"  # The list that a repeated step makes
NOT_IN_THE_FORM = "The model didn't answer in the form it was asked for."
MISTAKE = "agentflow_result"  # The type of pydantic error that has its own words

_SETTINGS = ("kind", "about", "choices", "each", "optional")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}")
_NUMBER = re.compile(r"[-+]?\d+(\.\d+)?([eE][-+]?\d+)?")
_LONGEST_SHOWN = 60
_LONGEST_NUMBER = 1000  # Python refuses to read very long ones


@dataclass(frozen=True)
class Words:
    """How messages speak of what is described, and what else can be said of it."""

    one: str
    many: str
    example: str
    also: tuple[str, ...] = ()  # Settings that someone else reads

    @property
    def write_it(self) -> str:
        return f"Write each {self.one} as its name and kind, such as {self.example}."


RESULTS = Words("result", "results", "title: text")
INPUTS = Words("input", "inputs", "city: text", ("to", "as"))


class ResultError(ValueError):
    """What was given back isn't what was promised. The message is for people."""


class Part(BaseModel):
    """One named part of a list's items."""

    kind: Kind
    about: str = ""
    choices: list[str] = Field(default_factory=list)
    optional: bool = False


class Result(Part):
    """One named result."""

    each: dict[str, Part] | None = None  # The parts of a list's items. None if they are text


Results = dict[str, Result]


# ── Reading the setting ──────────────────────────────────────────────────────


class _Mistakes:
    """Mistakes in a setting, with where each one is."""

    def __init__(self, words: Words) -> None:
        self.words = words
        self.found: list[InitErrorDetails] = []

    def add(self, place: tuple[str, ...], message: str, fix: str) -> None:
        error = PydanticCustomError(MISTAKE, "{message} {fix}", {"message": message, "fix": fix})
        self.found.append(InitErrorDetails(type=error, loc=place, input=None))


def read_results(value: Any, words: Words = RESULTS) -> Results:
    """Read a ``returns`` or ``inputs`` setting, in its short or long form.

    Raises:
        ValidationError: with every mistake, and where it is.
    """
    if value is None:
        return {}
    mistakes = _Mistakes(words)
    read: Results = {}
    if isinstance(value, Mapping):
        for name, given in value.items():
            if result := _read_result(name, given, (), mistakes):
                read[name] = result
    else:
        mistakes.add((), "This can't be read.", words.write_it)
    if mistakes.found:
        raise ValidationError.from_exception_data("returns", mistakes.found)
    return read


def rows_of(results: Mapping[str, Part]) -> list[dict[str, Any]]:
    """Return results as the rows of a form. ``setting_of`` does the opposite."""
    rows = []
    for name, result in results.items():
        row: dict[str, Any] = {
            "name": name, "kind": result.kind, "about": result.about,
            "choices": list(result.choices), "optional": result.optional,
        }
        if isinstance(result, Result):
            row["each"] = rows_of(result.each) if result.each else None
        rows.append(row)
    return rows


def setting_of(row: Mapping[str, Any]) -> Any:
    """Return a row of a form as the ``returns`` setting has it, in its short form if it can be."""
    kind, each = row.get("kind"), row.get("each")
    setting = {
        "kind": kind,
        "choices": row.get("choices") or None,
        "about": row.get("about") or None,
        "each": None if each is None else {part["name"]: setting_of(part) for part in each},
        "optional": row.get("optional") or None,
    }
    setting = {name: value for name, value in setting.items() if value is not None}
    return kind if list(setting) == ["kind"] and isinstance(kind, str) else setting


def name_problem(name: str, *, of_part: bool = False) -> tuple[str, str] | None:
    """Say why a result, or an input, can't have a name, and what to do."""
    if not _NAME.fullmatch(name):
        return "This name can't be used.", (
            "Use up to 60 letters without accents, numbers, '-' and '_', starting with a letter or "
            "number."
        )
    if name == REPEATED and not of_part:
        return "'results' is the list that a repeated step makes.", "Use another name."
    return None


def _read_result(
    name: Any, given: Any, inside: tuple[str, ...], mistakes: _Mistakes
) -> Result | None:
    place = (*inside, str(name))
    before = len(mistakes.found)
    if not isinstance(name, str):
        mistakes.add(place, "This name isn't read as text.", "Put quotes around it.")
    elif problem := name_problem(
        name, of_part=bool(inside) or mistakes.words is not RESULTS
    ):
        mistakes.add(place, *problem)
    if isinstance(given, Part):
        given = given.model_dump()
    elif isinstance(given, str):
        given = {"kind": given}
    if not isinstance(given, Mapping):
        mistakes.add(place, "This can't be read.", mistakes.words.write_it)
        return None

    known = _SETTINGS if inside else _SETTINGS + mistakes.words.also
    for setting in given:
        if setting not in known:
            mistakes.add(
                (*place, str(setting)), f"There is no setting '{setting}'.",
                _did_you_mean(str(setting), known),
            )
    kind = _read_kind(given.get("kind"), place, mistakes)
    about, optional = given.get("about") or "", given.get("optional") or False
    if not isinstance(about, str):
        mistakes.add((*place, "about"), "This isn't text.", "Put quotes around it.")
    if not isinstance(optional, bool):
        mistakes.add((*place, "optional"), "This isn't true or false.", "Use one of them.")
    choices = _read_choices(kind, given.get("choices"), (*place, "choices"), mistakes)
    each = _read_each(kind, given.get("each"), (*place, "each"), mistakes)
    if len(mistakes.found) > before:
        return None
    return Result(kind=kind, about=about, choices=choices, optional=optional, each=each)


def _read_kind(kind: Any, place: tuple[str, ...], mistakes: _Mistakes) -> Any:
    in_an_item = "each" in place[1:-1]
    known = KINDS[:-1] if in_an_item else KINDS
    if kind in known:
        return kind
    if kind == "list":
        mistakes.add((*place, "kind"), "A list can't be inside a list.", "Use another kind.")
    else:
        message = "It has no kind." if kind is None else f"There is no kind '{kind}'."
        mistakes.add((*place, "kind"), message, _did_you_mean(str(kind or ""), known, "or"))
    return None


def _read_choices(
    kind: str | None, choices: Any, place: tuple[str, ...], mistakes: _Mistakes
) -> list[str]:
    if kind != "choice":
        if choices and kind:
            mistakes.add(
                place, "Only a choice has choices.", "Remove them, or change the kind.")
        return []
    if choices is not None and not isinstance(choices, list):
        mistakes.add(place, "This isn't a list.", "Write [one, another].")
        return []
    choices = choices or []
    # A file's yes and no are read as true and false, and its 1.0 may not be written that way
    if any(isinstance(each, bool) or not isinstance(each, (str, int)) for each in choices):
        mistakes.add(
            place, "These choices aren't text.",
            "Put quotes around each, such as \"yes\", or use the kind 'yes or no'.",
        )
        return []
    texts = [str(each) for each in choices]
    twice = next((each for each in texts if texts.count(each) > 1), None)
    if any(not each.strip() for each in texts):
        mistakes.add(place, "A choice is empty.", "Remove it.")
    elif twice is not None:
        mistakes.add(place, f"'{twice}' is there twice.", "Remove one.")
    elif len(texts) < 2:
        mistakes.add(place, "A choice needs at least two choices.", "Add them.")
    return texts


def _read_each(
    kind: str | None, each: Any, place: tuple[str, ...], mistakes: _Mistakes
) -> dict[str, Part] | None:
    if each is None or (kind == "list" and each == "text"):
        return None
    if kind != "list":
        if kind:
            mistakes.add(place, "Only a list has items.", "Remove this, or change the kind.")
        return None
    if not isinstance(each, Mapping):
        mistakes.add(
            place, "Items are text, or have named parts.",
            "Write text, or each part's name and kind.",
        )
        return None
    if not each:
        mistakes.add(place, "The items have no parts.", "Add one, or use text.")
    parts = {name: _read_part(name, given, place, mistakes) for name, given in each.items()}
    return {name: part for name, part in parts.items() if part}


def _read_part(
    name: Any, given: Any, inside: tuple[str, ...], mistakes: _Mistakes
) -> Part | None:
    found = _read_result(name, given, inside, mistakes)
    return Part(**found.model_dump(exclude={"each"})) if found else None


def _did_you_mean(name: str, known: tuple[str, ...], word: str = "and") -> str:
    match = difflib.get_close_matches(name.lower(), known, n=1, cutoff=0.6)
    return f"Did you mean '{match[0]}'?" if match else f"Use {joined(known, word)}."


def joined(names: Any, word: str = "and") -> str:
    *most, last = names
    return f"{', '.join(most)} {word} {last}" if most else last


# ── Asking for them ──────────────────────────────────────────────────────────


def form_of(results: Mapping[str, Part], *, all_needed: bool = True) -> dict[str, Any]:
    """Return the form as JSON Schema, in the subset that every provider accepts.

    All of them want each name to be required, and no others allowed. Something
    that can be left out is null instead.

    Args:
        all_needed: False for what a tool needs, where leaving something out is usual.
    """
    return {
        "type": "object",
        "properties": {name: _form_of_one(result, all_needed) for name, result in results.items()},
        "required": [name for name, result in results.items() if all_needed or not result.optional],
        "additionalProperties": False,
    }


_TYPES = {"text": "string", "choice": "string", "yes or no": "boolean", "number": "number",
          "list": "array"}


def _form_of_one(result: Part, all_needed: bool) -> dict[str, Any]:
    form: dict[str, Any] = {"type": _TYPES[result.kind]}
    if result.kind == "choice":
        form["enum"] = list(result.choices)
    if result.kind == "list":
        each = getattr(result, "each", None)
        form["items"] = form_of(each, all_needed=all_needed) if each else {"type": "string"}
    if not (result.optional and all_needed):
        pass
    elif result.kind == "choice":
        form = {"anyOf": [form, {"type": "null"}]}
    else:
        form["type"] = [form["type"], "null"]
    return {**form, "description": result.about} if result.about else form


def words_for(results: Mapping[str, Part]) -> str:
    """Describe the form to a model. Not every provider holds its answer to one."""
    lines = [
        f"- {name} ({_in_words(result)})" + (f": {result.about}" if result.about else "")
        for name, result in results.items()
    ]
    return "\n".join([
        "Give your final answer as one JSON object and nothing else, with these names in this order:",
        *lines,
    ])


def _in_words(result: Part) -> str:
    each = getattr(result, "each", None)
    if result.kind == "choice":
        words = f"exactly one of {', '.join(json.dumps(c, ensure_ascii=False) for c in result.choices)}"
    elif result.kind == "list" and each:
        parts = ", ".join(
            f"{name} ({_in_words(part)}{f': {part.about}' if part.about else ''})"
            for name, part in each.items()
        )
        words = f"a list, where each item is an object with {parts}"
    else:
        words = {"text": "text", "yes or no": "true or false", "number": "a number",
                 "list": "a list, where each item is text"}[result.kind]
    return f"{words}, or null if there is none" if result.optional else words


# ── Checking them ────────────────────────────────────────────────────────────


def read_answer(results: Results, text: str) -> dict[str, Any]:
    """Return the values in a model's answer, by name.

    Raises:
        ResultError: if it isn't in the form that was asked for.
    """
    try:
        values = parse_json_response(text, expect=dict)
    except (ValueError, RecursionError) as exc:  # Such as a number with 5,000 digits
        raise ResultError(NOT_IN_THE_FORM) from exc
    return check_values(results, values, exact=False)


def check_values(
    results: Mapping[str, Part], values: Mapping[str, Any], *, exact: bool, words: Words = RESULTS
) -> dict[str, Any]:
    """Return the values that were promised, in order, with None for those left out.

    Args:
        exact: Whether to refuse the small differences that models make, such as
            "Yes" for "yes" and "3" for 3.

    Raises:
        ResultError: with everything that is wrong.
    """
    wrong: list[str] = []
    if exact:
        wrong += [f"`{name}` isn't one of its {words.many}." for name in values if name not in results]
    checked = {
        name: _checked(result, values.get(name), f"`{name}`", exact, wrong)
        for name, result in results.items()
    }
    if wrong:
        raise ResultError(" ".join(wrong))
    return checked


def _checked(result: Part, value: Any, what: str, exact: bool, wrong: list[str]) -> Any:
    """Return a value as it should be, or add what is wrong with it."""
    if value is None:
        if not result.optional:
            wrong.append(f"{what} is missing.")
        return None
    if result.kind == "list":
        if isinstance(value, list):
            return _checked_items(result, value, what, exact, wrong)
        found, needed = None, "a list"
    elif result.kind == "choice":
        found, needed = _choice(result.choices, value, exact), joined(result.choices, "or")
    else:
        read, needed = _READ[result.kind]
        found = read(value, exact)
    if found is None:
        wrong.append(f"{what} was {_shown(value)}. It has to be {needed}.")
    return found


def _checked_items(
    result: Part, items: list[Any], what: str, exact: bool, wrong: list[str]
) -> list[Any]:
    each = getattr(result, "each", None)
    checked = []
    for number, item in enumerate(items, 1):
        here = f"{what}, item {number}"
        if each is None:
            checked.append(_checked(Part(kind="text"), item, f"{here},", exact, wrong))
        elif not isinstance(item, Mapping):
            wrong.append(f"{here}, was {_shown(item)}. It has to have {joined(each, 'and')}.")
        else:
            if exact:
                wrong += [f"{here}: `{name}` isn't one of its parts." for name in item
                          if name not in each]
            checked.append({
                name: _checked(part, item.get(name), f"{here}: `{name}`", exact, wrong)
                for name, part in each.items()
            })
    return checked


def _choice(choices: list[str], value: Any, exact: bool) -> str | None:
    if not isinstance(value, str):
        return None
    if value in choices:
        return value
    alike = [each for each in choices if each.strip().casefold() == value.strip().casefold()]
    return alike[0] if len(alike) == 1 and not exact else None


def _text(value: Any, exact: bool) -> str | None:
    return value if isinstance(value, str) else None


def _yes_or_no(value: Any, exact: bool) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and not exact:
        return {"yes": True, "true": True, "no": False, "false": False}.get(value.strip().lower())
    return None


def _number(value: Any, exact: bool) -> int | float | None:
    if isinstance(value, str) and not exact and len(value) <= _LONGEST_NUMBER and (
        _NUMBER.fullmatch(value.strip())
    ):
        value = float(value) if set(value) & set(".eE") else int(value)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, int):
        return value
    if not math.isfinite(value):
        return None
    return int(value) if value.is_integer() else value


_READ: dict[str, tuple[Callable[[Any, bool], Any], str]] = {
    "text": (_text, "text"), "yes or no": (_yes_or_no, "yes or no"), "number": (_number, "a number"),
}


def _shown(value: Any) -> str:
    """Return a value as a message shows it."""
    if isinstance(value, str):
        return f"'{_cut(value)}'"
    if isinstance(value, (list, Mapping)):
        return _cut(json.dumps(value, ensure_ascii=False, default=str))
    return _cut(as_text(value))


def _cut(text: str) -> str:
    return text if len(text) <= _LONGEST_SHOWN else f"{text[:_LONGEST_SHOWN]}…"


# ── As text ──────────────────────────────────────────────────────────────────


def as_text(value: Any) -> str:
    """Return one value as text, for a person or a later step."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, list):
        return "\n".join("- " + as_text(item).replace("\n", "\n  ") for item in value)
    if isinstance(value, Mapping):
        return ", ".join(f"{name}: {as_text(part)}" for name, part in value.items() if part is not None)
    return str(value)


def readable(results: Results, values: Mapping[str, Any]) -> str:
    """Return all of the values as one text, each with its name in front.

    A single text needs no name.
    """
    if [result.kind for result in results.values()] == ["text"]:
        return as_text(values.get(next(iter(results))))
    return "\n\n".join(
        _with_name(name, values[name]) for name in results if values.get(name) is not None
    )


def _with_name(name: str, value: Any) -> str:
    text = as_text(value)
    if isinstance(value, list):
        return f"{name}:\n{text}" if value else f"{name}: none"
    return f"{name}:\n\n{text}" if "\n" in text else f"{name}: {text}"

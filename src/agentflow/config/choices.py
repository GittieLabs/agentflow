"""The settings of a choice: a step that sends a run down one path or several."""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agentflow.results import RESULTS, Mistakes, joined

Value = bool | int | float | str
Place = tuple[Any, ...]

_NOT_IN_A_CHOICE = (
    "agent", "handler", "foreach", "inputs", "next", "mode", "on_error", "onError",
)
_WHERE = "Name a step, or write [] to end there."


class Rule(BaseModel):
    """What a value has to be for a path to be taken. It has one test besides ``value``."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    value: str  # Where it comes from, such as "sort.artifacts.team"
    is_: list[Value] | None = Field(default=None, alias="is")
    is_not: list[Value] | None = None
    above: float | None = None
    at_least: float | None = None
    below: float | None = None
    at_most: float | None = None
    contains: str | None = None
    has_items: bool | None = None
    left_out: bool | None = None

    @property
    def test(self) -> tuple[str, Any]:
        """Return the name of its test, and what that compares with."""
        return next(
            (name.rstrip("_"), value) for name, value in self
            if name != "value" and value is not None
        )


class ChoicePath(BaseModel):
    """Where a run goes if every rule fits."""

    model_config = ConfigDict(extra="forbid")

    name: str = ""
    when: list[Rule]
    to: list[str]


def read_choice(settings: Mapping[str, Any]) -> dict[str, Any]:
    """Return a step's settings with those of a choice in their long form.

    Raises:
        ValidationError: with every mistake, and where it is.
    """
    read = dict(settings)
    mistakes = Mistakes(RESULTS)
    if read.get("choose") is None:
        for name in ("paths", "otherwise"):
            if read.get(name) is not None and not (name == "paths" and read[name] == []):
                mistakes.add((name,), f"Only a choice has '{name}'.", "Add choose: first, or remove it.")
    else:
        if read["choose"] not in ("first", "every"):
            mistakes.add(("choose",), "This has to be 'first' or 'every'.",
                         "Use first for the first path that fits, or every for all that do.")
        for name in _NOT_IN_A_CHOICE:
            if read.get(name) is not None:
                mistakes.add((name,), f"A choice can't have '{name}'.",
                             "Remove it, or put it in a step of its own.")
        read["paths"] = _read_paths(read.get("paths"), mistakes)
        read["otherwise"] = _read_places(
            read.get("otherwise"), ("otherwise",), "Choose where it goes otherwise.", mistakes)
    if mistakes.found:
        raise ValidationError.from_exception_data("choice", mistakes.found)
    return read


def _read_paths(given: Any, mistakes: Mistakes) -> list[Any]:
    if given is None or given == []:
        mistakes.add(("paths",), "A choice needs at least one path.",
                     "Add one, with its rules under when and a step under to.")
        return []
    if not isinstance(given, list):
        mistakes.add(("paths",), "This can't be read.", "Write a list of paths.")
        return []
    return [_read_path(path, ("paths", number), mistakes) for number, path in enumerate(given)]


def _read_path(given: Any, place: Place, mistakes: Mistakes) -> Any:
    if isinstance(given, ChoicePath):
        return given
    if not isinstance(given, Mapping):
        mistakes.add(place, "This path can't be read.", "Give it rules under when, and a step under to.")
        return given
    for name in given:
        if name not in ChoicePath.model_fields:
            mistakes.add((*place, str(name)), f"'{name}' isn't a setting of a path.",
                         f"Use {joined(ChoicePath.model_fields, 'or')}.")
    name = given.get("name")
    if name is not None and not isinstance(name, str):
        mistakes.add((*place, "name"), "A name has to be text.", "Put quotes around it.")
    when = given.get("when")
    if isinstance(when, Mapping):
        when = [when]
    if not isinstance(when, list) or not when:
        mistakes.add((*place, "when"), "This path has no rule, so nobody can tell when to take it.",
                     "Add one under when.")
        when = []
    return {
        "name": name or "",
        "when": [_read_rule(rule, (*place, "when", at), mistakes) for at, rule in enumerate(when)],
        "to": _read_places(given.get("to"), (*place, "to"), "Choose where this path goes.", mistakes),
    }


def _read_places(given: Any, place: Place, missing: str, mistakes: Mistakes) -> list[str]:
    if given is None:
        mistakes.add(place, missing, _WHERE)
        return []
    places = given if isinstance(given, list) else [given]
    if not all(isinstance(name, str) and name for name in places):
        mistakes.add(place, "These have to be names of steps.", _WHERE)
        return []
    return places


def _read_rule(given: Any, place: Place, mistakes: Mistakes) -> Any:
    if isinstance(given, Rule):
        return given
    if not isinstance(given, Mapping):
        mistakes.add(place, "This rule can't be read.", "Write it as value and is, for example.")
        return given
    value = given.get("value")
    if not isinstance(value, str) or not value.strip():
        mistakes.add((*place, "value"), "This rule doesn't say what to look at.",
                     "Use a result of an earlier step, such as sort.artifacts.team.")
    others = {str(name): what for name, what in given.items() if name != "value"}
    unknown = [name for name in others if name not in _READ]
    for name in unknown:
        mistakes.add((*place, name), f"'{name}' isn't a rule.", f"Use {joined(_READ, 'or')}.")
    tests = {name: what for name, what in others.items() if what is not None and name in _READ}
    if not tests and not unknown:
        mistakes.add(place, "This rule doesn't say what to look for.", f"Add {joined(_READ, 'or')}.")
    if len(tests) > 1:
        mistakes.add(place, f"A rule can have only one of {joined(tests)}.",
                     "Put the others in rules of their own.")
    return {"value": value, **{
        name: _READ[name](what, (*place, name), mistakes) for name, what in tests.items()}}


def _values(given: Any, place: Place, mistakes: Mistakes) -> Any:
    values = given if isinstance(given, list) else [given]
    if not values:
        mistakes.add(place, "This needs at least one value.", "Add one.")
    elif not all(isinstance(value, (bool, int, float, str)) for value in values):
        mistakes.add(place, "This has to be text, a number, or yes or no.", "Put quotes around it.")
    return values


def _number(given: Any, place: Place, mistakes: Mistakes) -> Any:
    if isinstance(given, bool) or not isinstance(given, (int, float)) or not math.isfinite(given):
        mistakes.add(place, "Write a number.", "Don't put quotes around it.")
    return given


def _text(given: Any, place: Place, mistakes: Mistakes) -> Any:
    if not isinstance(given, str) or not given.strip():
        mistakes.add(place, "Write the text to find.", "Put quotes around it.")
    return given


def _yes_or_no(given: Any, place: Place, mistakes: Mistakes) -> Any:
    if not isinstance(given, bool):
        mistakes.add(place, "This has to be yes or no.", "Don't put quotes around it.")
    return given


def _yes(given: Any, place: Place, mistakes: Mistakes) -> Any:
    if given is not True:
        mistakes.add(place, "This can only be yes.", "Write left_out: yes, or remove this rule.")
    return given


_READ: dict[str, Callable[[Any, Place, Mistakes], Any]] = {
    "is": _values, "is_not": _values, "above": _number, "at_least": _number, "below": _number,
    "at_most": _number, "contains": _text, "has_items": _yes_or_no, "left_out": _yes,
}
TESTS: tuple[str, ...] = tuple(_READ)

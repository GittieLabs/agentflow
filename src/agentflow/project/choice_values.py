"""A choice as the page edits it, and back to settings.

What a person didn't change keeps the form it has in the file, such as one value
without a list around it, and settings that nobody knows stay where they are.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import asdict
from typing import Any

from agentflow.config.choices import TESTS
from agentflow.project.details import sendable, source_of

Refuse = Callable[[str], "str | None"]  # Says why some text isn't allowed
Same = Callable[[Any, Any], bool]

_NUMBERS = ("above", "at_least", "below", "at_most")
_SCALARS = (str, bool, int, float)
_TWICE = "This is chosen twice."


# ── From settings ────────────────────────────────────────────────────────────


def choice_of(node: Mapping[Any, Any]) -> dict[str, Any] | None:
    """Return what a choice's form shows, whatever mistakes are in it. None for other steps."""
    if node.get("choose") is None:
        return None
    return {
        "take": "every" if node["choose"] == "every" else "first",
        "paths": [_path_of(path) for path in _mappings(node.get("paths"))],
        "otherwise": _places(node.get("otherwise")),
    }


def others_of(node: Mapping[Any, Any]) -> dict[str, Any]:
    """Return the settings of a choice that its form can't show."""
    others = {}
    if node["choose"] not in ("first", "every"):
        others["choose"] = node["choose"]
    paths = node.get("paths")
    if paths is not None and len(_mappings(paths)) != (len(paths) if isinstance(paths, list) else -1):
        others["paths"] = paths
    return others


def leads_to(choice: Mapping[str, Any]) -> list[str]:
    places = [step for path in choice["paths"] for step in path["to"] or []]
    return list(dict.fromkeys([*places, *(choice["otherwise"] or [])]))


def _mappings(value: Any) -> list[dict[Any, Any]]:
    return [each for each in value if isinstance(each, dict)] if isinstance(value, list) else []


def _path_of(path: Mapping[Any, Any]) -> dict[str, Any]:
    name = path.get("name")
    return {
        "name": "" if name is None else str(name),
        "when": [_rule_of(rule) for rule in _rules(path)], "to": _places(path.get("to")),
        "others": sendable({key: each for key, each in path.items() if key not in ("name", "when", "to")}),
    }


def _rules(path: Mapping[Any, Any]) -> list[dict[Any, Any]]:
    when = path.get("when")
    return _mappings([when] if isinstance(when, dict) else when)


def _rule_of(rule: Mapping[Any, Any]) -> dict[str, Any]:
    test = next((name for name in TESTS if rule.get(name) is not None), "")
    given = rule.get(test)
    values = given if isinstance(given, list) else [given]
    value = rule.get("value")
    return {
        "source": asdict(source_of("", "" if value is None else str(value))), "test": test,
        "values": [] if test in ("", "left_out") else [_scalar(each) for each in values],
        "others": sendable({key: each for key, each in rule.items() if key not in ("value", test)}),
    }


def _scalar(value: Any) -> Any:
    fine = isinstance(value, _SCALARS) and not (isinstance(value, float) and not math.isfinite(value))
    return value if fine else str(value)


def _places(value: Any) -> list[str] | None:
    """Return where a path goes, or None if that isn't decided."""
    if value is None:
        return None
    return [str(name) for name in (value if isinstance(value, list) else [value])]


def rule_values(node: Mapping[Any, Any]) -> Iterator[tuple[tuple[Any, ...], Any]]:
    """Yield where each rule of a step says what it looks at, and what that is."""
    paths = node.get("paths")
    for number, path in enumerate(paths if isinstance(paths, list) else []):
        when = path.get("when") if isinstance(path, dict) else None
        if isinstance(when, dict):
            yield ("paths", number, "when", "value"), when.get("value")
        for at, rule in enumerate(when if isinstance(when, list) else []):
            if isinstance(rule, dict):
                yield ("paths", number, "when", at, "value"), rule.get("value")


# ── Checking ─────────────────────────────────────────────────────────────────


def can_read_choice(value: Any, now: Mapping[str, Any] | None) -> bool:
    """Whether this has the shape that the page sends."""
    known = [each["others"] for path in (now or {"paths": []})["paths"] for each in (path, *path["when"])]
    return (
        isinstance(value, dict) and set(value) == {"take", "paths", "otherwise"}
        and value["take"] in ("first", "every") and _are_places(value["otherwise"])
        and isinstance(value["paths"], list) and all(
            isinstance(path, dict) and set(path) == {"name", "when", "to", "others"}
            and isinstance(path["name"], str) and _are_places(path["to"])
            and (path["others"] == {} or path["others"] in known)
            and isinstance(path["when"], list) and all(_is_rule(rule, known) for rule in path["when"])
            for path in value["paths"])
    )


def _are_places(value: Any) -> bool:
    return value is None or isinstance(value, list) and all(isinstance(name, str) for name in value)


def _is_rule(rule: Any, known: Sequence[Any]) -> bool:
    return (
        isinstance(rule, dict) and set(rule) == {"source", "test", "values", "others"}
        and isinstance(rule["source"], dict) and isinstance(rule["source"].get("value"), str)
        and rule["test"] in ("", *TESTS) and isinstance(rule["values"], list)
        and all(isinstance(value, _SCALARS) for value in rule["values"])
        and (rule["test"] != "has_items" or [type(value) for value in rule["values"]] == [bool])
        and (rule["others"] == {} or rule["others"] in known)
    )


def wrong_in(
    now: Mapping[str, Any] | None, new: Mapping[str, Any], refuse: Refuse
) -> Iterator[tuple[str, str]]:
    """Yield each mistake in a readable choice: its setting, and what is wrong.

    What is in the file already isn't looked at, so that an old mistake doesn't stop a change
    elsewhere.
    """
    before = [_plain_path(path) for path in now["paths"]] if now else []
    if not new["paths"] and (now is None or now["paths"]):
        yield "paths", "Add at least one path."
    for number, path in enumerate(new["paths"]):
        if _plain_path(path) in before:
            continue
        place = f"paths.{number}"
        if why := refuse(path["name"]):
            yield f"{place}.name", why
        if not path["when"]:
            yield f"{place}.when", "Add a rule, so that it's clear when to take this path."
        for at, rule in enumerate(path["when"]):
            if why := _wrong_rule(rule, refuse):
                yield f"{place}.when.{at}", why
        if why := _wrong_places(path["to"], "Choose where this path goes.", refuse):
            yield f"{place}.to", why
    if now is None or new["otherwise"] != now["otherwise"] or new["otherwise"] is None:
        if why := _wrong_places(new["otherwise"], "Choose where it goes otherwise.", refuse):
            yield "otherwise", why


def _wrong_places(places: list[str] | None, missing: str, refuse: Refuse) -> str | None:
    if places is None:
        return missing
    if len(set(places)) < len(places):
        return _TWICE
    return next((why for name in places if (why := refuse(name))), None)


def _wrong_rule(rule: Mapping[str, Any], refuse: Refuse) -> str | None:
    test, values = rule["test"], rule["values"]
    if not rule["source"]["value"].strip():
        return "Choose what to look at."
    if not test:
        return "Choose how to compare it."
    for text in (rule["source"]["value"], *(value for value in values if isinstance(value, str))):
        if why := refuse(text):
            return why
    if test in _NUMBERS:
        fine = len(values) == 1 and isinstance(values[0], (int, float)) and not isinstance(values[0], bool)
        return None if fine and math.isfinite(values[0]) else "Write a number."
    empty = not values or any(isinstance(value, str) and not value.strip() for value in values)
    if test == "contains":
        return "Write the text to find." if empty or not isinstance(values[0], str) else None
    return "Choose or write what it has to be." if empty and test != "left_out" else None


# ── Comparing ────────────────────────────────────────────────────────────────


def is_same_choice(one: Mapping[str, Any] | None, other: Any) -> bool:
    return one is not None and can_read_choice(other, one) and _plain(one) == _plain(other)


def _plain(choice: Mapping[str, Any]) -> Any:
    return choice["take"], [_plain_path(path) for path in choice["paths"]], choice["otherwise"]


def _plain_path(path: Mapping[str, Any]) -> Any:
    return path["name"].strip(), [_plain_rule(rule) for rule in path["when"]], path["to"], repr(path["others"])


def _plain_rule(rule: Mapping[str, Any]) -> Any:
    values = [value if isinstance(value, bool) or not isinstance(value, float) or value % 1 else int(value)
              for value in rule["values"]]  # A browser doesn't tell 3.0 from 3
    return rule["source"]["value"], rule["test"], repr(values), repr(rule["others"])


def likeness(one: Mapping[str, Any], other: Mapping[str, Any]) -> int:
    """Count what two paths or rules share, so that one that was changed is told from one that was removed."""
    shared = 1
    for name in one.keys() & other.keys():
        now, new = one[name], other[name]
        if now and now == new:
            shared += 2
        elif name == "when":
            rules = now if isinstance(now, list) else [now]
            shared += sum(rule in rules for rule in (new if isinstance(new, list) else [new]))
    return shared


def pair(
    now: Sequence[Any], new: Sequence[Any], same: Same, alike: Callable[[Any, Any], int],
) -> list[int | None]:
    """Say which old item each new one is: the same one, or else the one most alike. 0 is not alike at all."""
    free = list(range(len(now)))
    found: list[int | None] = [None] * len(new)
    for place, item in enumerate(new):
        found[place] = next((number for number in free if same(now[number], item)), None)
        if found[place] is not None:
            free.remove(found[place])
    left = [place for place in range(len(new)) if found[place] is None]
    scores = ((alike(now[number], new[place]), place, number) for place in left for number in free)
    for score, place, number in sorted(scores, key=lambda each: (-each[0], *each[1:])):
        if score and found[place] is None and number in free:
            found[place] = number
            free.remove(number)
    return found


# ── To settings ──────────────────────────────────────────────────────────────


def put_choice(node: dict[Any, Any], now: Mapping[str, Any] | None, new: Mapping[str, Any]) -> None:
    """Change a step's settings to those of a choice that has been checked."""
    if now is None or new["take"] != now["take"]:
        node["choose"] = new["take"]
    old = _mappings(node.get("paths")) if now else []
    before = now["paths"] if now else []
    if [_plain_path(path) for path in new["paths"]] != [_plain_path(path) for path in before] or now is None:
        places = pair(before, new["paths"], lambda one, other: _plain_path(one) == _plain_path(other),
                      likeness)
        node["paths"] = [
            _path(path, old[place], before[place]) if place is not None else _path(path, {}, None)
            for path, place in zip(new["paths"], places)
        ]
    if now is None or new["otherwise"] != now["otherwise"]:
        node["otherwise"] = _written_places(new["otherwise"], node.get("otherwise"))


def _path(path: Mapping[str, Any], old: Mapping[Any, Any], was: Mapping[str, Any] | None) -> dict[Any, Any]:
    """Return a path's settings. Those it had stay first, in their order."""
    if was and _plain_path(path) == _plain_path(was):
        return dict(old)
    made: dict[Any, Any] = {}
    if name := path["name"].strip():
        made["name"] = old["name"] if was and name == was["name"].strip() else name
    rules = _rules(old)
    before = was["when"] if was else []
    if was and [_plain_rule(rule) for rule in path["when"]] == [_plain_rule(rule) for rule in before]:
        made["when"] = old.get("when")
    else:
        places = pair(before, path["when"], lambda one, other: _plain_rule(one) == _plain_rule(other),
                      lambda one, other: one["source"]["value"] == other["source"]["value"])
        when = [_rule(rule, rules[place], before[place]) if place is not None else _rule(rule, {}, None)
                for rule, place in zip(path["when"], places)]
        made["when"] = when[0] if isinstance(old.get("when"), dict) and len(when) == 1 else when
    made["to"] = old["to"] if was and path["to"] == was["to"] else _written_places(path["to"], old.get("to"))
    return _in_order({**made, **(_raw(old, path["others"]))}, old)


def _rule(rule: Mapping[str, Any], old: Mapping[Any, Any], was: Mapping[str, Any] | None) -> dict[Any, Any]:
    if was and _plain_rule(rule) == _plain_rule(was):
        return dict(old)
    test, values = rule["test"], rule["values"]
    made: dict[Any, Any] = {"value": rule["source"]["value"]}
    if test == "left_out":
        made[test] = True
    elif test in ("is", "is_not"):
        alone = len(values) == 1 and was is not None and not isinstance(old.get(was["test"]), list)
        made[test] = values[0] if alone else values
    else:
        made[test] = values[0]
    return _in_order({**made, **_raw(old, rule["others"])}, old)


def _raw(old: Mapping[Any, Any], others: Mapping[str, Any]) -> dict[Any, Any]:
    """Return settings that nobody knows as the file has them, not as they were sent."""
    kept = {key: value for key, value in old.items() if str(key) in others}
    return {**others, **kept} if {str(key) for key in kept} != set(others) else kept


def _in_order(made: dict[Any, Any], old: Mapping[Any, Any]) -> dict[Any, Any]:
    return {name: made[name] for name in [*(name for name in old if name in made), *made]}


def _written_places(places: list[str], old: Any) -> Any:
    return places[0] if len(places) == 1 and not isinstance(old, list) else places

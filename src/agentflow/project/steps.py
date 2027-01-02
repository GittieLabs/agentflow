"""The steps of a workflow as the page edits them, and back to settings.

The page sends only what changed, by step, so that its changes can also be made to
a newer version of the file.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

from agentflow.project.choice_values import (
    can_read_choice,
    choice_of,
    is_same_choice,
    leads_to,
    others_of,
    put_choice,
    wrong_in,
)
from agentflow.project.describe import WHEN
from agentflow.project.details import Source, source_of
from agentflow.project.settings_text import CantEdit
from agentflow.workflow.node import is_plain_text

__all__ = ["SETTINGS", "Source", "StepProblem", "StepValues", "apply_steps", "steps_of"]

STEP_FIELDS = (
    "id", "agent", "handler", "inputs", "repeats", "next", "when", "stops_run", "choice",
)
SETTINGS = {"repeats": "foreach", "when": "mode", "stops_run": "on_error", "choice": "choose"}  # Others match
_WITH_A_FIELD = ("id", "agent", "handler", "inputs", "foreach", "next")
_OF_A_CHOICE = ("choose", "paths", "otherwise")
_MODES = {when: mode for mode, when in WHEN.items() if mode != "sync"}  # It needs no setting
_UNUSED = "inputs that aren't used"
_NAME = re.compile(r"[^\W_][\w-]{0,59}")
_LIST_NAME = "Give the name of the list that the step makes, without full stops."
_UNREADABLE = "This change couldn't be read."

Refuse = Callable[[str], "str | None"]  # Says why some text isn't allowed


@dataclass(frozen=True)
class StepValues:
    """One step, as its form shows it."""

    id: str
    agent: str | None
    handler: str | None
    inputs: list[Source]
    repeats: Source | None
    next: list[str]
    when: str  # One of WHEN
    stops_run: bool
    others: dict[str, Any] = field(default_factory=dict)  # Settings that have no field
    choice: dict[str, Any] | None = None  # Of a choice: see choice_values


class StepProblem(Exception):
    """Changes that can't be made: each step, setting and what is wrong."""

    def __init__(self, problems: list[tuple[str, str, str]]) -> None:
        super().__init__(problems[0][2])
        self.problems = problems


class _Wrong(Exception):
    def __init__(self, setting: str, message: str) -> None:
        super().__init__(message)
        self.setting, self.message = setting, message


# ── From settings ────────────────────────────────────────────────────────────


def steps_of(nodes: Any) -> list[StepValues]:
    """Return the steps in a workflow's settings, whatever mistakes are in them.

    Raises:
        CantEdit: if they can't be told apart.
    """
    nodes = [] if nodes is None else nodes
    if not isinstance(nodes, list) or not all(isinstance(node, dict) for node in nodes):
        raise CantEdit("The steps can't be read.")
    later = {name for node in nodes for name in _next(node)}
    steps = [_step_of(node, str(node.get("id", "")) not in later) for node in nodes]
    names = [step.id for step in steps]
    for name in names:
        if names.count(name) > 1:
            raise CantEdit(f"Two steps are called '{name}'.")
    return steps


def _step_of(node: dict[Any, Any], is_first: bool) -> StepValues:
    if choice := choice_of(node):
        unknown = {str(name): value for name, value in node.items() if name not in ("id", *_OF_A_CHOICE)}
        return StepValues(
            id=str(node.get("id", "")), agent=None, handler=None, inputs=[], repeats=None,
            next=leads_to(choice), when="ready", stops_run=True,
            others={**unknown, **others_of(node)}, choice=choice,
        )
    others = {
        str(name): value for name, value in node.items()
        if name not in (*_WITH_A_FIELD, "mode", "on_error", "onError")
    }
    mode = node.get("mode", "sync")
    when = WHEN.get(mode) if isinstance(mode, str) else None
    if when is None:
        others["mode"] = mode
    given = node.get("inputs")
    inputs = given if isinstance(given, dict) else {}
    if "message" in inputs and len(inputs) > 1:
        others[_UNUSED] = {str(k): v for k, v in inputs.items() if k != "message"}
        inputs = {"message": inputs["message"]}
    sources = [source_of(str(name), str(value)) for name, value in inputs.items()]
    repeats = node.get("foreach")
    return StepValues(
        id=str(node.get("id", "")), agent=_text(node.get("agent")),
        handler=_text(node.get("handler")),
        inputs=sources or ([Source("message", "", "__initial__")] if is_first else []),
        repeats=source_of("", str(repeats)) if repeats else None,
        next=_next(node), when=when or "turn",
        stops_run=node.get(_on_error(node)) == "abort", others=others,
    )


def _text(value: Any) -> str | None:
    return None if value is None else str(value)


def _next(node: dict[Any, Any]) -> list[str]:
    if choice := choice_of(node):
        return leads_to(choice)
    found = node.get("next")
    return [str(name) for name in (found if isinstance(found, list) else [found] if found else [])]


def _on_error(node: Mapping[Any, Any]) -> str:
    return "onError" if "onError" in node else "on_error"


# ── To settings ──────────────────────────────────────────────────────────────


def apply_steps(
    nodes: Any, changes: Mapping[str, Any], refuse: Refuse = lambda text: None
) -> list[tuple[int | None, dict[Any, Any]]]:
    """Return a workflow's steps with some changes made, as ``change_steps`` takes them.

    Args:
        changes: ``changed`` has new values by step, ``added`` has new steps, each with the
            step it comes ``after``, and ``removed`` has names. Steps are named as the
            file has them in ``changed`` and ``removed``, and by their new names elsewhere.

    Raises:
        CantEdit: if the file's steps can't be told apart.
        StepProblem: if the changes aren't allowed.
    """
    steps = steps_of(nodes)
    changed, added, removed = _read(changes)
    here = {step.id for step in steps}
    if gone := [name for name in changed if name not in here]:  # Removing one twice is fine
        raise StepProblem([
            (name, "", f"The step '{name}' isn't in this workflow any more.") for name in gone
        ])

    problems: list[tuple[str, str, str]] = []
    result: list[tuple[int | None, dict[Any, Any]]] = []

    def work_out(place: int | None, node: dict[Any, Any], now: StepValues, new: Any) -> tuple[
        int | None, dict[Any, Any]
    ]:
        name = str(new.get("id", now.id) or "")
        for setting, message in _problems(now, new, refuse):
            problems.append((name, setting, message))
        return place, node if problems else _changed(node, now, new)

    for place, step in enumerate(steps):
        if step.id not in removed:
            result.append(work_out(place, nodes[place], step, changed.get(step.id, {})))
    for new in added:
        after = new["after"]
        fields = {name: value for name, value in new.items() if name != "after"}
        fields.setdefault("id", "")
        fields.setdefault("stops_run", True)
        # Its name differs from any that is given, so that an empty one is noticed
        blank = StepValues("\n", None, None, [], None, [], False, False)
        names = [str(node.get("id", "")) for _, node in result]
        at = 0 if after is None else names.index(after) + 1 if after in names else len(names)
        result.insert(at, work_out(None, {}, blank, fields))

    renamed = {name: str(new["id"]) for name, new in changed.items() if new.get("id")}
    result = [(place, _follow(node, renamed, removed)) for place, node in result]
    names = [str(node.get("id", "")) for _, node in result]
    for (place, node), name in zip(result, names):
        if not problems and names.count(name) > 1 and (place is None or name != steps[place].id):
            problems.append((name, "id", "Another step has this name."))
    if problems:
        raise StepProblem(problems)
    return result


def _read(changes: Mapping[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    changed, added, removed = (
        changes.get("changed", {}), changes.get("added", []), changes.get("removed", []),
    )
    fine = (
        set(changes) <= {"changed", "added", "removed"}
        and isinstance(changed, dict) and isinstance(added, list) and isinstance(removed, list)
        and all(isinstance(new, dict) and set(new) <= set(STEP_FIELDS) for new in changed.values())
        and all(
            isinstance(new, dict) and set(new) <= {*STEP_FIELDS, "after"}
            and isinstance(new.setdefault("after", None), (str, type(None))) for new in added
        )
        and all(isinstance(name, str) for name in removed)
    )
    if not fine:
        raise StepProblem([("", "", _UNREADABLE)])
    return changed, added, removed


def _problems(now: StepValues, new: Mapping[str, Any], refuse: Refuse) -> list[tuple[str, str]]:
    """Return what is wrong with a step's new values, by setting."""
    problems = []
    if "choice" in new or now.choice:
        return _choice_problems(now, new, refuse)
    for name in STEP_FIELDS:
        if name in new and not _is_same(now, name, new[name]):
            try:
                _CHECKS[name](now, new[name], refuse)
            except _Wrong as exc:
                problems.append((exc.setting, exc.message))
    if not problems and {"agent", "handler"} & set(new) and not any(_does(now, new)):
        problems.append(("agent", "Choose an agent or a Python function."))
    return problems


def _choice_problems(
    now: StepValues, new: Mapping[str, Any], refuse: Refuse
) -> list[tuple[str, str]]:
    """Return what is wrong with a choice. It has no other fields than its name."""
    is_new = now.id == "\n"
    choice = new.get("choice", now.choice)
    odd = not is_new and any(
        name in new and not _is_same(now, name, new[name])
        for name in STEP_FIELDS if name not in ("id", "choice", "next")
    )
    if odd or not (is_new or now.choice) or not can_read_choice(choice, now.choice):
        return [("choose", _UNREADABLE)]
    problems = []
    if "id" in new and new["id"] != now.id:
        try:
            _check_name(now, new["id"], refuse)
        except _Wrong as exc:
            problems.append((exc.setting, exc.message))
    if "choice" in new and not is_same_choice(now.choice, choice):
        problems += wrong_in(now.choice, choice, refuse)
    return problems


def _is_same(now: StepValues, name: str, value: Any) -> bool:
    if name == "inputs" and isinstance(value, list):
        return [_written(source) for source in now.inputs] == [
            (source.get("name"), source.get("value")) if isinstance(source, dict) else None
            for source in value
        ]
    if name == "repeats" and isinstance(value, dict):
        return now.repeats is not None and now.repeats.value == value.get("value")
    return bool(getattr(now, name) == value)


def _written(source: Source) -> tuple[str, str]:
    return source.name, source.value


def _does(now: StepValues, new: Mapping[str, Any]) -> tuple[str | None, str | None]:
    """Return a step's agent and function. Choosing one takes the other away."""
    agent, handler = new.get("agent", now.agent), new.get("handler", now.handler)
    if new.get("handler") and not new.get("agent"):
        agent = None
    elif new.get("agent") and not new.get("handler"):
        handler = None
    return agent or None, handler or None


# ── Checking values ──────────────────────────────────────────────────────────


def _check_name(now: StepValues, value: Any, refuse: Refuse) -> None:
    if not value:
        raise _Wrong("id", "Give this step a name.")
    if not isinstance(value, str) or not _NAME.fullmatch(value):
        raise _Wrong("id", (
            "Use up to 60 letters, numbers, '-' and '_', starting with a letter or number. "
            "Spaces aren't allowed."
        ))
    _check_text("id", value, refuse)


def _check_does(setting: str) -> Callable[[StepValues, Any, Refuse], None]:
    def check(now: StepValues, value: Any, refuse: Refuse) -> None:
        if value is not None:
            _check_text(setting, value, refuse)

    return check


def _check_next(now: StepValues, value: Any, refuse: Refuse) -> None:
    if not isinstance(value, list) or not all(isinstance(name, str) for name in value):
        raise _Wrong("next", _UNREADABLE)
    if len(set(value)) < len(value):
        raise _Wrong("next", "This is chosen twice.")
    for name in value:
        _check_text("next", name, refuse)


def _check_switch(setting: str) -> Callable[[StepValues, Any, Refuse], None]:
    def check(now: StepValues, value: Any, refuse: Refuse) -> None:
        if not isinstance(value, bool):
            raise _Wrong(setting, _UNREADABLE)

    return check


def _check_when(now: StepValues, value: Any, refuse: Refuse) -> None:
    if value not in list(WHEN.values()):
        raise _Wrong("mode", _UNREADABLE)


def _check_repeats(now: StepValues, value: Any, refuse: Refuse) -> None:
    if value is None:
        return
    if not isinstance(value, dict) or not isinstance(value.get("value"), str):
        raise _Wrong("foreach", _UNREADABLE)
    _check_text("foreach", value["value"], refuse)
    parts = value["value"].split(".")
    follows = now.repeats and now.repeats.value.partition(".")[2] == ".".join(parts[1:])
    if not follows and not (_names_a_list(parts) and parts[0]):
        raise _Wrong("foreach", _LIST_NAME)


def _check_inputs(now: StepValues, value: Any, refuse: Refuse) -> None:
    if not isinstance(value, list) or not all(
        isinstance(source, dict) and isinstance(source.get("name"), str)
        and isinstance(source.get("value"), str)
        and isinstance(source.get("step"), (str, type(None))) for source in value
    ):
        raise _Wrong("inputs", _UNREADABLE)
    names = [source["name"].strip() for source in value]
    before = {_written(source) for source in now.inputs}
    kept = {source.value.partition(".")[2] for source in now.inputs if source.step is not None}
    for name, source in zip(names, value):
        setting = f"inputs.{name}" if name else "inputs"
        if not name or len(name.splitlines()) > 1:
            raise _Wrong("inputs", "Give each part a name.")
        if names.count(name) > 1:
            raise _Wrong(setting, "This name is used twice.")
        if name == "message" and len(value) > 1:
            raise _Wrong(setting, "Only 'message' would be used. Give this part another name.")
        _check_text(setting, name, refuse)
        _check_text(setting, source["value"], refuse)
        if (source["name"], source["value"]) not in before:
            _check_source(setting, source["value"], source.get("step"), len(value) == 1, kept)


def _check_source(
    setting: str, value: str, step: str | None, alone: bool, kept: set[str]
) -> None:
    if step is None:
        if not value.strip():
            raise _Wrong(setting, "Write what this step should receive.")
        if not is_plain_text(value):
            raise _Wrong(setting, (
                f"A run would look for a step called '{value.split('.')[0]}'. Put it in a "
                f"sentence, such as: Use {value}"
            ))
        return
    if step == "__initial__" and not value and alone:
        return
    parts = value.split(".")
    if len(parts) < 2 or parts[0] != step:
        raise _Wrong(setting, "Choose where this comes from.")
    if parts[1:] != ["text"] and ".".join(parts[1:]) not in kept and not _names_a_list(parts):
        raise _Wrong(setting, _LIST_NAME.replace("list", "list or result"))


def _names_a_list(parts: list[str]) -> bool:
    return len(parts) == 3 and parts[1] == "artifacts" and bool(parts[2].strip())


def _check_text(setting: str, value: Any, refuse: Refuse) -> None:
    if not isinstance(value, str):
        raise _Wrong(setting, _UNREADABLE)
    if why := refuse(value):
        raise _Wrong(setting, why)


_CHECKS: dict[str, Callable[[StepValues, Any, Refuse], None]] = {
    "id": _check_name, "agent": _check_does("agent"), "handler": _check_does("handler"),
    "inputs": _check_inputs, "repeats": _check_repeats, "next": _check_next,
    "when": _check_when, "stops_run": _check_switch("on_error"),
}


# ── Writing ──────────────────────────────────────────────────────────────────


def _changed(node: dict[Any, Any], now: StepValues, new: Mapping[str, Any]) -> dict[Any, Any]:
    """Return a step's settings with its changed values, which have been checked."""
    node = dict(node)

    def put(name: str, value: Any) -> None:
        if value in (None, [], {}):
            node.pop(name, None)
        else:
            node[name] = value

    differs = {
        name: new[name] for name in STEP_FIELDS
        if name in new and not _is_same(now, name, new[name])
    }
    if "id" in differs:
        put("id", differs["id"])
    if "choice" in new:
        if not is_same_choice(now.choice, new["choice"]):
            put_choice(node, now.choice, new["choice"])
        return node
    if now.choice:
        return node
    if "agent" in differs or "handler" in differs:
        agent, handler = _does(now, new)
        does, other = ("agent", "handler") if agent else ("handler", "agent")
        if other in node and does not in node:  # Takes its place
            node = {does if name == other else name: value for name, value in node.items()}
        put(does, agent or handler)
        put(other, None)
    if "repeats" in differs:
        put("foreach", differs["repeats"] and differs["repeats"]["value"])
    if "when" in differs:
        put("mode", _MODES.get(differs["when"]))
    if "inputs" in differs:
        put("inputs", _inputs(now, differs["inputs"]))
    if "next" in differs:
        following = differs["next"]
        as_text = len(following) == 1 and not isinstance(node.get("next"), list)
        put("next", following[0] if as_text else following)
    if "stops_run" in differs:
        put(_on_error(node), "abort" if differs["stops_run"] else None)
    return node


def _follow(
    node: dict[Any, Any], renamed: Mapping[str, str], removed: Collection[str]
) -> dict[Any, Any]:
    """Keep inputs that aren't used, and so aren't shown, leading to steps that exist."""
    inputs = node.get("inputs")
    if not isinstance(inputs, dict) or "message" not in inputs or len(inputs) < 2:
        return node
    kept = {}
    for name, value in inputs.items():
        step = source_of(str(name), str(value)).step if name != "message" else None
        if step is not None and step in removed:
            continue
        if step is not None and step in renamed:
            value = renamed[step] + str(value)[len(step):]
        kept[name] = value
    return node if kept == inputs else {**node, "inputs": kept}


def _inputs(now: StepValues, sources: list[dict[str, Any]]) -> dict[str, str]:
    if len(sources) == 1 and not sources[0]["value"]:
        return {}  # A first step receives the run's message without being told to
    inputs = {source["name"].strip(): source["value"] for source in sources}
    return {**inputs, **now.others.get(_UNUSED, {})} if list(inputs) == ["message"] else inputs

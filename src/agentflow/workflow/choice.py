"""Deciding a choice: which of its paths a run takes, why, and how to say so.

web/src/choice.ts has the same words for the page. tests/data/choice_words.json
tests both.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from typing import Any

from agentflow.config.choices import ChoicePath, Rule
from agentflow.config.schemas import WorkflowNode
from agentflow.results import as_text, joined
from agentflow.types import NodeOutput
from agentflow.workflow.node import is_plain_text

OTHERWISE = "otherwise"
_LONGEST_SHOWN = 80

# The tests that suit each kind of result. Nobody knows the kind under ""
SUITABLE: dict[str, tuple[str, ...]] = {
    "choice": ("is", "is_not", "left_out"),
    "yes or no": ("is", "left_out"),
    "number": ("is", "above", "at_least", "below", "at_most", "left_out"),
    "text": ("is", "contains", "left_out"),
    "list": ("has_items", "left_out"),
    "": ("is", "is_not", "above", "at_least", "below", "at_most", "contains", "has_items", "left_out"),
}
_COMPARES = {
    "above": ("above", lambda value, limit: value > limit),
    "at_least": ("at least", lambda value, limit: value >= limit),
    "below": ("below", lambda value, limit: value < limit),
    "at_most": ("at most", lambda value, limit: value <= limit),
}


class Undecided(ValueError):
    """A choice that can't be made. The message is for people."""


@dataclass(frozen=True)
class Decision:
    """Which way a run goes."""

    paths: list[str]  # What each one that fits is called. Empty if none did
    to: list[str]
    why: str

    @property
    def text(self) -> str:
        return f"Took {joined(self.paths or [OTHERWISE])}"


def decide(
    node: WorkflowNode, outputs: Mapping[str, NodeOutput], skipped: Collection[str] = (),
    hide: Callable[[str], str] = str,
) -> Decision:
    """Decide which of a choice's paths to take.

    Args:
        outputs: What earlier steps gave back.
        skipped: Steps that weren't on a chosen path. Everything of theirs is left out.
        hide: Takes keys out of a value before it is cut short, as part of one isn't recognized.

    Raises:
        Undecided: if a value isn't known, or a rule can't judge it.
    """
    asked = {rule.value for path in node.paths for rule in path.when if rule.test[0] == "left_out"}
    seen: dict[str, Any] = {}

    def fits(rule: Rule) -> bool:
        if rule.value not in seen:
            seen[rule.value] = _value(rule.value, outputs, skipped, rule.value in asked)
        return _fits(rule, seen[rule.value], hide)

    taken: list[ChoicePath] = []
    for path in node.paths:
        if all(fits(rule) for rule in path.when):
            taken.append(path)
            if node.choose == "first":
                break
    if not taken:
        said = dict.fromkeys(_said(value, seen[value], hide) for value in seen)
        return Decision([], list(node.otherwise or []), f"No path fits: {', '.join(said)}")
    why = dict.fromkeys(
        _said(rule.value, seen[rule.value], hide) for path in taken for rule in path.when)
    return Decision(
        [label_of(path) for path in taken],
        list(dict.fromkeys(step for path in taken for step in path.to)), " and ".join(why),
    )


def _value(
    reference: str, outputs: Mapping[str, NodeOutput], skipped: Collection[str], may_be_missing: bool
) -> Any:
    """Return what a rule looks at, or None if it was left out."""
    if is_plain_text(reference):
        raise Undecided(f"A rule doesn't say what to look at: '{reference}' isn't a step's output.")
    step, field, *names = reference.split(".")
    if step in skipped:
        return None
    output = outputs.get(step)
    if output is None:
        raise Undecided(f"'{step}' hasn't run, so this choice can't be made.")
    if output.metadata.get("error"):
        raise Undecided(f"'{step}' failed, so this choice can't be made.")
    if field != "artifacts" or not names:
        return output.text
    if names[0] not in output.artifacts and names[0] not in (output.returns or ()) and not may_be_missing:
        raise Undecided(f"'{step}' didn't give back '{names[0]}'.")
    return output.artifacts.get(names[0])


def _fits(rule: Rule, value: Any, hide: Callable[[str], str]) -> bool:
    test, wanted = rule.test
    if test == "left_out" or value is None:
        return test == "left_out" and value is None
    if test == "has_items":
        if not isinstance(value, list):
            raise _unsuitable(rule, value, "isn't a list", hide)
        return bool(value) == wanted
    if test in _COMPARES:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise _unsuitable(rule, value, "isn't a number", hide)
        return bool(_COMPARES[test][1](value, wanted))
    if isinstance(value, (list, Mapping)):
        why = "is a list" if isinstance(value, list) else "has several parts"
        raise _unsuitable(rule, value, why, hide)
    if test == "contains":
        return _plain(wanted) in _plain(value)
    return (_plain(value) in map(_plain, wanted)) == (test == "is")


def _plain(value: Any) -> str:
    return as_text(value).strip().casefold()


def _unsuitable(rule: Rule, value: Any, why: str, hide: Callable[[str], str]) -> Undecided:
    return Undecided(f"'{_name_of(rule.value)}' was '{_short(value, hide)}', which {why}.")


def _short(value: Any, hide: Callable[[str], str]) -> str:
    text = " ".join(hide(as_text(value)).split())
    return text if len(text) <= _LONGEST_SHOWN else f"{text[:_LONGEST_SHOWN - 1]}…"


def _name_of(reference: str) -> str:
    step, field, *names = reference.split(".") + [""]
    if step == "__initial__":
        return "the message"
    return names[0] if field == "artifacts" and names[0] else f"the output of {step}"


def _said(reference: str, value: Any, hide: Callable[[str], str]) -> str:
    name = _name_of(reference)
    if value is None:
        return f"{name} was left out"
    if isinstance(value, list):
        return f"{name} had {len(value) or 'no'} item{'' if len(value) == 1 else 's'}"
    return f"{name} was {_short(value, hide) or 'empty'}"


# ── Words ────────────────────────────────────────────────────────────────────


def label_of(path: ChoicePath) -> str:
    """Return a path's name, or its rules in short."""
    return path.name or " and ".join(words_for(rule) for rule in path.when)


def words_for(rule: Rule) -> str:
    """Return a rule in a few words, as they stand on a line of the diagram."""
    test, wanted = rule.test
    name = _name_of(rule.value)
    if test == "left_out":
        return f"no {name.removeprefix('the ')}"
    if test == "has_items":
        return f"has {'' if wanted else 'no '}{name}"
    if test == "contains":
        return f"contains “{wanted}”"
    if test in _COMPARES:
        return f"{name} is {_COMPARES[test][0]} {as_text(wanted)}"
    values = [as_text(value) for value in wanted]
    # A word says enough by itself. Nobody could tell what "3" or "yes" is about
    alone = all(isinstance(value, str) and value.lower() not in ("yes", "no") for value in wanted)
    return f"{'' if alone else f'{name} is '}{'' if test == 'is' else 'not '}{' or '.join(values)}"


def told(rule: Rule) -> str:
    """Return a rule as a sentence, for a list of them."""
    test, wanted = rule.test
    name = _name_of(rule.value)
    if test == "left_out":
        return f"{name} was left out"
    if test == "has_items":
        return f"{name} has {'items' if wanted else 'no items'}"
    if test == "contains":
        return f"{name} contains “{wanted}”"
    if test in _COMPARES:
        return words_for(rule)
    return f"{name} is {'' if test == 'is' else 'not '}{' or '.join(map(as_text, wanted))}"


def lines_of(node: WorkflowNode) -> list[dict[str, Any]]:
    """Return the steps that a choice can lead to, each with what its line says."""
    labels: dict[str, list[str]] = {}
    for path in node.paths:
        for step in path.to:
            labels.setdefault(step, []).append(label_of(path))
    for step in node.otherwise or []:
        labels.setdefault(step, []).append(OTHERWISE)
    return [
        {"to": step, "label": " or ".join(dict.fromkeys(said))} for step, said in labels.items()]

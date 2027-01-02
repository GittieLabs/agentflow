"""Choosing where a message goes.

There are two levels: the domains, and then what is in the chosen one. At each, the
first rule that fits wins, then a model is asked, and then there is "if nothing fits".
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from agentflow.agent.runtime import AgentExecutor
from agentflow.config.schemas import AgentConfig
from agentflow.events import EventBus
from agentflow.parsing import parse_json_response
from agentflow.protocols import LLMProvider
from agentflow.results import NOT_IN_THE_FORM, ResultError, Results, check_values
from agentflow.router.rules import RuleEvaluator

NONE = "None of these"
DIRECT = "direct"  # What instructions written for Python applications call it
LONGEST_REASON = 300

_CONTAINS = re.compile(r"""^(?:'([^']*)'|"([^"]*)")\s+in\s+message$""")
_QUOTES = " \t\r\n`'\"*."


@dataclass(frozen=True)
class Place:
    """Somewhere that a message can go."""

    kind: Literal["domain", "agent", "workflow"]
    name: str
    description: str = ""


@dataclass(frozen=True)
class Level:
    """What there is to choose from, and how."""

    places: list[Place]
    rules: list[tuple[str, Place | None]]  # A condition, and where it leads. None is "nothing fits"
    otherwise: Place | None
    instructions: str
    model: tuple[str, str] | None  # Provider and model. None if none was chosen
    temperature: float = 0.0
    asks: bool = True  # False if only the rules choose

    @property
    def asks_a_model(self) -> bool:
        return self.asks and len(self.places) > 1


@dataclass(frozen=True)
class Chosen:
    """Where a message goes, and why."""

    to: Place | None
    how: Literal["rule", "model", "only one", "nothing fits"]
    why: str  # The words that were found, what the model said, or nothing


class CouldNotChoose(Exception):
    """A model couldn't be asked, or didn't choose. The message is for people."""


async def choose(
    level: Level, message: str, llm: LLMProvider | None, events: EventBus,
    hide: Callable[[str], str] = str,
) -> Chosen:
    """Choose one of the places of a level.

    Args:
        llm: What asks the level's model. Not needed if none is asked.
        hide: Takes secrets out of what the model says, before it is made shorter.

    Raises:
        CouldNotChoose: if the model failed. That is never taken for "nothing fits".
    """
    for condition, place in level.rules:
        if RuleEvaluator().eval_expr(condition, {"message": message}):
            return Chosen(place or level.otherwise, "rule", _why(condition, message))
    if not level.asks or not level.places:
        return Chosen(level.otherwise, "nothing fits", "")
    if len(level.places) == 1:
        return Chosen(level.places[0], "only one", "")
    assert llm is not None
    return await _ask(level, message, llm, events, hide)


def offered(places: list[Place]) -> dict[str, Place]:
    """Return the places by the words that a model answers with.

    An agent and a workflow can have the same name, and are then told apart by their kind.
    """
    times = Counter(place.name.casefold() for place in places)
    return {
        f"{place.name} ({place.kind})" if times[place.name.casefold()] > 1 else place.name: place
        for place in places
    }


def words_in(condition: str) -> list[str] | None:
    """Return the words that a condition looks for, or None if it does anything else."""
    parts = RuleEvaluator._split_compound(condition.strip(), " or ")
    found = [_CONTAINS.match(part.strip()) for part in parts]
    return [each[1] if each[1] is not None else each[2] for each in found if each] if all(
        found) else None


def _why(condition: str, message: str) -> str:
    words = words_in(condition)
    if words is None:
        return f"The message fits the rule: {condition.strip()}"
    return f"The message contains “{next(word for word in words if word.lower() in message.lower())}”"


async def _ask(
    level: Level, message: str, llm: LLMProvider, events: EventBus, hide: Callable[[str], str]
) -> Chosen:
    assert level.model is not None
    places = offered(level.places)
    taken = {name.casefold() for name in places}
    nothing = next(name for name in (NONE, "Nothing here", "No place fits") if name.casefold() not in taken)
    lines = [f"- {name}: {place.description}" if place.description else f"- {name}"
             for name, place in places.items()]
    prompt = "\n\n".join(filter(None, [
        level.instructions.strip(),
        "Choose where the user's message goes. Don't answer it. The places are:\n" + "\n".join(lines),
        f"If none of them suits the message, choose {nothing}.",
    ]))
    config = AgentConfig(
        name="ask", provider=level.model[0], model=level.model[1], temperature=level.temperature,
        returns={
            "because": {"kind": "text", "about": "why, in one short sentence", "optional": True},
            "goes_to": {"kind": "choice", "choices": [*places, nothing]},
        },
    )
    asking = AgentExecutor(
        config, prompt, llm, event_bus=events,
        read=_reader(nothing, [*places, nothing], DIRECT not in taken),
    )
    try:
        values = (await asking.run(message)).artifacts
    except ResultError as exc:
        raise CouldNotChoose(_in_short(str(exc))) from exc
    except Exception as exc:
        raise CouldNotChoose(f"The model couldn't be asked: {str(exc) or type(exc).__name__}") from exc
    why = " ".join(hide(values["because"] or "").split())
    if len(why) > LONGEST_REASON:
        why = f"{why[:LONGEST_REASON - 1]}…"
    if values["goes_to"] == nothing:
        return Chosen(level.otherwise, "nothing fits", why)
    return Chosen(places[values["goes_to"]], "model", why)


def _reader(
    nothing: str, names: list[str], knows_direct: bool
) -> Callable[[Results, str], dict[str, Any]]:
    """Return what reads an answer. One that is only a name will do.

    Many instructions ask for exactly that, whatever else the model is told.
    """
    def meant(answer: str) -> str:
        said = answer.strip(_QUOTES)
        if knows_direct and said.casefold() == DIRECT:
            return nothing
        if exact := [name for name in names if name.strip(_QUOTES) == said]:
            return exact[0]
        alike = [name for name in names if name.strip(_QUOTES).casefold() == said.casefold()]
        return alike[0] if len(alike) == 1 else answer

    def read(results: Results, text: str) -> dict[str, Any]:
        if (name := meant(text)) in names:
            return {"because": None, "goes_to": name}
        try:
            values = parse_json_response(text, expect=dict)
        except (ValueError, RecursionError) as exc:
            raise ResultError(NOT_IN_THE_FORM) from exc
        if isinstance(values.get("goes_to"), str):
            values = {**values, "goes_to": meant(values["goes_to"])}
        return check_values(results, values, exact=False)

    return read


def _in_short(problem: str) -> str:
    """Say what went wrong without naming settings that nobody can change here."""
    if problem.startswith("The answer was cut off"):
        return "The model's answer was cut off."
    if problem.startswith("The model refused"):
        return problem
    return "The model didn't choose one of the places."

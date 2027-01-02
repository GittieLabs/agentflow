"""What a choice means for the steps after it, and rules that can't work."""
from __future__ import annotations

from collections.abc import Collection

from agentflow.config.choices import ChoicePath, Rule
from agentflow.config.schemas import WorkflowNode
from agentflow.project.problems import suggest
from agentflow.results import Result, as_text, joined
from agentflow.workflow.choice import SUITABLE
from agentflow.workflow.dag import WorkflowDAG

_MOST = 2000  # Ways through a workflow. With more, nobody is told about any
_KINDS = {
    "choice": "one of a list", "yes or no": "yes or no", "number": "a number", "text": "text",
    "list": "a list",
}


def can_run_without(dag: WorkflowDAG, step: str, sources: Collection[str]) -> bool:
    """Return whether there is a way to ``step`` on which none of ``sources`` runs.

    Each of them has to be before ``step``. With too many ways to try, the answer is no.
    """
    before = all_before(dag, step)
    # Each way is the steps that it still leads to. Those on which a source ran aren't kept
    ways: set[frozenset[str]] = {frozenset()}
    for name in dag.topological_order():
        if name != step and name not in before:
            continue
        starts = not dag.predecessors(name)
        if name == step:
            return any(starts or name in way for way in ways)
        places = [place & (before | {step}) for place in _places(dag.nodes[name])]
        found: set[frozenset[str]] = set()
        for way in ways:
            if not starts and name not in way:
                found.add(way)
            elif name not in sources:
                found.update((way - {name}) | place for place in places)
            if len(found) > _MOST:
                return False
        ways = found
    return False


def _places(node: WorkflowNode) -> set[frozenset[str]]:
    """Return every set of steps that a node can lead to."""
    if not node.choose:
        return {frozenset(node.next_nodes())}
    places: set[frozenset[str]] = set()
    for path in node.paths:
        to = frozenset(path.to)
        places |= {to} if node.choose == "first" else {to, *(to | other for other in places)}
        if len(places) > _MOST:
            break
    return places | {frozenset(node.otherwise or [])}


def all_before(dag: WorkflowDAG, step: str) -> set[str]:
    """Return every step that has finished before this one starts, unless it wasn't chosen."""
    before: set[str] = set()
    waiting = list(dag.predecessors(step))
    while waiting:
        found = waiting.pop()
        if found not in before:
            before.add(found)
            waiting += dag.predecessors(found)
    return before


def rule_problem(rule: Rule, name: str, result: Result) -> tuple[str, str] | None:
    """Return why a rule can't work for a result of this kind, and what to do."""
    test, wanted = rule.test
    if test not in SUITABLE[result.kind]:
        return (f"'{name}' is {_KINDS[result.kind]}, so a rule can't use '{test}' for it.",
                f"Use {joined(SUITABLE[result.kind], 'or')}.")
    for value in map(as_text, wanted if isinstance(wanted, list) else []):
        plain = value.strip().casefold()
        if result.kind == "choice" and plain not in map(str.casefold, result.choices):
            return (f"'{value}' isn't one of the answers of '{name}'.",
                    suggest(value, result.choices, "answers"))
        if result.kind == "number" and not _is_number(value):
            return f"'{value}' isn't a number, so this never fits.", "Write a number."
        if result.kind == "yes or no" and plain not in ("yes", "no"):
            return f"'{value}' isn't yes or no, so this never fits.", "Write yes or no."
    return None


def _is_number(value: str) -> bool:
    try:
        float(value)
    except ValueError:
        return False
    return True


def covering(paths: list[ChoicePath], number: int) -> int | None:
    """Return which earlier path takes everything that fits this one, if any does."""
    return next((
        earlier for earlier in range(number)
        if all(any(_covers(wide, rule) for rule in paths[number].when) for wide in paths[earlier].when)
    ), None)


def _covers(wide: Rule, rule: Rule) -> bool:
    """Whether everything that fits ``rule`` also fits ``wide``."""
    (test, limit), (other, value) = wide.test, rule.test
    if wide.value != rule.value or test != other:
        return False
    if test in ("is", "is_not"):
        wider, narrower = ({as_text(each).strip().casefold() for each in values} for values in (limit, value))
        return wider >= narrower if test == "is" else wider <= narrower
    if test == "contains":
        return limit.strip().casefold() in value.casefold()
    if test in ("above", "at_least"):
        return value >= limit
    if test in ("below", "at_most"):
        return value <= limit
    return limit == value

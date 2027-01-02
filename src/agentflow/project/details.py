"""How one agent or workflow is set up, for showing to a person."""
from __future__ import annotations

import math
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

from agentflow.config.schemas import AgentConfig, WorkflowNode
from agentflow.project.checks import ProjectChecker
from agentflow.project.models import choose_model
from agentflow.project.problems import Problem
from agentflow.project.settings import SETTINGS_FILE
from agentflow.results import rows_of
from agentflow.tools.decorators import HandlerInfo
from agentflow.workflow.choice import label_of, lines_of, told
from agentflow.workflow.node import is_plain_text

_SHOWN_APART = {
    "name", "description", "provider", "model", "tools", "tool_definitions", "require_approval",
    "context_files", "returns",
}


@dataclass(frozen=True)
class ToolDetails:
    name: str
    label: str
    description: str
    needs_approval: bool
    found: bool


@dataclass(frozen=True)
class SharedText:
    """A context file added to an agent's instructions."""

    name: str
    file: str
    text: str | None  # None if it can't be read
    when: str | None  # The condition for using it, or None if it's always used


@dataclass(frozen=True)
class AgentDetails:
    name: str
    description: str
    file: str
    instructions: str
    provider: str | None  # None, like the model, if the project doesn't say
    model: str | None
    model_from: str | None  # The file that chose it
    tools: list[ToolDetails]
    context: list[SharedText]  # In the order the model sees it
    settings: dict[str, Any]
    results: list[dict[str, Any]]  # As the rows of a form. Empty if it gives back text
    chosen: list[str]  # Settings that the file gives. The others are defaults


@dataclass(frozen=True)
class Source:
    """Where something a step receives comes from."""

    name: str
    value: str  # As written in the file
    step: str | None = None  # None if the value is plain text
    artifact: str | None = None  # None for the step's output


@dataclass(frozen=True)
class StepDetails:
    id: str
    agent: str | None
    handler: str | None
    label: str
    description: str
    inputs: list[Source]
    repeats: Source | None  # The list it repeats for
    next: list[str]
    mode: str
    stops_run: bool  # Whether the run ends if this step fails
    results: list[dict[str, Any]] | None = None  # None if nobody can tell
    choice: dict[str, Any] | None = None  # Where it can go, and its rules in words


@dataclass(frozen=True)
class WorkflowDetails:
    name: str
    description: str
    file: str
    steps: list[StepDetails] = field(default_factory=list)


def agent_details(
    found: ProjectChecker, name: str, tools: Mapping[str, tuple[str, str]],
    needs_approval: Collection[str],
) -> AgentDetails:
    """Describe an agent.

    Args:
        tools: Each tool's label and description.
        needs_approval: Tools that always need approval.

    Raises:
        KeyError: if there is no such agent.
    """
    file, config, instructions = found.agents[name]
    chosen = choose_model(config, found.settings)
    provider, model = (None, None) if isinstance(chosen, Problem) else chosen
    own_model = "model" in config.model_fields_set and config.model
    settings = config.model_dump(exclude=_SHOWN_APART)
    return AgentDetails(
        name=name, description=config.description, file=file, instructions=instructions,
        provider=provider, model=model,
        model_from=None if model is None else file if own_model else SETTINGS_FILE,
        tools=[
            ToolDetails(
                tool, *tools.get(tool, (tool, "")),
                needs_approval=tool in needs_approval or tool in config.require_approval,
                found=tool in tools,
            )
            for tool in config.tools
        ],
        context=shared_text(found, config),
        settings=settings, results=rows_of(config.returns),
        chosen=sorted(config.model_fields_set & set(settings)),
    )


def shared_text(found: ProjectChecker, config: AgentConfig) -> list[SharedText]:
    """Return the files added to an agent's instructions, as ContextResolver would order them."""
    always: set[str] = set()
    waiting = list(config.context_files)
    while waiting:
        name = waiting.pop()
        if name not in always:
            always.add(name)
            if profile := found.profiles.get(name):
                waiting += profile.includes

    conditions: dict[str, list[tuple[str, ...]]] = {}  # Any one of these is enough

    def visit(name: str, when: tuple[str, ...]) -> None:
        if when and name in always or when in conditions.setdefault(name, []):
            return
        conditions[name].append(when)
        if profile := found.profiles.get(name):
            for included in profile.includes:
                visit(included, when)
            for conditional in profile.conditional_includes:
                condition = conditional.condition.strip()
                both = when if condition in when else (*when, condition)
                for included in conditional.include_list():
                    visit(included, both)

    for name in config.context_files:
        visit(name, ())
    return [
        SharedText(
            name, found.show(found.context_path(name)), found.context.get(name), _any_of(whens)
        )
        for name, whens in conditions.items()
        if whens and (name not in found.context or found.context[name].strip())
    ]


def _any_of(conditions: list[tuple[str, ...]]) -> str | None:
    if () in conditions:
        return None
    return _join("or", [_join("and", list(each)) for each in conditions])


def _join(word: str, parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else f" {word} ".join(f"({part})" for part in parts)


def workflow_details(
    found: ProjectChecker, name: str, handlers: Mapping[str, HandlerInfo]
) -> WorkflowDetails:
    """Describe a workflow.

    Raises:
        KeyError: if there is no such workflow.
    """
    workflow = found.workflows[name]
    later = {following for node in workflow.nodes for following in node.next_nodes()}
    steps = []
    for node in workflow.nodes:
        info = handlers.get(node.handler or "")
        results = found.results_of(node)
        steps.append(StepDetails(
            id=node.id, agent=node.agent, handler=node.handler,
            label=info.label if info else node.agent or node.handler or "",
            description=info.description if info else "",
            inputs=received(node, is_first=node.id not in later),
            repeats=source_of("", node.foreach) if node.foreach else None,
            next=node.next_nodes(), mode=node.mode, stops_run=node.on_error == "abort",
            results=None if results is None else rows_of(results),
            choice=_choice_of(node) if node.choose else None,
        ))
    return WorkflowDetails(name, workflow.description, found.workflow_files[name][0], steps)


def _choice_of(node: WorkflowNode) -> dict[str, Any]:
    return {
        "take": node.choose, "lines": lines_of(node), "otherwise": node.otherwise or [],
        "paths": [
            {"label": label_of(path), "to": path.to, "rules": [told(rule) for rule in path.when]}
            for path in node.paths
        ],
    }


def received(node: WorkflowNode, is_first: bool) -> list[Source]:
    """Return what makes up a step's message, as NodeRunner.resolve_message would."""
    if node.choose:
        return []
    if "message" in node.inputs:
        return [source_of("message", node.inputs["message"])]  # Any others aren't used
    if node.inputs:
        return [source_of(name, value) for name, value in node.inputs.items()]
    return [Source("message", "", "__initial__")] if is_first else []


def source_of(name: str, value: str) -> Source:
    """Return where something written in a file comes from."""
    if is_plain_text(value):
        return Source(name, value)
    step, kind, *rest = value.split(".")
    return Source(name, value, step, rest[0] if kind == "artifacts" and rest else None)


def sendable(value: Any) -> Any:
    """Return settings as JSON can hold them. YAML also has dates, and numbers JSON doesn't."""
    if isinstance(value, dict):
        return {str(key): sendable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [sendable(item) for item in value]
    if value is None or isinstance(value, (str, bool, int)):
        return value
    return value if isinstance(value, float) and math.isfinite(value) else str(value)

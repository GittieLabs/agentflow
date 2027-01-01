"""What a project can run, for showing to a person."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from agentflow.config.schemas import WorkflowConfig, WorkflowNode
from agentflow.project.checks import ALWAYS_FILLED_IN, LOOP_NAMES, ProjectChecker
from agentflow.project.problems import Problem

if TYPE_CHECKING:
    from agentflow.project.editing import TextTarget
    from agentflow.project.saving import Version


@dataclass(frozen=True)
class Target:
    """A workflow or agent."""

    name: str
    description: str
    variables: list[str]  # Names a person has to give values for
    graph: list[dict[str, Any]]
    problems: list[Problem] = field(default_factory=list)  # Those that matter to it


@dataclass
class ProjectDescription:
    """What a project contains.

    Files that can't be used are listed with no graph, and say why in ``problems``.
    """

    name: str
    workflows: list[Target] = field(default_factory=list)
    agents: list[Target] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    tool_labels: dict[str, str] = field(default_factory=dict)
    restart_needed: list[str] = field(default_factory=list)  # Changed files that are read once
    texts: list[TextTarget] = field(default_factory=list)
    deleted: list[Version] = field(default_factory=list)  # The last of each, newest first
    editing: str | None = None  # Why nothing can be changed here


def single_step(agent: str) -> WorkflowConfig:
    """Return a workflow that only runs one agent."""
    return WorkflowConfig(
        name=agent, nodes=[WorkflowNode(id=agent, agent=agent, on_error="abort")]
    )


def graph_of(workflow: WorkflowConfig) -> list[dict[str, Any]]:
    """Describe a workflow's steps, for drawing them."""
    return [
        {
            "id": node.id, "agent": node.agent, "handler": node.handler,
            "repeats": bool(node.foreach), "next": node.next_nodes(),
        }
        for node in workflow.nodes
    ]


def workflow_target(found: ProjectChecker, name: str) -> Target:
    workflow = found.workflows.get(name)
    if workflow is None:
        return Target(name, "", [], [])
    names: set[str] = set()
    for node in workflow.nodes:
        if node.agent in found.agents:
            _, config, prompt = found.agents[node.agent]
            names |= found.names_used(config, prompt)
    return Target(
        workflow.name, workflow.description, sorted(names - ALWAYS_FILLED_IN - LOOP_NAMES),
        graph_of(workflow),
    )


def agent_target(found: ProjectChecker, name: str) -> Target:
    if name not in found.agents:
        return Target(name, "", [], [])
    _, config, prompt = found.agents[name]
    names = found.names_used(config, prompt)
    return Target(
        name, config.description, sorted(names - ALWAYS_FILLED_IN), graph_of(single_step(name))
    )

"""What a project can run, for showing to a person."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from agentflow.config.schemas import WorkflowConfig, WorkflowNode
from agentflow.project.checks import ALWAYS_FILLED_IN, LOOP_NAMES, ProjectChecker
from agentflow.project.details import Source, received, source_of
from agentflow.project.git import GitFile, ToCommit
from agentflow.project.problems import Problem
from agentflow.project.servers import ServerTarget
from agentflow.project.tools import ToolTarget
from agentflow.workflow.choice import lines_of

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
    address: str = ""  # Its name, or its file if that isn't enough to find it
    file: str = ""
    same_name: list[str] = field(default_factory=list)  # Other files that use its name
    git: GitFile | None = None  # Where its file stands, if Git says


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
    tools: list[ToolTarget] = field(default_factory=list)
    servers: list[ServerTarget] = field(default_factory=list)
    deleted: list[Version] = field(default_factory=list)  # The last of each, newest first
    editing: str | None = None  # Why nothing can be changed here
    to_commit: ToCommit | None = None  # None without Git
    # This is a repository, but Git isn't installed in the container, or on this computer
    git_missing: Literal["docker", "here"] | None = None


def single_step(agent: str) -> WorkflowConfig:
    """Return a workflow that only runs one agent."""
    return WorkflowConfig(
        name=agent, nodes=[WorkflowNode(id=agent, agent=agent, on_error="abort")]
    )


WHEN = {"sync": "turn", "async": "ready", "parallel": "group"}  # How a person would say it


def graph_of(workflow: WorkflowConfig) -> list[dict[str, Any]]:
    """Describe a workflow's steps, for drawing them. Fixed text is left out."""
    later = {following for node in workflow.nodes for following in node.next_nodes()}
    return [
        {
            "id": node.id, "agent": node.agent, "handler": node.handler,
            "repeats": bool(node.foreach), "next": node.next_nodes(), "when": "ready" if node.choose else WHEN[node.mode],
            "inputs": [
                {"name": source.name, **_from(source)}
                for source in received(node, is_first=node.id not in later)
            ],
            "choice": {"take": node.choose, "lines": lines_of(node)} if node.choose else None,
            "repeats_for": _from(source_of("", node.foreach)) if node.foreach else None,
        }
        for node in workflow.nodes
    ]


def _from(source: Source) -> dict[str, str | None]:
    return {"step": source.step, "artifact": source.artifact}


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

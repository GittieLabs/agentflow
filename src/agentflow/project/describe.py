"""What a project can run, for showing to a person."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from agentflow.config.schemas import WorkflowConfig, WorkflowNode
from agentflow.project.asking import Place
from agentflow.project.checks import ALWAYS_FILLED_IN, LOOP_NAMES, ProjectChecker
from agentflow.project.details import Source, received, source_of
from agentflow.project.git import GitFile, ToCommit
from agentflow.project.problems import Problem
from agentflow.project.runs import RunKind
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


@dataclass(frozen=True)
class DomainTarget:
    """A domain: what belongs together, and can be chosen for a message."""

    name: str
    description: str
    address: str
    file: str
    same_name: list[str]
    problems: list[Problem]
    members: list[dict[str, str]]  # The kind and name of each that exists, in order
    otherwise: dict[str, str] | None  # Who answers if nothing in it fits, if it says so itself
    git: GitFile | None = None


@dataclass(frozen=True)
class Asking:
    """Whether the project can be asked, and who answers if nothing fits."""

    problems: list[Problem]
    otherwise: dict[str, str] | None
    has_router: bool
    file: str | None = None  # The router's
    git: GitFile | None = None  # Of the router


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
    domains: list[DomainTarget] = field(default_factory=list)
    asking: Asking | None = None  # None without domains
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


def values_of(
    found: ProjectChecker, kind: RunKind, name: str, domain: str | None = None
) -> list[str]:
    """Return the names that a person has to give values for to run something.

    Args:
        domain: The one that it is reached through, if any.
    """
    agents = {name} if kind == "agent" else {node.agent for node in found.workflows[name].nodes}
    names: set[str] = set()
    for agent in agents & found.agents.keys():
        _, config, prompt = found.agents[agent]
        names |= found.names_used(config, prompt, domain)
    return sorted(names - ALWAYS_FILLED_IN - (LOOP_NAMES if kind == "workflow" else set()))


def workflow_target(found: ProjectChecker, name: str) -> Target:
    workflow = found.workflows.get(name)
    if workflow is None:
        return Target(name, "", [], [])
    return Target(
        workflow.name, workflow.description, values_of(found, "workflow", name), graph_of(workflow),
    )


def domains_of(found: ProjectChecker) -> list[DomainTarget]:
    """Describe every domain, also those that can't be used."""
    described = []
    for name, files in found.domain_files.items():
        config = found.domains.get(name)
        level = found.level_in(name) if config else None
        own = found.asking.own_otherwise.get(name)
        described += [
            DomainTarget(
                name, config.description if config else "", file if len(files) > 1 else name, file,
                [other for other in files if other != file],
                [problem for problem in found.problems if problem.file == file],
                [_place(place) for place in level.places] if level else [],
                _place(own) if own else None,
            )
            for file in files
        ]
    return described


def asking_of(found: ProjectChecker) -> Asking | None:
    top = found.top_level()
    return Asking(
        found.problems_for_asking(), _place(top.otherwise) if top.otherwise else None,
        found.asking.router_file is not None, found.asking.router_file,
    ) if top else None


def _place(place: Place) -> dict[str, str]:
    return {"kind": place.kind, "name": place.name}


def agent_target(found: ProjectChecker, name: str) -> Target:
    if name not in found.agents:
        return Target(name, "", [], [])
    return Target(
        name, found.agents[name][1].description, values_of(found, "agent", name),
        graph_of(single_step(name)),
    )

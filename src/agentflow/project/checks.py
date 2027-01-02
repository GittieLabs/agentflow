"""Finding a project's mistakes before it runs.

``ConfigLoader`` stops at the first unreadable file, ignores settings it doesn't
know, and keeps the last of two agents with one name. Existing applications may
rely on that, so projects are checked here instead.
"""
from __future__ import annotations

import os
import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, TypeVar

from pydantic import AliasChoices, BaseModel, ValidationError

from agentflow.agent.prompt import PromptTemplate
from agentflow.config.schemas import (
    AgentConfig,
    ContextProfile,
    DomainConfig,
    RouterConfig,
    RoutingRule,
    WorkflowConfig,
    WorkflowNode,
)
from agentflow.project.asking import Level
from agentflow.project.config_files import ConfigFiles
from agentflow.project.domains import ROUTER_FILE, Domains
from agentflow.project.models import choose_model, key_problem, package_problem
from agentflow.project.paths import all_before, can_run_without, covering, rule_problem
from agentflow.project.problems import Problem, closest, listed, suggest
from agentflow.project.python_files import SETUP_FILE, PythonFiles
from agentflow.project.runs import RunKind, secret_values
from agentflow.project.settings import (
    SETTINGS_FILE,
    ProjectSettings,
    unreadable,
    value_problem,
)
from agentflow.results import REPEATED, Result, Results
from agentflow.router.rules import RuleConditionError, RuleEvaluator
from agentflow.tools.decorators import results_of
from agentflow.tools.mcp_server import (
    McpServer,
    ServerTool,
    is_server_tool,
    read_server,
    read_server_tool,
    server_problems,
)
from agentflow.tools.mcp_server import package_problem as mcp_problem
from agentflow.tools.web_service import WebTool, key_problems, read_tool, readable_name
from agentflow.workflow.dag import WorkflowDAG
from agentflow.workflow.node import is_plain_text

Config = TypeVar("Config", bound=BaseModel)

ALWAYS_FILLED_IN = frozenset({"date"})
LOOP_NAMES = frozenset({"loop_item", "loop_index", "loop_total", "loop_prior_results"})
_LOOP_STEPS = ("__loop__", "__loop_accumulator__")
# Settings in params that would hold an answer to another form, and those inside them
_FORMS_IN_PARAMS = (
    ("output_config", "format"), ("text", "format"), ("response_format", None),
    ("response_mime_type", None), ("response_schema", None), ("response_json_schema", None),
)


def inspect_project(
    folder: Path,
    settings: ProjectSettings | None,
    python: PythonFiles,
    env: Mapping[str, str],
    *,
    running: bool,
    extra_tools: Collection[str] | None,
    extra_handlers: Collection[str] | None,
    variables: Collection[str] | None = (),
    settings_problems: Iterable[Problem] = (),
    files: ConfigFiles | None = None,
) -> ProjectChecker:
    """Read a project's files and find its problems, errors first.

    Args:
        running: Whether a run is about to start. A missing key is then an error.
        extra_tools: Tools added by ``project.py``, or None if it wasn't run.
        extra_handlers: The same for handlers. With the functions, if what they give back matters.
        variables: Names given with ``--var``, or None if a person will be asked for them.
        settings_problems: What is wrong with ``agentflow.yaml``.
        files: The config files, if they aren't just those saved in the project.
    """
    checker = ProjectChecker(folder, settings or ProjectSettings(name=""), python, files)
    checker.for_everything = [*settings_problems, *python.problems]
    checker.problems = list(checker.for_everything)
    checker.setup_not_run = python.setup is not None and extra_tools is None
    checker.from_setup = set(extra_tools or ()) - set(python.tools)
    checker.tools |= checker.from_setup
    checker.handlers |= set(extra_handlers or ())
    if isinstance(extra_handlers, Mapping):
        checker.handler_results |= {name: results_of(fn) for name, fn in extra_handlers.items()}
    checker.filled_in = None if variables is None else ALWAYS_FILLED_IN | set(variables)
    checker.check(settings, env, running)
    checker.problems.sort(key=lambda problem: problem.severity != "error")
    return checker


def check_project(*args: Any, **options: Any) -> list[Problem]:
    """Like ``inspect_project``, returning only the problems."""
    return inspect_project(*args, **options).problems


@dataclass(frozen=True)
class UsedFile:
    """A config file that an agent or workflow uses."""

    file: str
    kind: Literal["workflow", "agent", "text", "tool", "server", "domain", "router"]
    name: str
    maybe: bool = False  # Whether it is only used on a condition


class ProjectChecker:
    """What was found in a project's files.

    A run uses this in place of a ``ConfigLoader``, so that it sees exactly what was
    checked.
    """

    def __init__(
        self, folder: Path, settings: ProjectSettings, python: PythonFiles,
        files: ConfigFiles | None = None,
    ) -> None:
        self.folder = folder
        self.root = folder / settings.context
        self.settings = settings
        self.files = files or ConfigFiles(self.root)
        self.problems: list[Problem] = []
        self.for_everything: list[Problem] = []  # Those that stop every run
        self.model_problems: dict[str, list[Problem]] = {}  # By provider
        # The files that define each name. There is more than one if it's a mistake
        self.agent_files: dict[str, list[str]] = {}
        self.paths: dict[str, Path] = {}  # By the name that problems use for a file
        self.workflow_files: dict[str, list[str]] = {}
        self.tools = set(python.tools)
        self.python_tools = python.tool_files
        self.from_setup: set[str] = set()  # Tools added by project.py
        self.tool_files: dict[str, list[str]] = {}
        # Those that have a file and can be used, by name
        self.file_tools: dict[str, tuple[str, WebTool | ServerTool]] = {}
        self.tools_by_file: dict[str, WebTool | ServerTool | None] = {}  # None if it has a mistake
        # By the file of a tool from a server, also if it has a mistake: the server, and its name there
        self.server_of: dict[str, str] = {}
        self.called_there: dict[str, str] = {}
        self.server_files: dict[str, list[str]] = {}
        self.servers: dict[str, McpServer] = {}  # Those that can be used, by name
        self.servers_by_file: dict[str, McpServer | None] = {}  # Without programs
        self.labels: dict[str, str] = {}  # By file, also if it has a mistake
        self.handlers = set(python.handlers)
        self.handler_results: dict[str, Results | None] = {
            name: info.returns for name, info in python.handlers.items()
        }
        self.setup_not_run = False
        self.filled_in: Collection[str] | None = ALWAYS_FILLED_IN
        self.agents: dict[str, tuple[str, AgentConfig, str]] = {}  # name: file, config, prompt
        self.workflows: dict[str, WorkflowConfig] = {}
        self.sound_workflows: set[str] = set()  # Files whose steps could all be checked
        self.broken: set[str] = set()  # Agents and context files that exist but have errors
        self.context: dict[str, str] = {}  # Text by the name agents use for it
        self.profiles: dict[str, ContextProfile] = {}
        self.asking = Domains(self)

    def check(self, settings: ProjectSettings | None, env: Mapping[str, str], running: bool) -> None:
        if not self.root.is_dir():
            self.error(
                f"There is no folder called '{self.settings.context}'.", SETTINGS_FILE, "context",
                "Create it, or set context to the folder holding agents/ and workflows/.",
            )
            self.for_everything.append(self.problems[-1])
            return
        self.read_context()
        self.read_servers(env, running)
        self.read_tools(env, running)
        self.read_agents()
        repeated = self.check_workflows()
        for file, config, prompt in self.agents.values():
            self.check_tools(file, config)
            self.check_params(file, config)
            self.check_context(file, config)
            self.check_prompt(file, config, prompt, repeated)
        self.asking.read()
        self.report_unused()
        if settings is not None:
            self.check_models(settings, env, running)

    # ── Reporting ────────────────────────────────────────────────────────────

    def error(self, message: str, file: str | None, setting: str | None, fix: str) -> None:
        self.problems.append(Problem("error", message, file, setting, fix))

    def warn(self, message: str, file: str | None, setting: str | None, fix: str) -> None:
        self.problems.append(Problem("warning", message, file, setting, fix))

    def show(self, path: Path) -> str:
        return Path(os.path.relpath(path, self.folder)).as_posix()

    # ── Reading files ────────────────────────────────────────────────────────

    def read(self, path: Path) -> tuple[dict[str, Any], str] | None:
        self.paths[self.show(path)] = path
        try:
            return self.files.read(path)
        except Exception as exc:  # Whatever is wrong, the other files still matter
            self.error(unreadable(exc)[0], self.show(path), None, unreadable(exc)[1])
            return None

    def parse(self, path: Path, meta: dict[str, Any], kind: type[Config]) -> Config | None:
        file = self.show(path)
        self.check_names(meta, kind, file)
        try:
            return kind(**{str(key): value for key, value in meta.items()})
        except ValidationError as exc:
            for detail in exc.errors():
                message, fix = value_problem(detail)
                place = list(detail["loc"])
                if kind is WorkflowConfig and len(place) > 1:  # Steps are known by name
                    node = meta["nodes"][place[1]]
                    place[1] = node.get("id", "?") if isinstance(node, dict) else "?"
                    message = re.sub(r"Node '.*?': ", "", message, count=1)
                self.error(message, file, ".".join(str(part) for part in place), fix)
            return None

    def check_names(
        self, meta: dict[str, Any], kind: type[BaseModel], file: str, inside: str = ""
    ) -> None:
        """Report settings that would be silently ignored."""
        known = _setting_names(kind)
        # Applications that read these may have settings of their own
        shared = kind in (DomainConfig, RouterConfig, RoutingRule)
        for name in map(str, meta):
            if name in known:
                continue
            match = closest(name, known)
            if match:
                (self.warn if shared else self.error)(
                    f"'{name}' isn't a setting, so it would be ignored.", file, inside + name,
                    f"Did you mean '{match}'?",
                )
            else:
                self.warn(
                    f"'{name}' isn't a setting AgentFlow uses.", file, inside + name,
                    f"Remove it, or ignore this if it's a note. Settings are: {listed(known)}.",
                )

    def check_name(self, name: str, file: str, setting: str) -> None:
        if leads_elsewhere(name):
            self.error(
                f"'{name}' would put a run's files in another folder.", file, setting,
                "Use a name without '..', and that doesn't start with a slash.",
            )

    def read_context(self) -> None:
        for folder in self.files.folders():
            if folder.name == "workflows" or folder.name.startswith("."):
                continue
            for path in self.files.matching(folder.name, "*.context.md"):
                name = path.name if folder.name == "agents" else f"{folder.name}/{path.name}"
                found = self.read(path)
                if found is None:
                    self.broken.add(name)
                    continue
                meta, self.context[name] = found
                if meta.get("type") == "profile":
                    profile = self.parse(path, meta, ContextProfile)
                    if profile:
                        self.profiles[name] = profile
                        self.check_profile(self.show(path), profile)
        for name, profile in self.profiles.items():
            file = self.show(self.context_path(name))
            for conditional in profile.conditional_includes:
                for included in conditional.include_list():
                    self.check_context_name(included, file, "conditionalIncludes")
            for included in profile.includes:
                self.check_context_name(included, file, "includes")

    def context_path(self, name: str) -> Path:
        return self.root / name if "/" in name else self.root / "agents" / name

    def read_servers(self, env: Mapping[str, str], running: bool) -> None:
        """Read the MCP servers. It never connects to one, or starts one."""
        secrets = secret_values(env)
        for name, server in self.settings.programs.items():
            self.server_files[name] = [SETTINGS_FILE]
            place = f"servers.{name}"
            if any(secret in each for secret in secrets for each in server.args):
                self.error("This has the value of a key in it.", SETTINGS_FILE, f"{place}.args",
                           "Remove it, and put its variable's name under env.")
            self.servers[name] = server
            self.check_server(server, SETTINGS_FILE, place, env, running)
        for path in self.files.matching("tools", "*.server.md"):
            file = self.show(path)
            found = self.read(path)
            meta, notes = found or ({}, "")
            name, label = name_of(path, meta), meta.get("label")
            self.labels[file] = label if label and isinstance(label, str) else readable_name(name)
            self.servers_by_file[file] = None
            self.check_same_name(
                "server", name, {each: files[0] for each, files in self.server_files.items()}, file)
            self.server_files.setdefault(name, []).append(file)
            if found is None:
                continue
            self.check_no_keys(path, secrets)
            try:
                server = read_server(name, meta, notes)
            except ValidationError as exc:
                self.report_mistakes(exc, file)
                continue
            self.servers_by_file[file] = server
            self.servers.setdefault(name, server)
            self.check_server(server, file, None, env, running)

    def check_server(
        self, server: McpServer, file: str, place: str | None, env: Mapping[str, str], running: bool
    ) -> None:
        """Say what stops a server from being used here, such as a key that isn't set."""
        if problem := mcp_problem():
            self.error(problem[0], file, place, problem[1])
        for setting, message, fix in server_problems(server, env):
            (self.error if running else self.warn)(
                message, file, f"{place}.{setting}" if place else setting, fix)

    def check_no_keys(self, path: Path, secrets: Collection[str]) -> None:
        if any(secret in self.files.text(path) for secret in secrets):
            self.error("This file has the value of a key in it.", self.show(path), None,
                       "Remove it, and put its variable's name under keys.")

    def report_mistakes(self, exc: ValidationError, file: str) -> None:
        for detail in exc.errors():
            message, fix = value_problem(detail)
            self.error(message, file, ".".join(map(str, detail["loc"])) or None, fix)

    def read_tools(self, env: Mapping[str, str], running: bool) -> None:
        """Read the tools that have a file: web services, and those chosen from servers."""
        secrets = secret_values(env)
        for path in self.files.matching("tools", "*.tool.md"):
            file = self.show(path)
            found = self.read(path)
            meta, about = found or ({}, "")
            name, label = name_of(path, meta), meta.get("label")
            self.labels[file] = label if label and isinstance(label, str) else readable_name(name)
            self.tools_by_file[file] = None
            self.check_tool_name(name, file)
            self.tool_files.setdefault(name, []).append(file)
            if found is None:
                continue
            self.check_no_keys(path, secrets)
            tool: WebTool | ServerTool
            try:
                if is_server_tool(meta):
                    server, there = meta.get("server"), meta.get("tool")
                    self.server_of[file] = server if isinstance(server, str) else ""
                    self.called_there[file] = there if isinstance(there, str) else ""
                    if isinstance(server, str) and self.is_broken(server):
                        self.error(f"The server '{server}' has a mistake in {self.server_files[server][0]}.",
                                   file, "server", "Correct it there.")
                        continue
                    tool = read_server_tool(name, meta, about, self.servers)
                else:
                    tool = read_tool(name, meta, about)
            except ValidationError as exc:
                self.report_mistakes(exc, file)
                continue
            self.tools_by_file[file] = tool
            if isinstance(tool, WebTool):  # A server's keys are checked once, in its own file
                for setting, message, fix in key_problems(tool, env):
                    (self.error if running else self.warn)(message, file, setting, fix)
            if name not in self.tools:
                self.tools.add(name)
                self.file_tools[name] = (file, tool)

    def is_broken(self, server: str) -> bool:
        return server in self.server_files and server not in self.servers

    def check_tool_name(self, name: str, file: str) -> None:
        """One name must never mean two tools, also where capitals make no difference."""
        known = {**{each: SETUP_FILE for each in self.from_setup}, **self.python_tools,
                 **{each: files[0] for each, files in self.tool_files.items()}}
        self.check_same_name("tool", name, known, file)

    def check_same_name(self, kind: str, name: str, known: Mapping[str, str], file: str) -> None:
        if name in known:
            self.error(f"The {kind} '{name}' is also defined in {known[name]}.", file, "name",
                       "Rename one of them.")
            return
        for other, where in known.items():
            if other.lower() == name.lower():
                self.error(f"This has the same name as '{other}' in {where}, apart from capitals.",
                           file, "name", "Rename one of them.")

    def read_agents(self) -> None:
        for path in self.files.matching("agents", "*.prompt.md"):
            file = self.show(path)
            found = self.read(path)
            config = self.parse(path, found[0], AgentConfig) if found else None
            name = name_of(path, found[0] if found else {})
            self.agent_files.setdefault(name, []).append(file)
            if found is None or config is None:
                self.broken.add(name)
                continue
            if config.name in self.agents:
                self.error(
                    f"The agent '{config.name}' is also defined in {self.agents[config.name][0]}.",
                    file, "name", "Rename one of them.",
                )
                continue
            self.check_name(config.name, file, "name")
            self.agents[config.name] = (file, config, found[1])

    # ── Workflows ────────────────────────────────────────────────────────────

    def check_workflows(self) -> set[str]:
        """Check every workflow, and return the agents used in repeated steps."""
        repeated: set[str] = set()
        for path in self.files.matching("workflows", "*.workflow.md"):
            file = self.show(path)
            found = self.read(path)
            files = self.workflow_files.setdefault(name_of(path, found[0] if found else {}), [])
            files.append(file)
            if found is None:
                continue
            nodes = found[0].get("nodes")
            for node in nodes if isinstance(nodes, list) else []:
                if isinstance(node, dict):
                    self.check_names(node, WorkflowNode, file, f"nodes.{node.get('id', '?')}.")
            config = self.parse(path, found[0], WorkflowConfig)
            if config is None:
                continue
            if config.name in self.workflows:
                self.error(
                    f"The workflow '{config.name}' is also defined in {files[0]}.",
                    file, "name", "Rename one of them.",
                )
            self.check_name(config.name, file, "name")
            self.workflows.setdefault(config.name, config)
            repeated |= {node.agent for node in config.nodes if node.foreach and node.agent}
            self.check_steps(file, config)
        return repeated

    def check_steps(self, file: str, config: WorkflowConfig) -> None:
        if not config.nodes:
            self.error("This workflow has no steps.", file, "nodes", "Add at least one step.")
            return
        steps = {node.id for node in config.nodes}
        graph_is_sound = True
        seen: set[str] = set()
        for node in config.nodes:
            if node.id in seen:
                graph_is_sound = False
                self.error(
                    f"Two steps are called '{node.id}'.", file, f"nodes.{node.id}.id",
                    "Rename one of them.",
                )
            seen.add(node.id)
            self.check_name(node.id, file, f"nodes.{node.id}.id")
            if node.agent and node.agent not in self.agents and node.agent not in self.broken:
                self.error(
                    f"There is no agent called '{node.agent}'.", file, f"nodes.{node.id}.agent",
                    suggest(node.agent, self.agents, "agents"),
                )
            if node.handler and node.handler not in self.handlers:
                self.missing_code(
                    "handler", node.handler, self.handlers, file, f"nodes.{node.id}.handler"
                )
            for setting, following in _places_of(node):
                if following not in steps:
                    graph_is_sound = False
                    self.error(
                        f"There is no step called '{following}'.", file, f"nodes.{node.id}.{setting}",
                        suggest(following, steps, "steps"),
                    )
        if not graph_is_sound:
            return

        dag = WorkflowDAG(config)
        try:
            dag.topological_order()
        except ValueError:
            self.error(
                "These steps lead back to each other, so the workflow would never finish.",
                file, "nodes", "Change what comes next after one of them.",
            )
            return
        for node in config.nodes:
            if node.choose:
                self.check_choice(file, node, dag)
            else:
                self.check_inputs(file, node, dag)
        self.sound_workflows.add(file)

    def check_inputs(self, file: str, node: WorkflowNode, dag: WorkflowDAG) -> None:
        earlier = all_before(dag, node.id)
        if node.foreach:
            self.check_reference(file, f"nodes.{node.id}.foreach", node.foreach, node, dag, earlier)
        for name, reference in node.inputs.items():
            if not is_plain_text(reference):
                setting = f"nodes.{node.id}.inputs.{name}"
                self.check_reference(file, setting, reference, node, dag, earlier)
        if node.agent and not node.inputs and not node.foreach and earlier:
            source = next((step for step in sorted(earlier) if not dag.nodes[step].choose), "")
            what = f"the output of '{source}'" if source else "the run's message"
            self.warn(
                f"The step '{node.id}' would be given an empty message.", file,
                f"nodes.{node.id}.inputs",
                f"Say what it should receive, such as {what} "
                f"(inputs: {{message: {source or '__initial__'}.text}}).",
            )
        if any(dag.nodes[step].choose for step in earlier):
            self.check_it_receives(file, node, dag, earlier)

    def check_it_receives(
        self, file: str, node: WorkflowNode, dag: WorkflowDAG, earlier: set[str]
    ) -> None:
        """Say which of what a step takes may not exist, as paths without it lead here."""
        takes = [(f"inputs.{name}", ref) for name, ref in node.inputs.items()
                 if name == "message" or "message" not in node.inputs]
        for lists, given in ((True, [("foreach", node.foreach)] if node.foreach else []), (False, takes)):
            given = [(setting, ref.split(".")[0]) for setting, ref in given if not is_plain_text(ref)]
            steps = {step for _, step in given}
            if not steps or not steps <= earlier or any(dag.nodes[step].choose for step in steps):
                continue  # There's nothing to miss, or another message about it
            if not can_run_without(dag, node.id, steps):
                continue
            fix = ("Repeat for a list from a step that runs on every path." if lists
                   else "Add what the other paths give.")
            if len(given) == 1:
                [(setting, step)] = given
                self.warn(f"'{step}' doesn't run on every path to '{node.id}'.", file,
                          f"nodes.{node.id}.{setting}", fix)
            else:
                self.warn(f"On some paths to '{node.id}', none of what it receives exists.", file,
                          f"nodes.{node.id}.inputs", fix)

    def check_choice(self, file: str, node: WorkflowNode, dag: WorkflowDAG) -> None:
        earlier = all_before(dag, node.id)
        for number, path in enumerate(node.paths):
            place = f"nodes.{node.id}.paths.{number}.when"
            for at, rule in enumerate(path.when):
                if is_plain_text(rule.value):
                    self.error("This rule doesn't say what to look at.", file, f"{place}.{at}",
                               "Use a result of an earlier step, such as sort.artifacts.team.")
                    continue
                step, *what = rule.value.split(".")
                is_result = len(what) == 2 and what[0] == "artifacts" and step != "__initial__"
                if what != ["text"] and not is_result and (step in dag.nodes or step == "__initial__"):
                    self.error(
                        f"'{rule.value}' isn't something a rule can look at.", file, f"{place}.{at}",
                        f"Use {step}.text" + ("." if step == "__initial__" else
                                              f", or a result such as {step}.artifacts.{what[-1]}."))
                    continue
                self.check_reference(file, f"{place}.{at}", rule.value, node, dag, earlier)
                result = self.result_at(rule.value, dag, earlier)
                if result and (found := rule_problem(rule, *result)):
                    self.error(found[0], file, f"{place}.{at}", found[1])
            before = covering(node.paths, number) if node.choose == "first" else None
            if before is not None:
                self.error(
                    f"This path is never taken, as path {before + 1} takes everything that fits it.",
                    file, place, "Move it up, or change its rules.",
                )
        for setting, step in _places_of(node):
            always = next((
                other for other in dag.predecessors(step)
                if not dag.nodes[other].choose and node.id not in all_before(dag, other)
                and can_run_without(dag, node.id, {other}) is False
            ), None)
            if always:
                self.warn(f"'{step}' always runs, as '{always}' leads to it too.", file,
                          f"nodes.{node.id}.{setting}", "Remove one of the two lines.")

    def result_at(
        self, reference: str, dag: WorkflowDAG, earlier: set[str]
    ) -> tuple[str, Result] | None:
        """Return the name and kind of what a rule looks at, if they are known."""
        step, field, *names = reference.split(".")
        if step != "__initial__" and (step not in earlier or dag.nodes[step].choose):
            return None
        if field != "artifacts" or not names:
            return ("The run's message" if step == "__initial__" else reference), Result(kind="text")
        results = self.results_of(dag.nodes[step]) if step != "__initial__" else None
        return (names[0], results[names[0]]) if results and names[0] in results else None

    def check_reference(
        self, file: str, setting: str, reference: str, node: WorkflowNode, dag: WorkflowDAG,
        earlier: set[str],
    ) -> None:
        step = reference.split(".")[0]
        if step in _LOOP_STEPS:
            if not node.foreach or setting.endswith(".foreach"):
                self.error(
                    f"'{step}' only exists in a repeated step.", file, setting,
                    "Make this step repeat, with foreach, or use another step's output.",
                )
        elif step == "__initial__":
            if setting.endswith(".foreach"):
                self.error("A step can only repeat for a list.", file, setting,
                           "Use a list that an earlier step gives back.")
        elif step not in dag.nodes:
            self.error(
                f"There is no step called '{step}'.", file, setting,
                suggest(step, dag.nodes, "steps"),
            )
        elif step not in earlier:
            self.error(
                f"The step '{step}' may not have finished before '{node.id}' starts.", file, setting,
                f"Make '{node.id}' come after '{step}', with a 'next' setting.",
            )
        elif dag.nodes[step].choose:
            self.error(f"'{step}' is a choice, so it passes nothing on.", file, setting,
                       "Use the output of a step before it.")
        else:
            self.check_result(file, setting, reference, dag.nodes[step], required=bool(node.choose))

    def results_of(self, node: WorkflowNode) -> Results | None:
        """Return what a step is known to give back, or None if nobody can tell."""
        if node.foreach:
            return {REPEATED: Result(kind="list")}
        return self._named_by(node)

    def _named_by(self, node: WorkflowNode) -> Results | None:
        if node.handler:
            return self.handler_results.get(node.handler)
        found = self.agents.get(node.agent or "")
        return found[1].returns if found and node.agent not in self.broken else None

    def check_result(
        self, file: str, setting: str, reference: str, source: WorkflowNode, required: bool = False
    ) -> None:
        """Check that an earlier step gives back what this one takes from it."""
        results = self.results_of(source)
        # Without named results such a workflow runs today, so it only gets a warning
        report = self.error if required or self._named_by(source) else self.warn
        step, field, *names = reference.split(".") + [""]
        repeats = setting.endswith(".foreach")
        name = names[0] if field == "artifacts" else ""
        if not name:
            if repeats:
                report("A step can only repeat for a list.", file, setting,
                       self._lists_of(step, results))
        elif source.foreach:
            if name not in (REPEATED, "error_index"):
                report(
                    f"'{step}' repeats, so it only gives back a list called '{REPEATED}'.",
                    file, setting, f"Use {step}.artifacts.{REPEATED}.",
                )
        elif results is None:
            return
        elif not results:
            use = "" if repeats else f", or use {step}.text"
            report(
                f"'{step}' doesn't give back named results, so this would be empty.", file, setting,
                f"Say what it gives back, with returns{use}.",
            )
        elif name not in results:
            report(
                f"'{step}' doesn't give back '{name}'.", file, setting,
                suggest(name, results, "results"),
            )
        elif repeats and results[name].kind != "list":
            report(f"'{name}' isn't a list.", file, setting, self._lists_of(step, results))

    @staticmethod
    def _lists_of(step: str, results: Results | None) -> str:
        if results is None:
            return f"Use one that '{step}' gives back, such as {step}.artifacts.items."
        lists = [name for name, result in results.items() if result.kind == "list"]
        if lists:
            return f"Choose one of its lists: {', '.join(lists)}."
        return f"'{step}' has no lists. Add one to what it gives back."

    # ── Agents ───────────────────────────────────────────────────────────────

    def missing_code(
        self, kind: str, name: str, known: Iterable[str], file: str, setting: str
    ) -> None:
        fix = suggest(name, known, f"{kind}s")
        if self.setup_not_run:
            self.warn(
                f"The {kind} '{name}' isn't in tools/. It may come from {SETUP_FILE}.", file, setting,
                f"{fix} To check {SETUP_FILE} too, add --setup.",
            )
        else:
            self.error(f"There is no {kind} called '{name}'.", file, setting, fix)

    def check_tools(self, file: str, config: AgentConfig) -> None:
        for name in config.tools:
            if name in self.tool_files and name not in self.tools:
                self.error(f"The tool '{name}' has a mistake in {self.tool_files[name][0]}.", file,
                           "tools", "Correct it there.")
            elif name not in self.tools:
                self.missing_code("tool", name, self.tools, file, "tools")
        for name in config.require_approval:
            if name in config.tools:
                continue  # Already checked above
            if name in self.tools:
                self.error(
                    f"'{name}' needs approval, but this agent doesn't use it.", file,
                    "require_approval", "Add it to tools, or remove it here.",
                )
            else:
                self.missing_code("tool", name, self.tools, file, "require_approval")
        if config.tool_definitions:
            self.warn(
                "tool_definitions isn't used. Tools are described by their Python functions.", file,
                "tool_definitions", "Remove it.",
            )

    def check_params(self, file: str, config: AgentConfig) -> None:
        if not config.returns:
            return
        for name, inside in _FORMS_IN_PARAMS:
            value = config.params.get(name)
            if name in config.params if inside is None else (
                isinstance(value, Mapping) and inside in value
            ):
                self.error(
                    f"'{name}{f'.{inside}' if inside else ''}' is also set by returns.", file,
                    "params", "Remove one of them.",
                )

    def check_context_name(self, name: str, file: str, setting: str) -> None:
        if name not in self.context and name not in self.broken:
            self.error(
                f"There is no context file called '{name}'.", file, setting,
                suggest(name, self.context, "context files"),
            )

    def check_context(self, file: str, config: AgentConfig) -> None:
        for name in config.context_files:
            self.check_context_name(name, file, "context_files")

    def check_profile(self, file: str, profile: ContextProfile) -> None:
        for conditional in profile.conditional_includes:
            try:
                _check_condition(conditional.condition.strip())
            except RuleConditionError:
                self.error(
                    f"This condition can't be understood: {conditional.condition}", file,
                    "conditionalIncludes", "Write it like: 'word' in message",
                )

    def check_prompt(
        self, file: str, config: AgentConfig, prompt: str, repeated: Collection[str]
    ) -> None:
        unfilled = self.names_used(config, prompt)
        if self.filled_in is None:
            unfilled &= LOOP_NAMES
        else:
            unfilled -= set(self.filled_in)
        if config.name in repeated:
            unfilled -= LOOP_NAMES
        for name in sorted(unfilled):
            fix = (
                "It only works in a repeated step, which has foreach."
                if name in LOOP_NAMES else f"Give it a value when you run, with --var {name}=..."
            )
            self.warn(
                f"Nothing fills in {{{{{name}}}}}, so the model would see it as written.",
                file, None, fix,
            )

    def texts_of(self, domain: str | None) -> dict[str, bool]:
        """Return the context files that come with a domain."""
        return self.texts_used(self.domains[domain]) if domain else {}

    def texts_used(self, config: AgentConfig | DomainConfig) -> dict[str, bool]:
        """Return every context file an agent might include, and whether only on a condition."""
        found: dict[str, bool] = {}

        def include(names: Iterable[str], maybe: bool) -> None:
            for name in names:
                if name in found and (maybe or not found[name]):
                    continue  # Nothing new, which also ends a circle
                found[name] = maybe
                if profile := self.profiles.get(name):
                    include(profile.includes, maybe)
                    for conditional in profile.conditional_includes:
                        include(conditional.include_list(), True)

        include(config.context_files, False)
        return found

    def names_used(
        self, config: AgentConfig, prompt: str, domain: str | None = None
    ) -> set[str]:
        """Return every ``{{name}}`` an agent's prompt might contain.

        Args:
            domain: The one that it is reached through, whose shared text it then gets too.
        """
        used = [*self.texts_used(config), *self.texts_of(domain)]
        texts = [prompt, *(self.context.get(name, "") for name in used)]
        return {name for text in texts for name in PromptTemplate(text).variables()}

    # ── The rest ─────────────────────────────────────────────────────────────

    def unused_files(self) -> list[Path]:
        """Return the config files that only other applications use."""
        return sorted([
            *([] if self.asking.files else self.files.matching("", ROUTER_FILE)),
            *self.files.matching("agents", "*.memory.md"),
        ])

    def report_unused(self) -> None:
        for path in self.unused_files():
            self.warn(
                "This file isn't used when running a project.", self.show(path), None,
                "You can leave it if another application reads it.",
            )

    def check_models(
        self, settings: ProjectSettings, env: Mapping[str, str], running: bool
    ) -> None:
        providers: set[str] = set()
        for file, config, _ in self.agents.values():
            chosen = choose_model(config, settings)
            if isinstance(chosen, Problem):
                self.error(chosen.message, file, chosen.setting, chosen.fix or "")
            else:
                providers.add(chosen[0])
        providers |= self.asking.providers
        packages, keys = {}, {}
        for name in sorted(providers):
            found = self.model_problems[name] = []
            if problem := package_problem(name, settings):
                found.append(packages.setdefault(problem.fix, problem))
            if problem := key_problem(name, settings, env):
                problem = replace(problem, severity="error" if running else "warning")
                found.append(keys.setdefault(problem.setting, problem))
        self.problems += [*packages.values(), *keys.values()]

    # ── Asking ───────────────────────────────────────────────────────────────

    @property
    def domains(self) -> dict[str, DomainConfig]:
        """Those that can be used, by name."""
        return self.asking.domains

    @property
    def domain_files(self) -> dict[str, list[str]]:
        return self.asking.files

    @property
    def router_files(self) -> dict[str, list[str]]:
        """The file that says where messages go first, if there is one."""
        return {"router": [self.show(path) for path in paths]} if (
            paths := self.files.matching("", ROUTER_FILE)) else {}

    def top_level(self) -> Level | None:
        """Return the domains that a message can go to, or None if there are none."""
        return self.asking.level(None)

    def level_in(self, domain: str) -> Level:
        """Return what a message can go to in a domain."""
        level = self.asking.level(domain)
        assert level is not None
        return level

    def files_for_asking(self, domain: str | None) -> list[UsedFile]:
        """Return the files that choosing uses, and the shared text of the chosen domain."""
        used = [UsedFile(self.asking.router_file, "router", "router")] if self.asking.router_file else []
        if domain:
            used += [UsedFile(file, "domain", domain) for file in self.domain_files[domain]]
        return used + [
            UsedFile(self.show(self.context_path(text)), "text", text, maybe)
            for text, maybe in self.texts_of(domain).items() if text in self.context]

    def problems_for_asking(self) -> list[Problem]:
        """Return the problems that matter to choosing where a message goes."""
        matter = [*self.for_everything, *self.asking.problems]
        for provider in self.asking.providers:
            matter += self.model_problems.get(provider, ())
        return [problem for problem in self.problems if problem in matter]

    # ── What a run needs ─────────────────────────────────────────────────────

    def _agents_in(self, kind: RunKind, name: str) -> list[str]:
        if kind == "agent":
            return [name]
        workflow = self.workflows.get(name)
        steps = workflow.nodes if workflow else []
        return list(dict.fromkeys(node.agent for node in steps if node.agent))

    def _servers_of(self, tools: Iterable[str]) -> list[str]:
        """Return the servers that some tools are from."""
        found = [self.tools_by_file[file] for tool in tools for file in self.tool_files.get(tool, ())]
        return list(dict.fromkeys(
            tool.server.name for tool in found if isinstance(tool, ServerTool)))

    def files_used(self, kind: RunKind, name: str) -> list[UsedFile]:
        """Return the config files that one workflow or agent uses."""
        used = []
        if kind == "workflow":
            used += [UsedFile(file, kind, name) for file in self.workflow_files.get(name, ())]
        agents = self._agents_in(kind, name)
        used += [
            UsedFile(file, "agent", agent)
            for agent in agents for file in self.agent_files.get(agent, ())
        ]
        tools = [name for agent in agents if agent in self.agents
                 for name in self.agents[agent][1].tools]
        used += [
            UsedFile(file, "tool", tool)
            for tool in dict.fromkeys(tools) for file in self.tool_files.get(tool, ())
        ]
        used += [
            UsedFile(file, "server", server)
            for server in self._servers_of(tools) for file in self.server_files[server]
        ]
        texts: dict[str, bool] = {}
        for agent in agents:
            if agent in self.agents:
                for text, maybe in self.texts_used(self.agents[agent][1]).items():
                    texts[text] = maybe and texts.get(text, True)
        return used + [
            UsedFile(self.show(self.context_path(text)), "text", text, maybe)
            for text, maybe in texts.items()
        ]

    def problems_for(self, kind: RunKind, name: str) -> list[Problem]:
        """Return the problems that matter to one workflow or agent."""
        used = self.files_used(kind, name)
        files = {each.file for each in used if each.file != SETTINGS_FILE}
        matter = list(self.for_everything)
        for each in used:
            if each.file == SETTINGS_FILE:
                matter += self.server_problems_in(each.file, each.name)
        for agent in self._agents_in(kind, name):
            if agent in self.agents:
                chosen = choose_model(self.agents[agent][1], self.settings)
                if not isinstance(chosen, Problem):
                    matter += self.model_problems.get(chosen[0], ())
        return [problem for problem in self.problems if problem in matter or problem.file in files]

    def server_problems_in(self, file: str, name: str) -> list[Problem]:
        """Return a server's own problems. Programs share a file with the settings."""
        return [
            problem for problem in self.problems if problem.file == file and (
                file != SETTINGS_FILE
                or (problem.setting or "").split(".")[:2] == ["servers", name])
        ]

    def files_for(self, kind: str, address: str) -> tuple[str, list[str]]:
        """Find something that has a file by its name, or by its file if others have the same name.

        Args:
            kind: "agent", "workflow", "tool", "server", "domain" or "router".

        Returns:
            Its name, and the files that define it, which is more than one if a name is shared.

        Raises:
            KeyError: if there is no such thing.
        """
        known = {
            "agent": self.agent_files, "workflow": self.workflow_files, "tool": self.tool_files,
            "server": self.server_files, "domain": self.domain_files, "router": self.router_files,
        }[kind]
        if address in known:
            return address, known[address]
        for name, files in known.items():
            if address in files:
                return name, [address]
        raise KeyError(address)

    def get_agent(self, name: str) -> tuple[AgentConfig, str]:
        return self.agents[name][1:]

    def get_profile(self, name: str) -> ContextProfile | None:
        return self.profiles.get(name)

    def get_context_body(self, name: str) -> str | None:
        return self.context.get(name)


def name_of(path: Path, meta: Mapping[str, Any]) -> str:
    """Return what a file calls itself, or else its file name."""
    name = meta.get("name")
    return name if name and isinstance(name, str) else path.name.split(".")[0]


def leads_elsewhere(name: str) -> bool:
    """Whether a name, used in a path, could lead out of a run's folder."""
    parts = name.replace("\\", "/").split("/")
    return ".." in parts or (len(parts) > 1 and not parts[0])


def _check_condition(condition: str) -> None:
    """Raise RuleConditionError if any part of a condition can't be understood.

    Evaluating it isn't enough, because that stops as soon as the result is known.
    """
    rules = RuleEvaluator()
    for separator in (" or ", " and "):  # In the order eval_expr looks for them
        parts = rules._split_compound(condition, separator)
        if len(parts) > 1:
            break
    for part in parts:
        rules._eval_atomic(part.strip(), {})


def _setting_names(kind: type[BaseModel]) -> set[str]:
    names = set()
    for name, field in kind.model_fields.items():
        names.add(name)
        if field.alias:
            names.add(field.alias)
        if isinstance(field.validation_alias, AliasChoices):
            names.update(str(choice) for choice in field.validation_alias.choices)
    return names


def _places_of(node: WorkflowNode) -> list[tuple[str, str]]:
    """Return the steps that a node can lead to, each with the setting that names it."""
    if not node.choose:
        return [("next", step) for step in node.next_nodes()]
    return [
        *((f"paths.{number}.to", step) for number, path in enumerate(node.paths) for step in path.to),
        *(("otherwise", step) for step in node.otherwise or []),
    ]

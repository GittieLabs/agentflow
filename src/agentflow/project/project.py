"""Running a project's workflows and agents."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Iterator, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import asdict, dataclass, fields, is_dataclass, replace
from datetime import date
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any, Literal

from agentflow._threads import in_thread
from agentflow.agent.context import ContextAssembler
from agentflow.agent.runtime import AgentExecutor
from agentflow.agent.tool_runner import (
    ToolApproval,
    ToolApprovalRequest,
    ToolApprover,
)
from agentflow.config.resolver import ContextResolver
from agentflow.config.schemas import AgentConfig, WorkflowConfig
from agentflow.events import (
    ALL_EVENTS,
    ERROR,
    FOREACH_ITERATION,
    LLM_CALL_COMPLETED,
    NODE_COMPLETED,
    NODE_SKIPPED,
    NODE_STARTED,
    PATH_CHOSEN,
    PLACE_CHOSEN,
    EventBus,
)
from agentflow.project.asking import CouldNotChoose, Place, choose
from agentflow.project.checks import ProjectChecker, UsedFile, inspect_project
from agentflow.project.config_files import ConfigFiles
from agentflow.project.describe import (
    ProjectDescription,
    Target,
    agent_target,
    asking_of,
    domains_of,
    graph_of,
    single_step,
    values_of,
    workflow_target,
)
from agentflow.project.details import (
    AgentDetails,
    WorkflowDetails,
    agent_details,
    sendable,
    workflow_details,
)
from agentflow.project.editing import Edit, Editor
from agentflow.project.git import IN_DOCKER, Git, GitView
from agentflow.project.models import choose_model, create_provider
from agentflow.project.problems import Problem, ProjectError, closest, listed
from agentflow.project.python_files import SETUP_FILE, ProjectSetup, hash_files, load_python
from agentflow.project.runs import RunEvent, RunKind, RunRecord, RunStore, now, secret_values
from agentflow.project.servers import (
    Looked,
    ServerPage,
    ServerTarget,
    missing_package,
    seen_in,
    server_page_of,
    servers_of,
)
from agentflow.project.settings import SETTINGS_FILE, ProjectSettings, load_environment, load_settings
from agentflow.project.tools import (
    MOST_TRIES,
    ToolPage,
    ToolTarget,
    TooManyTries,
    always_ask,
    page_of,
    registry_for,
    tools_of,
    try_python,
)
from agentflow.protocols import LLMProvider
from agentflow.session.scratchpad import Scratchpad
from agentflow.storage.filesystem import FileSystemStorage
from agentflow.tools._call import WebServiceTool
from agentflow.tools._safe import Called, ToolFailed
from agentflow.tools.mcp_server import ServerTool, secrets_of
from agentflow.tools.registry import ToolRegistry
from agentflow.tools.web_service import WebTool
from agentflow.transcript import messages_to_json
from agentflow.types import Message, NodeOutput
from agentflow.workflow.executor import HandlerFn, WorkflowExecutor, WorkflowNodeError
from agentflow.workflow.node import NodeRunner

if TYPE_CHECKING:
    from agentflow.tools._connect import Connections

logger = logging.getLogger("agentflow.project")

OnEvent = Callable[[RunEvent], Awaitable[None]]
NOBODY = "Nothing here answers this message."
UPDATE_EVERY = 5.0  # Seconds. A record left alone for a minute counts as interrupted


class Project:
    """A folder of config files and Python tools that can be checked and run.

    Config files are read again for each run. Python files, and API keys, are
    read once, here. Opening a folder with mistakes in it doesn't raise;
    ``check()`` describes them. ::

        async with Project("my-project") as project:
            run = await project.start("report", "Write about tea")
            print((await run.wait()).answer)
    """

    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder).resolve()
        self.runs = RunStore(self.folder / ".agentflow" / "runs", ())
        self._env = load_environment(self.folder)
        self.runs.add_secrets(secret_values(self._env))
        self._python = load_python(self.folder)
        self._setup: ProjectSetup | None = None  # Set while the project is open
        self._setup_context: AbstractAsyncContextManager[Any] | None = None
        self._active: set[Run] = set()
        self._providers: dict[tuple[str, str, str], LLMProvider] = {}
        self._tries = 0  # Going on now
        self._open_connections: set[Connections] = set()  # Of looks and tries
        self._file_labels: dict[str, str] = {}  # As their files were last read
        self.editor = Editor(self)  # Changes agents and shared text
        self._git: tuple[str, Git] | None = None  # For the config folder with this name

    # ── Opening and closing ──────────────────────────────────────────────────

    async def __aenter__(self) -> Project:
        setup = ProjectSetup(self._python)
        if self._python.setup is not None:
            context = self._python.setup(setup)
            try:
                await context.__aenter__()
            except ProjectError:
                raise
            except Exception as exc:
                raise self._setup_error("starting", exc) from exc
            self._setup_context = context
        self._setup = setup
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        context, self._setup_context = self._setup_context, None
        self._setup = None
        try:
            await asyncio.gather(
                *(run.cancel() for run in list(self._active)),
                *(each.close() for each in list(self._open_connections)))
        finally:
            if context is not None:
                # The error isn't passed on: raised at the ``yield``, it would skip
                # shutdown code that isn't in a ``finally``
                try:
                    await context.__aexit__(None, None, None)
                except Exception as error:
                    raise self._setup_error("shutting down", error) from error

    # ── Checking ─────────────────────────────────────────────────────────────

    def tool_label(self, name: str) -> str:
        """Return what to call a tool when showing it to a person."""
        info = self._python.tools.get(name)
        return info.label if info else self._file_labels.get(name, name)

    async def check(
        self, setup: bool = False, variables: Collection[str] = (), running: bool = False
    ) -> list[Problem]:
        """Return the project's problems, errors first.

        Args:
            variables: Names that will be given values when running.
            setup: Run ``project.py`` too, to know what it adds. It may connect
                to real systems.
            running: Be as strict as when starting a run. A missing key is then an error.
        """
        if not setup or self._setup is not None:
            return self._check(running, variables)[1]
        try:
            async with self:
                return self._check(running, variables)[1]
        except ProjectError as exc:
            return [*exc.problems, *self._check(running, variables)[1]]

    def describe(self) -> ProjectDescription:
        """Return what can be run, and what is stopping it, from the files as they are now."""
        settings, problems, found = self._inspect(running=True, variables=None)
        now_on_disk, loaded = hash_files(self.folder), self._python.hashes
        description = ProjectDescription(
            name=settings.name if settings else self.folder.name,
            problems=problems,
            restart_needed=sorted(
                name for name in {*now_on_disk, *loaded}
                if now_on_disk.get(name) != loaded.get(name)
            ),
        )
        if found is not None:
            def targets(kind: RunKind, known: dict[str, list[str]]) -> list[Target]:
                make = workflow_target if kind == "workflow" else agent_target
                return [
                    replace(
                        make(self._with_only(found, file, files), name),
                        problems=self._hide(found.problems_for(kind, name)),
                        address=file if len(files) > 1 else name, file=file,
                        same_name=[other for other in files if other != file],
                    )
                    for name, files in known.items() for file in files
                ]

            description.workflows = targets("workflow", found.workflow_files)
            description.agents = targets("agent", found.agent_files)
            description.texts = self.editor.texts_in(found)
            description.tools = [
                replace(tool, problems=self._hide(tool.problems))
                for tool in tools_of(self._python, self._registry, found)
            ]
            description.servers = [
                replace(server, problems=self._hide(server.problems))
                for server in servers_of(found, description.tools)
            ]
            description.domains = [
                replace(domain, problems=self._hide(domain.problems)) for domain in domains_of(found)]
            if asking := asking_of(found):
                description.asking = replace(asking, problems=self._hide(asking.problems))
            description.tool_labels = {
                tool.name: tool.label for tool in description.tools if tool.kind != "project"
            }
            description.deleted = self.editor.deleted_from(found.root)
            folders = [found.root, *(path for path in found.files.folders() if path.name in {
                "agents", "domains", "shared", "tools", "workflows"})]
            if not all(os.access(path, os.W_OK) for path in folders):
                docker = " in Docker" if IN_DOCKER.exists() else ""
                description.editing = f"no permission{docker}"
            self._add_git(description, found)
        return self._hide_in(description)

    def _add_git(self, description: ProjectDescription, found: ProjectChecker) -> None:
        """Say where files stand in Git."""
        git = self._git_for(found)
        view = git.look()
        if view is None:
            if git.missing():
                description.git_missing = "docker" if IN_DOCKER.exists() else "here"
            return
        for targets in (description.workflows, description.agents):
            targets[:] = [replace(each, git=view.file(each.file)) for each in targets]
        description.texts = [replace(each, git=view.file(each.file)) for each in description.texts]
        description.tools = [
            replace(each, git=view.file(each.file)) if each.file else each
            for each in description.tools
        ]
        description.servers = [
            replace(each, git=view.file(each.file)) for each in description.servers]
        description.domains = [
            replace(each, git=view.file(each.file)) for each in description.domains]
        router = found.asking.router_file
        if description.asking and router:
            description.asking = replace(description.asking, git=view.file(router))
        description.to_commit = view.to_commit({
            **({router: "where messages go"} if router else {}),
            **{each.file: each.name for each in description.domains},
            **{each.file: each.label for each in description.servers if each.kind == "address"},
            **{tool.file: tool.label for tool in description.tools if tool.kind in ("web", "server")},
            **{text.file: text.label for text in description.texts},
            **{each.file: each.name for each in (*description.workflows, *description.agents)},
        })

    def _git_for(self, found: ProjectChecker) -> Git:
        context = found.settings.context
        if self._git is None or self._git[0] != context:
            places = [context, SETTINGS_FILE, "tools", SETUP_FILE]
            self._git = context, Git(self.folder, places)
        return self._git[1]

    def _versions_used(
        self, view: GitView | None, files: list[UsedFile], unsaved: set[str]
    ) -> list[dict[str, Any]]:
        """Return which version of each file a run uses."""
        if view is None:
            return []
        once: dict[str, UsedFile] = {}
        for each in files:
            before = once.setdefault(each.file, each)
            once[each.file] = replace(before, maybe=before.maybe and each.maybe)
        used = [asdict(each) for each in once.values()]
        if (self.folder / SETTINGS_FILE).exists():
            used.append(
                {"file": SETTINGS_FILE, "kind": "settings", "name": SETTINGS_FILE, "maybe": False})
        nothing = {"state": None, "commit": None, "committed_at": None}
        for each in used:
            git = view.file(each["file"])
            each.update(asdict(git) if git else nothing)
            if each["file"] in unsaved:
                each["state"] = "unsaved"
        return used

    def _with_only(self, found: ProjectChecker, file: str, files: list[str]) -> ProjectChecker:
        """Return the project as it would be if only one of some files with the same name existed."""
        others = {found.paths[other]: None for other in files if other != file}
        if not others:
            return found
        alone = self._inspect(running=False, variables=None, files=ConfigFiles(found.root, others))[2]
        assert alone is not None
        return alone

    def details(self, kind: RunKind, name: str) -> AgentDetails | WorkflowDetails:
        """Return how an agent or workflow is set up, from the files as they are now.

        Args:
            name: Its name, or its file if others have the same name.

        Raises:
            KeyError: if there isn't one, or its file can't be read.
        """
        _, _, found = self._inspect(running=False, variables=None)
        if found is None:
            raise KeyError(name)
        name, [file, *_] = found.files_for(kind, name)
        known = found.agent_files if kind == "agent" else found.workflow_files
        found = self._with_only(found, file, known[name])
        if kind == "workflow":
            return self._hide_in(workflow_details(found, name, self._python.handlers))
        tools = {
            tool.name: (tool.label, tool.description)
            for tool in tools_of(self._python, self._registry, found)
        }
        return self._hide_in(agent_details(found, name, tools, always_ask(self._python, found)))

    def tool_page(self, address: str) -> ToolPage:
        """Return everything about a tool, from the files as they are now.

        Args:
            address: Its name, or its file if others have the same name.

        Raises:
            KeyError: if there isn't one.
        """
        found, tool = self._find_tool(address)
        return self._hide_in(page_of(tool, self._python, self._registry, found, self._env))

    def _find_tool(self, address: str) -> tuple[ProjectChecker, ToolTarget]:
        found = self._inspect(running=False, variables=None)[2]
        tools = tools_of(self._python, self._registry, found) if found else []
        for tool in tools:
            if address in (tool.address, tool.file if tool.kind in ("web", "server") else None):
                assert found is not None
                return found, tool
        raise KeyError(address)

    def server_page(self, address: str) -> ServerPage:
        """Return everything about a server, without connecting to it or starting it.

        Args:
            address: Its name, or its file if others have the same name.

        Raises:
            KeyError: if there isn't one.
        """
        found, server, tools = self._find_server(address)
        return self._hide_in(server_page_of(server, found, tools, self._env))

    def _find_server(self, address: str) -> tuple[ProjectChecker, ServerTarget, list[ToolTarget]]:
        found = self._inspect(running=False, variables=None)[2]
        if found is not None:
            tools = tools_of(self._python, self._registry, found)
            for server in servers_of(found, tools):
                # Several programs share one file, so it can't be used to find them
                if address in (server.address, server.file if server.kind == "address" else None):
                    return found, server, tools
        raise KeyError(address)

    async def look_at(self, name: str, edit: Edit | None = None) -> Looked:
        """Connect to a server, or start it, to see its tools. None of them is used.

        Args:
            name: Its name or file, as for ``server_page``. Not used with ``edit``.
            edit: A change to a server, to look without saving it.

        Raises:
            KeyError: if there isn't one.
            ProjectError: if ``edit`` has mistakes.
            TooManyTries: if many others are going on.
            NotThere, Changed: as for ``Editor.preview``.
        """
        with self._trying():
            if edit is not None:
                found, name = await in_thread(self._with_edit, edit)
                server = found.servers.get(name)
                problems: list[Problem] = []
            else:
                found, target, _ = await in_thread(self._find_server, name)
                server = (found.settings.programs[target.name] if target.kind == "program"
                          else found.servers_by_file[target.file])
                problems = [p for p in target.problems if p.severity == "error"]
            if server is None:
                first = problems[0] if problems else None
                return self._hide_in(Looked(
                    problem=f"{first.message} {first.fix or ''}".strip() if first else "It has a mistake."))
            if missing := missing_package(found.folder):
                return Looked(problem=missing)
            async with self._connected() as connections:
                try:
                    offered = await connections.offered(server)
                except ToolFailed as exc:
                    return self._hide_in(Looked(problem=str(exc)))
            return self._hide_in(seen_in(server, offered, found))

    @contextlib.contextmanager
    def _trying(self) -> Iterator[None]:
        if self._setup is None:
            raise RuntimeError("Open the project first, with 'async with project:'")
        if self._tries >= MOST_TRIES:
            raise TooManyTries
        self._tries += 1
        try:
            yield
        finally:
            self._tries -= 1

    @contextlib.asynccontextmanager
    async def _connected(self) -> AsyncIterator[Connections]:
        """Return what connects to servers, for one look or try."""
        connections = self._connections()
        self._open_connections.add(connections)
        try:
            yield connections
        finally:
            await connections.close()
            self._open_connections.discard(connections)

    async def try_tool(
        self, name: str, values: Mapping[str, Any], edit: Edit | None = None
    ) -> Called:
        """Use a tool without an agent. It isn't kept as a run, and nobody is asked.

        Args:
            name: Its name or file, as for ``tool_page``. Not used with ``edit``.
            edit: A change to a tool that has a file, to try without saving it.

        Raises:
            KeyError: if there isn't one.
            ProjectError: if its file, or ``edit``, has mistakes.
            TooManyTries: if many others are going on.
            NotThere, Changed: as for ``Editor.preview``.
        """
        with self._trying():
            tool: WebTool | ServerTool | None = None
            if edit is not None:
                found, name = await in_thread(self._with_edit, edit)
                tool = found.file_tools[name][1]
            else:
                found, target = await in_thread(self._find_tool, name)
                name = target.name
                if target.kind in ("web", "server"):
                    tool = found.tools_by_file[target.file]
                    if tool is None:
                        raise ProjectError(self._hide(
                            [p for p in target.problems if p.severity == "error"]))
            if isinstance(tool, ServerTool):
                if missing := missing_package(found.folder):
                    return Called(None, 0.0, None, missing, True, 0)
                async with self._connected() as connections:
                    called = await connections.use(tool, values)
            elif tool is not None:
                called = await WebServiceTool(tool, self._env).try_it(values)
            else:
                assert self._setup is not None
                called = await try_python(self._setup.registry, name, values)
            return self._hide_in(called)

    def _with_edit(self, edit: Edit) -> tuple[ProjectChecker, str]:
        """Return the project as an edit would leave it, and the name of what was edited."""
        plan = self.editor.plan(edit)
        if plan.preview.blocked:
            raise ProjectError([p for p in plan.preview.problems if p.severity == "error"])
        found = self._inspect(running=False, variables=None, files=plan.files)[2]
        assert found is not None
        return found, plan.preview.name

    @property
    def _registry(self) -> ToolRegistry | None:
        """The tools from Python, if the project is open."""
        return self._setup.registry if self._setup else None

    def _registry_for(
        self, found: ProjectChecker, connections: Connections | None = None
    ) -> ToolRegistry:
        assert self._setup is not None
        return registry_for(self._setup.registry, found, self._env, connections)

    def _connections(self) -> Connections:
        """Return what connects to servers. Close it, or a program is left running."""
        from agentflow.tools._connect import Connections

        return Connections(self.folder, self._env)

    def _handlers(self) -> dict[str, tuple[str, str]]:
        """Return each handler's label and description."""
        known = self._python.handlers
        names = {*known, *(self._setup.handlers if self._setup is not None else ())}
        return {
            name: (known[name].label, known[name].description) if name in known else (name, "")
            for name in names
        }

    def _hide_in(self, value: Any) -> Any:
        """Hide secrets everywhere in some details, and make them ready to send."""
        if is_dataclass(value) and not isinstance(value, type):
            return replace(value, **{
                part.name: self._hide_in(getattr(value, part.name)) for part in fields(value)
            })
        if isinstance(value, (list, tuple)):
            return type(value)(self._hide_in(item) for item in value)
        if isinstance(value, dict):
            return {self.runs.hide(str(key)): self._hide_in(item) for key, item in value.items()}
        if isinstance(value, set):
            return self._hide_in(list(value))
        return self.runs.hide(value) if isinstance(value, str) else sendable(value)

    def _check(
        self, running: bool = False, variables: Collection[str] | None = ()
    ) -> tuple[ProjectSettings | None, list[Problem]]:
        return self._inspect(running, variables)[:2]

    def _inspect(
        self, running: bool, variables: Collection[str] | None, files: ConfigFiles | None = None
    ) -> tuple[ProjectSettings | None, list[Problem], ProjectChecker | None]:
        settings, problems = load_settings(self.folder)
        if settings is None and not (self.folder / "context").is_dir():
            return None, self._hide([*problems, *self._python.problems]), None
        if settings is not None:
            # Providers may use keys whose names don't show that they are keys
            names = {p.api_key_env for p in settings.providers.values() if p.api_key_env}
            self.runs.add_secrets(secret_values(self._env, names))
        opened = self._setup
        found = inspect_project(
            self.folder, settings, self._python, self._env,
            running=running,
            extra_tools=opened.tool_names if opened else None,
            extra_handlers=opened.handlers if opened else None,
            variables=variables, settings_problems=problems, files=files,
        )
        keys = {key.variable for tool in found.tools_by_file.values() if tool for key in tool.keys}
        self.runs.add_secrets(secret_values(self._env, keys))
        for server in (*found.servers.values(), *filter(None, found.servers_by_file.values())):
            self.runs.add_secrets(secrets_of(server, self._env))
        self._file_labels = {name: tool.label for name, (_, tool) in found.file_tools.items()}
        return settings, self._hide(found.problems), found

    def _hide(self, problems: list[Problem]) -> list[Problem]:
        """Hide secrets, which an error raised by a project's code may contain."""
        hide = self.runs.hide
        return [
            replace(problem, message=hide(problem.message), fix=hide(problem.fix or "") or None)
            for problem in problems
        ]

    def _setup_error(self, doing: str, exc: Exception) -> ProjectError:
        return ProjectError(self._hide([Problem(
            "error", f"It failed while {doing}: {str(exc) or type(exc).__name__}", SETUP_FILE,
            fix="Correct the setup function, or what it connects to.",
        )]))

    # ── Running ──────────────────────────────────────────────────────────────

    async def start(
        self,
        target: str,
        message: str,
        *,
        kind: RunKind = "workflow",
        variables: Mapping[str, str] | None = None,
        approve: ToolApprover | None = None,
        on_event: OnEvent | None = None,
        edit: Edit | None = None,
    ) -> Run:
        """Start a workflow, or one agent, and return without waiting for it.

        Args:
            variables: Values for ``{{names}}`` in prompts and context files.
            approve: Decides on tools that need approval. Without it they are denied.
            on_event: Called with each event once it has been saved.
            edit: A change to use for this run without saving it.

        Raises:
            ProjectError: if there is no such workflow or agent, or it uses something with
                an error, or ``edit`` has.
            NotThere, Changed: as for ``Editor.preview``.
        """
        if self._setup is None:
            raise RuntimeError("Open the project first, with 'async with project:'")
        variables = dict(variables or {})
        plan = self.editor.plan(edit) if edit else None
        if plan and plan.preview.blocked:
            raise ProjectError([p for p in plan.preview.problems if p.severity == "error"])
        files = plan.files if plan else None
        settings, problems, found = self._inspect(True, variables, files)
        if found is not None:
            problems = self._hide(found.problems_for(kind, target))
        errors = [problem for problem in problems if problem.severity == "error"]
        if errors or settings is None or found is None:
            raise ProjectError(errors)
        known = found.workflows if kind == "workflow" else found.agents
        if target not in known:
            raise ProjectError([_unknown_target(target, kind, known, found.agents)])

        record = RunRecord.new(kind=kind, target=target, message=message, variables=variables)
        record.unsaved = bool(plan and plan.changes)
        view = await in_thread(self._git_for(found).look)
        unsaved = {found.show(change.path) for change in plan.changes} if plan else set()
        record.files = self._versions_used(view, found.files_used(kind, target), unsaved)
        work = self._work(settings, found, record, approve)
        return self._launch(Run(record, self.runs, work, on_event, problems))

    def _work(
        self, settings: ProjectSettings, found: ProjectChecker, record: RunRecord,
        approve: ToolApprover | None, domain: str | None = None,
    ) -> _Work:
        """Return what a run has to do, and keep its steps in the record."""
        assert self._setup is not None
        workflow = (
            found.workflows[record.target] if record.kind == "workflow" else single_step(record.target))
        record.graph = graph_of(workflow)
        agents = _Agents(self, settings, found, workflow, record, approve or _nobody_to_ask, domain)
        return _Work(workflow, agents, self._setup.handlers)

    def _launch(self, run: Run) -> Run:
        self.runs.create(run.record)
        self._active.add(run)
        run._begin(on_end=self._active.discard)
        return run

    # ── Asking ───────────────────────────────────────────────────────────────

    async def ask(
        self,
        message: str,
        *,
        variables: Mapping[str, str] | None = None,
        approve: ToolApprover | None = None,
        on_event: OnEvent | None = None,
    ) -> Run:
        """Choose the agent or workflow that suits a message, and run it.

        Returns without waiting. The run fails if nothing suits the message, or a model that
        chooses can't be reached. ``record.asked`` says where the message went, and why.

        Args:
            variables, approve, on_event: As for ``start``.

        Raises:
            ProjectError: if the project has no domains, or a mistake in how it chooses.
        """
        if self._setup is None:
            raise RuntimeError("Open the project first, with 'async with project:'")
        variables = dict(variables or {})
        settings, problems, found = self._ready_to_choose(variables)
        record = RunRecord.new(kind="ask", target="", message=message, variables=variables)
        record.asked = []
        view = await in_thread(self._git_for(found).look)
        record.files = self._versions_used(view, found.files_for_asking(None), set())

        async def find(run: Run) -> _Work:
            choosing = _Choosing(self, settings, found, message)
            place = await choosing.choose(run._while_choosing, run._went_to)
            domain = choosing.domain
            used = found.files_for_asking(domain)
            if place is None:
                raise CouldNotChoose(NOBODY)
            record.kind, record.target = place.kind, place.name  # type: ignore[assignment]
            record.files = self._versions_used(
                view, [*used, *found.files_used(record.kind, place.name)], set())
            problem, record.needs = self._cannot_run(found, place, domain, variables)
            if problem:
                raise CouldNotChoose(problem)
            run.problems += self._hide([
                each for each in found.problems_for(record.kind, place.name)
                if each not in run.problems])
            if self._setup is None:  # Closed meanwhile, which also cancels this run
                raise asyncio.CancelledError
            return self._work(settings, found, record, approve, domain)

        return self._launch(Run(record, self.runs, find, on_event, problems))

    async def where(self, message: str, *, edit: Edit | None = None) -> Where:
        """Say which agent or workflow a message would go to. Nothing runs, and nothing is saved.

        Args:
            edit: A change to use for this without saving it.

        Raises:
            ProjectError: as for ``ask``, or if ``edit`` has mistakes.
            TooManyTries: if many others are going on.
            NotThere, Changed: as for ``Editor.preview``.
        """
        with self._trying():
            settings, _, found = await in_thread(self._ready_to_choose, None, edit)
            steps: list[dict[str, Any]] = []
            tokens: dict[str, int] = {}

            async def went(step: dict[str, Any]) -> None:
                steps.append(step)

            async def count(event_type: str, data: dict[str, Any]) -> None:
                if event_type == LLM_CALL_COMPLETED:
                    _add(tokens, data["usage"])

            choosing = _Choosing(self, settings, found, message)
            try:
                place = await choosing.choose(count, went)
            except CouldNotChoose as exc:
                return self._hide_in(Where(steps, None, [], tokens, str(exc)))
            if place is None:
                return self._hide_in(Where(steps, None, [], tokens, NOBODY))
            problem, needs = self._cannot_run(found, place, choosing.domain, {})
            return self._hide_in(Where(
                steps, {"kind": place.kind, "name": place.name}, needs, tokens,
                None if needs else problem))

    def _ready_to_choose(
        self, variables: Mapping[str, str] | None, edit: Edit | None = None
    ) -> tuple[ProjectSettings, list[Problem], ProjectChecker]:
        """Return the project as it is now, if nothing stops it from choosing."""
        plan = self.editor.plan(edit) if edit else None
        if plan and plan.preview.blocked:
            raise ProjectError([p for p in plan.preview.problems if p.severity == "error"])
        settings, problems, found = self._inspect(True, variables, plan.files if plan else None)
        if found is not None:
            problems = self._hide(found.problems_for_asking())
        errors = [problem for problem in problems if problem.severity == "error"]
        if errors or settings is None or found is None:
            raise ProjectError(errors)
        if found.top_level() is None:
            raise ProjectError([Problem(
                "error", "This project has no domains, so there is nothing to choose from.",
                fix="Make a domain first, and say which agents and workflows belong to it.")])
        return settings, problems, found

    def _cannot_run(
        self, found: ProjectChecker, place: Place, domain: str | None, variables: Mapping[str, str]
    ) -> tuple[str | None, list[str]]:
        """Return why what was chosen can't run, and the values that it lacks."""
        assert place.kind != "domain"
        errors = self._hide([
            each for each in found.problems_for(place.kind, place.name) if each.severity == "error"])
        if errors:
            return "\n".join(str(each) for each in errors), []
        needs = [name for name in values_of(found, place.kind, place.name, domain)
                 if name not in variables]
        return f"To run '{place.name}', fill in: {', '.join(needs)}." if needs else None, needs

    def _provider(self, name: str, model: str, settings: ProjectSettings) -> LLMProvider:
        key = (name, model, repr(settings.providers.get(name)))
        if key not in self._providers:
            self._providers[key] = create_provider(name, model, settings, self._env)
        return self._providers[key]


class _HidingStorage(FileSystemStorage):
    """Hides secrets in everything it writes."""

    def __init__(self, folder: Path, runs: RunStore) -> None:
        super().__init__(folder)
        self._runs = runs

    async def write(self, path: str, content: str) -> None:
        await super().write(path, self._runs.hide(content))


class _Agents:
    """Creates the agents of one run, from the config files as they were when it started."""

    def __init__(
        self,
        project: Project,
        settings: ProjectSettings,
        found: ProjectChecker,
        workflow: WorkflowConfig,
        record: RunRecord,
        approve: ToolApprover,
        domain: str | None,
    ) -> None:
        assert project._setup is not None
        self._with_files = {name: tool for name, (_, tool) in found.file_tools.items()}
        has_servers = any(isinstance(tool, ServerTool) for tool in self._with_files.values())
        self._connections = project._connections() if has_servers else None
        self._tools = project._registry_for(found, self._connections)
        self._label = {name: info.label for name, info in project._python.tools.items()}
        asks = set(always_ask(project._python, found))
        self._workflow = workflow
        self._record = record
        self._approver = approve
        self._storage = _HidingStorage(
            project.runs.folder / record.id / "session", project.runs
        )
        self.variables = {"date": date.today().isoformat(), **record.variables}

        resolver = ContextResolver(found)
        seen = {**self.variables, "message": record.message}  # By conditions in profiles
        shared = [text for text in found.domains[domain].context_files
                  if text in found.context] if domain else None
        self._steps = {node.id: node for node in workflow.nodes}
        self._agents: dict[str, tuple[AgentConfig, str, LLMProvider]] = {}
        for name in {node.agent for node in workflow.nodes if node.agent}:
            config, prompt = found.get_agent(name)
            chosen = choose_model(config, settings)
            if isinstance(chosen, Problem):
                raise ProjectError([chosen])
            context = resolver.resolve(config.context_files, seen, shared)
            approval = asks.intersection(config.tools)
            self._agents[name] = (
                config.model_copy(update={
                    "provider": chosen[0],
                    "model": chosen[1],
                    "context_files": [],  # Already part of the prompt
                    "require_approval": sorted({*config.require_approval, *approval}),
                }),
                "\n".join([prompt, *(f"\n---\n{text}" for text in context)]),
                project._provider(*chosen, settings),
            )

    async def close(self) -> None:
        """Disconnect from servers, and stop those that are programs."""
        if self._connections is not None:
            await self._connections.close()

    async def _approve(self, request: ToolApprovalRequest) -> bool | ToolApproval:
        """Ask, saying what will really be called, even if the file has changed since."""
        name = request.call.name
        tool = self._with_files.get(name)
        return await self._approver(replace(
            request, label=tool.label if tool else self._label.get(name, name),
            calls=tool.calls if tool else None,
        ))

    def runner(self, node_id: str, events: EventBus) -> NodeRunner:
        node = self._steps[node_id]
        config, prompt, provider = self._agents[node.agent or ""]
        executor = AgentExecutor(
            config, prompt, provider,
            # Given tools but listing none, an agent would be offered all of them
            tools=self._tools if config.tools else None,
            context_assembler=ContextAssembler(self._storage),
            event_bus=events,
            approve_tool=self._approve,
        )
        scratchpad = Scratchpad(
            self._storage, self._record.id, node_id, workflow=self._workflow.name
        )
        return NodeRunner(node, executor, scratchpad)


class _Executor(WorkflowExecutor):
    """Reports each step's output as soon as it finishes."""

    def __init__(
        self, *args: Any, on_output: Callable[[NodeOutput], None], hide: Callable[[str], str],
        **options: Any,
    ) -> None:
        super().__init__(*args, **options)
        self._on_output = on_output
        self._hide_in = hide

    def _hide(self, text: str) -> str:
        return self._hide_in(text)

    async def _run_node(self, *args: Any, **options: Any) -> NodeOutput:
        output = await super()._run_node(*args, **options)
        self._on_output(output)
        return output


@dataclass(frozen=True)
class Where:
    """Where a message would go."""

    steps: list[dict[str, Any]]  # As in ``RunRecord.asked``
    to: dict[str, str] | None  # The kind and name of what would run
    needs: list[str]  # Values that it lacks
    tokens: dict[str, int]
    problem: str | None  # Why nothing would run


@dataclass(frozen=True)
class _Work:
    """What a run has to do."""

    workflow: WorkflowConfig
    agents: _Agents
    handlers: dict[str, HandlerFn]


class _Heard:
    """Passes events on to a function."""

    def __init__(self, tell: Callable[[str, dict[str, Any]], Awaitable[None]]) -> None:
        self.on_event = tell


class _Choosing:
    """Finds the place for one message, from the config files as they were when it was sent."""

    def __init__(
        self, project: Project, settings: ProjectSettings, found: ProjectChecker, message: str
    ) -> None:
        self._project = project
        self._settings = settings
        self._found = found
        self._message = message
        self.domain: str | None = None  # The one it went through

    async def choose(
        self,
        heard: Callable[[str, dict[str, Any]], Awaitable[None]],
        went: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> Place | None:
        """Return the agent or workflow, or None if nobody answers.

        Args:
            heard: Called with each event, such as a call of a model.
            went: Called with each choice as it is made.
        """
        bus = EventBus()
        for event_type in ALL_EVENTS:
            bus.on(event_type, _Heard(heard))
        level = self._found.top_level()
        while True:
            assert level is not None
            asks = level.model is not None and len(level.places) > 1
            try:
                llm = self._project._provider(*level.model, self._settings) if asks and level.model else None
            except Exception as exc:
                raise CouldNotChoose(f"The model couldn't be asked: {exc}") from exc
            chosen = await choose(level, self._message, llm, bus)
            await went({
                "kind": chosen.to.kind if chosen.to else None,
                "name": chosen.to.name if chosen.to else None,
                "how": chosen.how, "why": self._project.runs.hide(chosen.why),
            })
            if chosen.to is None or chosen.to.kind != "domain":
                return chosen.to
            self.domain = chosen.to.name
            level = self._found.level_in(self.domain)


class Run:
    """A workflow or agent that has been started, or a choice of one."""

    def __init__(
        self,
        record: RunRecord,
        runs: RunStore,
        work: _Work | Callable[[Run], Awaitable[_Work]],
        on_event: OnEvent | None,
        problems: list[Problem],
    ) -> None:
        """
        Args:
            work: What to do, or what finds that out first.
        """
        self.problems = problems  # Warnings about what it uses
        self._record = record
        self._runs = runs
        self._work = work if isinstance(work, _Work) else None
        self._find = None if isinstance(work, _Work) else work
        self._on_event = on_event
        self._events = EventBus()
        for event_type in ALL_EVENTS:
            self._events.on(event_type, self)
        self._task: asyncio.Task[None] | None = None
        self._cancelling = False
        self._cancelled_as: Literal["cancelled", "interrupted"] = "cancelled"
        self.version = 0  # Rises with every change to the record or events

    @property
    def id(self) -> str:
        return self._record.id

    @property
    def record(self) -> RunRecord:
        """What is known so far."""
        return self._record

    async def wait(self) -> RunRecord:
        """Wait for the run to end. Giving up waiting doesn't stop it."""
        if self._task is not None and not self._task.done():
            await asyncio.wait({self._task})
        if self._task is not None and not self._task.cancelled():
            self._task.result()  # Raises if the record couldn't be saved
        return self._record

    async def cancel(
        self, as_status: Literal["cancelled", "interrupted"] = "cancelled"
    ) -> RunRecord:
        """Stop the run, and wait until it has stopped.

        A tool that isn't ``async`` can't be interrupted, and finishes on its own.

        Args:
            as_status: "interrupted" if nobody chose to stop this run.
        """
        if self._task is not None and not self._task.done() and not self._cancelling:
            self._cancelling = True
            self._cancelled_as = as_status
            self._task.cancel()
        record = await self.wait()
        if record.status == "running":  # Cancelled before it had begun
            self._end(self._cancelled_as)
        return record

    def _begin(self, on_end: Callable[[Run], None]) -> None:
        self._task = asyncio.create_task(self._execute())
        self._task.add_done_callback(lambda task: on_end(self))

    async def _execute(self) -> None:
        updates = asyncio.create_task(self._keep_fresh())
        try:
            if self._work is None:
                assert self._find is not None
                self._work = await self._find(self)
                self.version += 1
                self._save()
            agents = self._work.agents
            executor = _Executor(
                self._work.workflow, lambda node_id: agents.runner(node_id, self._events), self._events,
                dict(self._work.handlers), on_output=self._keep_output, hide=self._runs.hide,
            )
            outputs = await executor.run(self._record.message, self._record.id, agents.variables)
        except asyncio.CancelledError:
            self._end(self._cancelled_as)
        except (CouldNotChoose, ProjectError) as exc:  # Only while choosing
            self._end("failed", str(exc))
        except WorkflowNodeError as exc:
            only = self._record.kind == "agent"
            cause = exc.original
            while isinstance(cause, WorkflowNodeError):  # Repeated steps wrap it twice
                cause = cause.original
            reason = str(cause) or type(cause).__name__
            self._step(exc.node_id)["error"] = self._runs.hide(reason)
            self._end("failed", reason if only else f"The step '{exc.node_id}' failed: {reason}")
        except Exception as exc:
            logger.exception("Run %s failed", self._record.id)
            self._end("failed", str(exc) or type(exc).__name__)
        else:
            self._record.answer = self._answer(executor, self._work.workflow, outputs)
            failed = any(step["status"] == "failed" for step in self._record.steps.values())
            self._end("completed_with_errors" if failed else "completed")
        finally:
            updates.cancel()
            if self._work is not None:
                await self._disconnect(self._work.agents)

    async def _disconnect(self, agents: _Agents) -> None:
        closing = asyncio.create_task(agents.close())
        while not closing.done():  # Being cancelled again must not leave a program running
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.wait([closing])
        if not closing.cancelled() and (problem := closing.exception()):
            logger.error("Run %s: couldn't disconnect", self._record.id, exc_info=problem)

    async def _while_choosing(self, event_type: str, data: dict[str, Any]) -> None:
        """Record what happens before anything was chosen. No step is running yet."""
        if event_type == LLM_CALL_COMPLETED:
            _add(self._record.tokens, data["usage"])
        await self.on_event(event_type, {**data, "choosing": True})

    async def _went_to(self, step: dict[str, Any]) -> None:
        assert self._record.asked is not None
        self._record.asked.append(step)
        self._save()
        await self.on_event(PLACE_CHOSEN, step)

    @staticmethod
    def _answer(
        executor: WorkflowExecutor, workflow: WorkflowConfig, outputs: dict[str, NodeOutput]
    ) -> str:
        """Return what the last steps gave back. Steps that weren't chosen gave nothing."""
        nodes = {node.id: node for node in workflow.nodes if node.id in outputs}
        last = {
            name for name, node in nodes.items()
            if not node.choose and not any(step in nodes for step in node.next_nodes())
        }
        # A choice that ends the run has no output, so what led to it is the answer
        waiting = [] if last else [name for name, node in nodes.items() if node.choose]
        seen: set[str] = set()
        while waiting:
            choice = waiting.pop()
            seen.add(choice)
            for name in executor.dag.predecessors(choice):
                if name in nodes and not nodes[name].choose:
                    last.add(name)
                elif name in nodes and name not in seen:
                    waiting.append(name)
        final = [name for name in nodes if name in last]
        if len(final) == 1:
            return outputs[final[0]].text
        return "\n\n".join(f"## {step}\n\n{outputs[step].text}" for step in final)

    def _end(self, status: Any, error: str | None = None) -> None:
        self._record.status = status
        self._record.error = self._runs.hide(error) if error else None
        self._record.finished_at = now()
        for step in self._record.steps.values():
            if step["status"] == "running":
                step["status"] = "cancelled"
        self.version += 1
        self._runs.save(self._record)

    async def _keep_fresh(self) -> None:
        while True:
            await asyncio.sleep(UPDATE_EVERY)
            self._save()

    def _save(self) -> None:
        try:
            self._runs.save(self._record)
        except OSError:
            logger.warning("Couldn't save run %s", self._record.id, exc_info=True)

    # ── Recording ────────────────────────────────────────────────────────────

    async def on_event(self, event_type: str, data: dict[str, Any]) -> None:
        """Record an event of this run, then pass it on."""
        self._update_steps(event_type, data)
        event = self._runs.append_event(self._record.id, event_type, data)
        self.version += 1
        if self._on_event is not None:
            await self._on_event(event)

    def _step(self, node_id: str) -> dict[str, Any]:
        return self._record.steps.setdefault(node_id, {
            "status": "running", "input": "", "output": "", "error": None,
            "messages": None, "iterations": [], "tokens": {}, "lists": [], "results": [],
        })

    def _update_steps(self, event_type: str, data: dict[str, Any]) -> None:
        if not data.get("node"):
            return
        step = self._step(data["node"])
        if event_type == NODE_STARTED:
            step["input"] = data["input"]
            self._save()
        elif event_type == LLM_CALL_COMPLETED:
            for totals in (step["tokens"], self._record.tokens):
                _add(totals, data["usage"])
        elif event_type == FOREACH_ITERATION:
            step["iterations"].append(
                {"input": data["input"], "output": data["output"], "messages": None}
            )
        elif event_type == ERROR:
            step["status"], step["error"] = "failed", self._runs.hide(data["error"])
            self._save()
        elif event_type == PATH_CHOSEN:
            step["chose"] = {name: data[name] for name in ("paths", "to", "why")}
        elif event_type == NODE_SKIPPED:
            step["status"] = "not_chosen"
        elif event_type == NODE_COMPLETED:
            step["status"] = "failed" if data["error"] else "completed"

    def _keep_output(self, output: NodeOutput) -> None:
        step = self._step(output.node_id)
        step["output"] = output.text
        # Later steps can repeat for each item in one of these
        step["lists"] = sorted(
            str(name) for name, value in output.artifacts.items() if isinstance(value, list)
        )
        step["results"] = [
            {"name": name, "value": output.artifacts[name]}
            for name in output.returns or () if name in output.artifacts
        ]
        step["messages"] = _conversation(output.messages)
        for kept, iteration in zip(step["iterations"], output.iterations):
            kept["messages"] = _conversation(iteration.messages)
        self.version += 1
        self._save()


def _add(totals: dict[str, int], usage: Mapping[str, int]) -> None:
    for name, count in usage.items():
        totals[name] = totals.get(name, 0) + count


def _conversation(messages: list[Message]) -> str | None:
    if not messages:
        return None
    try:
        return messages_to_json(messages)
    except (TypeError, ValueError):  # A handler can put anything in a message
        logger.warning("A step's conversation couldn't be saved", exc_info=True)
        return None


async def _nobody_to_ask(request: ToolApprovalRequest) -> ToolApproval:
    return ToolApproval(False, "this tool needs approval, and nobody was there to give it")


def _unknown_target(
    target: str, kind: str, known: Collection[str], agents: Collection[str]
) -> Problem:
    fix = f"The {kind}s here are: {listed(known)}."
    if match := closest(target, known):
        fix = f"Did you mean '{match}'? {fix}"
    if target in agents:
        fix = "It's an agent. To run it by itself, use --agent, or kind='agent' in Python."
    return Problem("error", f"There is no {kind} called '{target}'.", fix=fix)

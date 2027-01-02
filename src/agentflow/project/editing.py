"""Changing what a project is made of, for people who don't edit files.

An edit is some changed fields, and what to start from. It is turned into new
file contents in memory, and the whole project is checked with those in place.
Showing, trying and saving a change all go through that, and only saving writes.
"""
from __future__ import annotations

import difflib
import hashlib
import re
import threading
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import ValidationError

from agentflow.config.parser import parse_prompt_string
from agentflow.config.schemas import AgentConfig
from agentflow.project.checks import ALWAYS_FILLED_IN, ProjectChecker, name_of
from agentflow.project.chosen_tools import (
    NOT_READ,
    SERVER_FIELDS,
    Chosen,
    can_read_rows,
    chosen_from,
    ended,
    kept_changes,
    new_tool,
    removed_from,
    row_of,
    wrong_tools,
)
from agentflow.project.config_files import ConfigFiles
from agentflow.project.describe import workflow_target
from agentflow.project.domain_form import (
    DOMAIN_FIELDS,
    ROUTER_FIELDS,
    ROUTER_NAME,
    are_members,
    are_rules,
    both,
    field_of,
    fields_from,
    is_rules,
    wrong_rules,
)
from agentflow.project.domain_form import settings_from as domain_settings
from agentflow.project.domains import NO_MODEL, ROUTER_FILE
from agentflow.project.git import GitFile
from agentflow.project.models import choose_model, key_problem, package_problem
from agentflow.project.problems import Problem
from agentflow.project.python_files import SETUP_FILE
from agentflow.project.runs import HIDDEN
from agentflow.project.saving import FileChange, NotSaved, Version, Versions, write_all
from agentflow.project.settings import PROVIDER_TYPES, SETTINGS_FILE, ProjectSettings, value_problem
from agentflow.project.settings_text import (
    REMOVE,
    CantEdit,
    SettingPath,
    change,
    change_blocks,
    change_named,
    change_steps,
    new_file,
    read_settings,
)
from agentflow.project.choice_values import rule_values
from agentflow.project.steps import SETTINGS, StepProblem, apply_steps, steps_of
from agentflow.project.tools import ToolKind, tools_of
from agentflow.project.tool_form import (
    BY_HAND,
    ROWS,
    TOOL_FIELDS,
    can_read,
    input_setting,
    place_of,
    settings_for_new,
    settings_from,
    values_of,
    wrong_rows,
)
from agentflow.results import INPUTS, RESULTS, Results, Words, name_problem, read_results, rows_of, setting_of
from agentflow.tools.mcp_server import (
    KEY_IN_NOTES,
    NOT_INSTALLED,
    McpServer,
    ServerTool,
    is_same,
    is_server_tool,
)
from agentflow.tools.web_service import KEY_IN_TEXT, NOTHING_SAID, WebTool, names_in
from agentflow.workflow.node import is_plain_text

if TYPE_CHECKING:
    from agentflow.project.project import Project

EditKind = Literal["agent", "text", "workflow", "tool", "server", "domain", "router"]
LIMITS = ("max_tokens", "max_tool_rounds", "max_total_tokens", "max_seconds")
LISTS = ("tools", "require_approval", "context_files")
_TOOL_LISTS = ("tools", "require_approval", "requireApproval")
AGENT_FIELDS = ("name", "description", "provider", "model", *LISTS, *LIMITS, "returns", "body")
TEXT_FIELDS = ("name", "body")
WORKFLOW_FIELDS = ("name", "description", "steps")
NEW_TEXT_FOLDER = "shared"
RUNS_TO_LEARN_FROM = 50

_AGENT_ENDING, _TEXT_ENDING = ".prompt.md", ".context.md"
_FIELDS: dict[EditKind, tuple[str, ...]] = {
    "agent": AGENT_FIELDS, "text": TEXT_FIELDS, "workflow": WORKFLOW_FIELDS,
    "tool": TOOL_FIELDS, "server": SERVER_FIELDS, "domain": DOMAIN_FIELDS, "router": ROUTER_FIELDS,
}
_PLACES = {
    "agent": ("agents", _AGENT_ENDING), "workflow": ("workflows", ".workflow.md"),
    "tool": ("tools", ".tool.md"), "server": ("tools", ".server.md"),
    "domain": ("domains", ".domain.md"),
}
_AGENT_NAME = re.compile(r"[^\W_][\w -]{0,59}")
_TEXT_NAME = re.compile(r"[^\W_][\w-]{0,59}")
_HOLDS_A_KEY = "This contains an API key, so it can't be shown or edited here."
_IN_SETTINGS = f"This is set in {SETTINGS_FILE}."
_SERVERS_WORDS = "These are the server's words."
_FROM_A_SERVER = ("approval", "label", "name", "seconds", "take")  # What people choose about such a tool


class NotThere(KeyError):
    """What an edit starts from doesn't exist."""


class Changed(Exception):
    """The file isn't as it was when editing began."""


@dataclass(frozen=True)
class Start:
    """What an edit starts from."""

    source: Literal["new", "file", "version", "copy"]
    # Of the file, or the one to copy. If others have the same name, where the file is instead
    name: str | None = None
    version: str | None = None


@dataclass(frozen=True)
class Edit:
    """Changes to one thing that has a file. None means going back to the default."""

    kind: EditKind
    start: Start
    hash: str | None  # Of the file when editing began, or None if there wasn't one
    changes: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Use:
    """Something that uses what is being edited."""

    kind: Literal["workflow", "agent", "text", "domain", "router"]
    name: str
    file: str


@dataclass(frozen=True)
class Editable:
    """Something that has a file, as it is there, with secrets hidden."""

    kind: EditKind
    name: str
    file: str | None  # None if it's new
    hash: str | None
    values: dict[str, Any]
    others: dict[str, Any]  # Settings that have no field
    problems: list[Problem]
    locked: dict[str, str]  # Fields that can't be edited, and why
    unreadable: str | None  # The file's text, if its settings can't be read
    used_by: list[Use]
    same_name: list[str] = field(default_factory=list)  # Other files that use its name


@dataclass(frozen=True)
class ProviderChoice:
    name: str
    why_not: str | None  # Why it can't be used yet


@dataclass(frozen=True)
class ToolChoice:
    name: str
    label: str
    description: str
    always_asks: bool  # Its code, or its file, says it needs approval
    kind: ToolKind = "python"


@dataclass(frozen=True)
class NamedResult:
    """Something that an agent or a function gives back."""

    name: str
    kind: str
    choices: list[str] = field(default_factory=list)  # The answers it can have, if only some


@dataclass(frozen=True)
class HandlerChoice:
    """A Python function that a step can use."""

    name: str
    label: str
    description: str
    lists: list[str]  # The names of the lists it has made in past runs
    results: list[NamedResult] | None = None  # None if it doesn't say what it gives back


@dataclass(frozen=True)
class TextTarget:
    """A shared text."""

    name: str  # As agents refer to it, such as "shared/style.context.md"
    label: str
    used_by: list[str] = field(default_factory=list)  # Agents
    editable: bool = True
    file: str = ""
    git: GitFile | None = None


@dataclass(frozen=True)
class Choices:
    """What an agent or a step can be given."""

    providers: list[ProviderChoice]
    models: dict[str, list[str]]  # Used in this project, by provider
    tools: list[ToolChoice]
    texts: list[TextTarget]
    defaults: dict[str, Any]
    agents: list[str]
    handlers: list[HandlerChoice]
    results: dict[str, list[NamedResult]] = field(default_factory=dict)  # By agent
    workflows: list[str] = field(default_factory=list)
    domains: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ShownChange:
    """What would change in one file."""

    file: str
    was: str | None  # Its old name, if it would be moved
    lines: list[tuple[Literal["same", "added", "removed", "gap"], str]]


@dataclass(frozen=True)
class Tryable:
    """An agent or workflow that an edit can be tried with."""

    name: str
    variables: list[str]


@dataclass(frozen=True)
class Preview:
    """What saving an edit would do."""

    name: str  # Of the result
    files: list[ShownChange]
    problems: list[Problem]  # Those that matter to this edit
    blocked: bool  # Whether the problems stop it from being saved
    tries: list[Tryable]
    says: list[str] = field(default_factory=list)  # To read before saving
    asks: bool = False  # Whether it can be seen where a message would go with it


@dataclass
class Plan:
    """An edit worked out, but not written."""

    preview: Preview
    changes: list[FileChange] = field(default_factory=list)
    files: ConfigFiles | None = None  # The project as it would be


@dataclass(frozen=True)
class _Opened:
    path: Path | None  # Where it is, or was. None for something new
    current: str | None  # What is there now
    text: str  # What the edit starts from
    name: str | None  # What it is called now, if that is known
    is_program: bool = False  # A server whose settings are in agentflow.yaml
    chosen: tuple[Chosen, ...] = ()  # A server's tools, which are edited with it

    @property
    def hash(self) -> str | None:
        """What tells whether anything that an edit could change has changed."""
        if self.current is None:
            return None
        return hash_of("\0".join([
            self.current, *(part for tool in self.chosen for part in (tool.file, tool.text))]))


@dataclass(frozen=True)
class _Taken:
    """A step's use of one of an agent's results."""

    path: Path
    workflow: str
    step: str
    place: SettingPath
    reference: str  # Such as "plan.artifacts.title"
    result: str


class _Refused(Exception):
    """An edit has mistakes that leave nothing to check."""

    def __init__(self, *problems: Problem) -> None:
        super().__init__()
        self.problems = list(problems)


def hash_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


class Editor:
    """Opens, checks and saves edits to one project."""

    def __init__(self, project: Project) -> None:
        self._project = project
        self._versions = Versions(project.folder / ".agentflow" / "versions")
        self._saving = threading.Lock()  # Also for reading, which could find a save half done

    # ── Looking ──────────────────────────────────────────────────────────────

    def open(self, kind: EditKind, start: Start) -> Editable:
        """Return what an edit would start from.

        Raises:
            NotThere: if there is no such thing.
        """
        with self._saving:
            found = self._inspect()
            opened = self._open(found, kind, start)
        name = opened.name if start.source == "file" else None
        values, others, locked, unreadable = self._fields(kind, opened)
        if start.source == "copy":
            values["name"] = ""
            locked.pop("name", None)
        file = found.show(opened.path) if opened.path and opened.current is not None else None
        problems = [p for p in found.problems if p.file == file] if start.source == "file" else []
        if opened.is_program and file:
            problems = found.server_problems_in(file, name or "")
        if kind in ("tool", "server"):
            problems = _at_rows(problems, file, values)
        if kind in ("domain", "router"):
            problems = [replace(each, setting=field_of(each.setting)) for each in problems]
        return Editable(
            kind=kind, name=name or "", file=file,
            hash=opened.hash,
            values=self._project._hide_in(values), others=self._project._hide_in(others),
            problems=self._project._hide(problems), locked=locked,
            unreadable=None if unreadable is None else self._project.runs.hide(unreadable),
            used_by=[use for use, _, _ in self._uses(found, kind, name)[0]] if name else [],
            same_name=self._same_name(found, kind, name, file) if name and file else [],
        )

    def texts(self) -> list[TextTarget]:
        """Return the project's shared text."""
        return self.texts_in(self._inspect())

    def texts_in(self, found: ProjectChecker) -> list[TextTarget]:
        used: dict[str, list[str]] = {}
        for agent, (_, config, _) in found.agents.items():
            for name in found.texts_used(config):
                used.setdefault(name, []).append(agent)
        return [
            TextTarget(
                name, _label(name), sorted(used.get(name, ())), name not in found.profiles,
                found.show(found.context_path(name)),
            )
            for name in sorted(self._text_names(found))
        ]

    def choices(self) -> Choices:
        """Return what there is to choose from when editing an agent or a workflow."""
        found, env = self._inspect(), self._project._env
        settings = found.settings
        models: dict[str, set[str]] = {}
        if settings.provider and settings.model and not self._holds_a_key(settings.model):
            models[settings.provider] = {settings.model}
        for _, config, _ in found.agents.values():
            chosen = choose_model(config, settings)
            if not isinstance(chosen, Problem) and not self._holds_a_key(chosen[1]):
                models.setdefault(chosen[0], set()).add(chosen[1])
        providers = []
        for name in _providers(settings):
            problem = package_problem(name, settings) or key_problem(name, settings, env)
            why_not = f"{problem.message} {problem.fix}" if problem else None
            providers.append(ProviderChoice(name, why_not))
        lists = self._lists_made()
        defaults = {name: AgentConfig.model_fields[name].default for name in LIMITS}
        return self._project._hide_in(Choices(
            providers=providers,
            models={name: sorted(known) for name, known in models.items()},
            tools=[
                ToolChoice(tool.name, tool.label, tool.description, tool.asks, tool.kind)
                for tool in sorted(
                    {tool.name: tool for tool in reversed(tools_of(
                        self._project._python, self._project._registry, found))}.values(),
                    key=lambda tool: tool.name,
                )
            ],
            texts=self.texts_in(found),
            defaults={**defaults, "provider": settings.provider, "model": settings.model},
            agents=sorted(name for name in found.agents if not self._holds_a_key(name)),
            handlers=[
                HandlerChoice(
                    name, label, about, sorted(lists.get(name, ())),
                    _named(found.handler_results.get(name)),
                )
                for name, (label, about) in sorted(self._project._handlers().items())
            ],
            results={
                name: _named(config.returns) or []
                for name, (_, config, _) in found.agents.items() if not self._holds_a_key(name)
            },
            workflows=sorted(name for name in found.workflow_files if not self._holds_a_key(name)),
            domains=sorted(name for name in found.domain_files if not self._holds_a_key(name)),
        ))

    def _lists_made(self) -> dict[str, set[str]]:
        """Return the names of the lists that each handler has made in recent runs."""
        found: dict[str, set[str]] = {}
        for record in self._project.runs.list(limit=RUNS_TO_LEARN_FROM):
            for step in record.graph:
                made = record.steps.get(step["id"])
                # A repeated step makes a list of results, whatever its function does
                if step.get("handler") and not step.get("repeats") and isinstance(made, dict):
                    found.setdefault(step["handler"], set()).update(
                        name for name in made.get("lists", ())
                        if HIDDEN not in name and "." not in name and name.strip()
                    )
        return found

    # ── Changing ─────────────────────────────────────────────────────────────

    def preview(self, edit: Edit) -> Preview:
        """Return what saving an edit would do. Nothing is written.

        Raises:
            NotThere: if what it starts from doesn't exist.
            Changed: if the file has changed since editing began.
        """
        return self.plan(edit).preview

    def plan(self, edit: Edit) -> Plan:
        """Like ``preview``, with the files as they would be."""
        with self._saving:
            return self._plan(edit)

    def save(self, edit: Edit) -> str:
        """Save an edit, and return the name of the result.

        Raises:
            NotThere, Changed: as for ``preview``.
            NotSaved: if the edit has mistakes, or the files can't be written.
        """
        with self._saving:
            plan = self._plan(edit)
            if plan.preview.blocked:
                errors = [p for p in plan.preview.problems if p.severity == "error"]
                raise NotSaved("This has mistakes, so it wasn't saved.", errors)
            if plan.changes:
                self._write(plan.changes)
            return plan.preview.name

    def delete(self, kind: EditKind, name: str, hash: str) -> None:
        """Delete something that isn't used, or whose name another file has too.

        It can be restored.

        Raises:
            NotThere: if there is no such thing.
            Changed: if the file has changed since it was shown.
            NotSaved: if something uses it, or it can't be deleted.
        """
        with self._saving:
            found = self._inspect()
            opened = self._open(found, kind, Start("file", name))
            assert opened.path is not None and opened.current is not None
            if opened.hash != hash:
                raise Changed
            if opened.is_program:
                raise NotSaved(f"This is set in {SETTINGS_FILE}, so it can't be deleted here.")
            file = found.show(opened.path)
            last = opened.name and not self._same_name(found, kind, opened.name, file)
            if kind == "server":
                chosen = opened.chosen if last else ()
                if used := list(self._tools_used(found, chosen)):
                    raise NotSaved(f"{' '.join(used)[:-1]}, so this can't be deleted.")
                self._write([FileChange(path, text, None, why="deleted") for path, text in (
                    (opened.path, opened.current), *((tool.path, tool.text) for tool in chosen))])
                return
            if opened.name and last:
                uses, in_the_way = self._uses(found, kind, opened.name)
                if files := [*(use.file for use, _, _ in uses), *in_the_way]:
                    raise NotSaved(f"This is used in {', '.join(files)}, so it can't be deleted.")
            self._write([FileChange(opened.path, opened.current, None, why="deleted")])

    def versions(self, kind: EditKind, name: str) -> list[Version]:
        """Return the earlier versions of something, newest first."""
        found = self._inspect()
        opened = self._open(found, kind, Start("file", name))
        path = opened.path
        assert path is not None
        if opened.is_program:
            return []
        return self._versions.of(path.relative_to(found.root))

    def deleted(self) -> list[Version]:
        """Return the last version of everything that has been deleted, newest first."""
        return self.deleted_from(self._inspect().root)

    def deleted_from(self, root: Path) -> list[Version]:
        return [
            version for version in self._versions.latest()
            if version.kind in _FIELDS and not (root / version.path).exists()
        ]

    def _write(self, changes: list[FileChange]) -> None:
        root = self._inspect().root
        try:
            write_all(root, self._versions, changes)
        except FileExistsError as exc:
            raise Changed from exc

    # ── Opening ──────────────────────────────────────────────────────────────

    def _inspect(self, files: ConfigFiles | None = None) -> ProjectChecker:
        found = self._project._inspect(running=False, variables=None, files=files)[2]
        if found is None:
            raise NotThere("project")
        return found

    def _open(self, found: ProjectChecker, kind: EditKind, start: Start) -> _Opened:
        if start.source == "new":
            if kind == "router" and found.router_files:  # There can only be one
                raise Changed
            return _Opened(None, None, "", None)
        if kind == "server" and start.source == "copy":  # Two would differ in nothing but their names
            raise NotThere(start.name)
        if start.source == "version":
            version = self._versions.find(start.version or "")
            if version is None or version.kind != kind:
                raise NotThere(start.version)
            path, text = found.root / version.path, self._versions.text(version)
        elif kind != "text":
            try:
                called, files = found.files_for(kind, start.name or "")
                if files[0] == SETTINGS_FILE:
                    if called != start.name:  # Several programs share it
                        raise KeyError(start.name)
                    path = found.folder / SETTINGS_FILE
                    text = _read(path)
                    return _Opened(path, text, text, called, True, self._chosen(found, called))
                path = found.paths[files[0]]
            except KeyError as exc:
                raise NotThere(start.name) from exc
            text = _read(path)
        else:
            if start.name not in self._text_names(found):
                raise NotThere(start.name)
            path = found.context_path(start.name or "")
            text = _read(path)
        if start.source == "copy":
            return _Opened(None, None, text, None)
        current = _read(path) if path.exists() else None
        name = self._name_now(found, kind, path, current)
        return _Opened(
            path, current, text, name,
            chosen=self._chosen(found, name) if kind == "server" and name else ())

    def _chosen(self, found: ProjectChecker, server: str) -> tuple[Chosen, ...]:
        return tuple(chosen_from(found, server, _read))

    def _name_now(
        self, found: ProjectChecker, kind: EditKind, path: Path, current: str | None
    ) -> str | None:
        if current is None:
            return None
        if kind == "text":
            return _text_key(found.root, path)
        file = found.show(path)
        return next((name for name, files in _files(found, kind).items() if file in files), None)

    def _same_name(
        self, found: ProjectChecker, kind: EditKind, name: str, file: str
    ) -> list[str]:
        """Return the other files that use something's name."""
        if kind == "text":  # Shared text is known by its file
            return []
        return [other for other in _files(found, kind).get(name, ()) if other != file]

    def _text_names(self, found: ProjectChecker) -> set[str]:
        return {*found.context, *(name for name in found.broken if name.endswith(_TEXT_ENDING))}

    def _fields(
        self, kind: EditKind, opened: _Opened
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, str], str | None]:
        """Return a file's fields, its other settings, and why some can't be edited.

        The last is the text of a file whose settings can't be read.
        """
        names = _FIELDS[kind]
        if opened.is_program:
            return {"tools": [row_of(tool) for tool in opened.chosen]}, {}, {
                name: _IN_SETTINGS for name in names if name != "tools"}, None
        why = ""
        try:
            _plain(opened.text)
            settings, body = read_settings(opened.text)
        except CantEdit as exc:
            why = str(exc)
            try:
                settings, body = parse_prompt_string(opened.text)
            except Exception:  # Whatever is wrong with it, it can still be shown
                return {}, {}, dict.fromkeys(names, why), opened.text
        wrong: dict[str, str] = {}
        if kind in ("domain", "router"):
            values, others, unclear = fields_from(kind, settings)
            values["body"] = body
            wrong = dict.fromkeys(unclear, BY_HAND)
        elif kind == "text":
            name = opened.path.name.removesuffix(_TEXT_ENDING) if opened.path else ""
            values, others = {"name": name, "body": body}, settings
            if settings.get("type") == "profile":
                why = why or "This file chooses other files, so it has to be edited by hand."
        else:
            if "requireApproval" in settings and "require_approval" not in settings:
                settings["require_approval"] = settings.pop("requireApproval")
            values = {name: settings[name] for name in names if name in settings}
            others = {name: value for name, value in settings.items() if name not in names}
            values["body"] = body
        if kind in ("tool", "server"):
            rows, wrong = values_of(values)
            values |= rows
        if kind == "server":
            values["tools"] = [row_of(tool) for tool in opened.chosen]
        if "returns" in values:
            try:
                values["returns"] = [
                    {**row, "was": row["name"]} for row in rows_of(read_results(values["returns"]))
                ]
            except ValidationError as exc:
                wrong["returns"] = " ".join([BY_HAND, *value_problem(exc.errors()[0])])
        locked = {
            name: why or _HOLDS_A_KEY
            for name in names if why or self._holds_a_key(values.get(name))
        }
        if wrong:
            locked = {**wrong, **locked}
            values |= {name: [] for name in wrong if name not in values or kind not in ("domain", "router")}
        if kind == "tool" and is_server_tool(settings):
            locked |= {name: _SERVERS_WORDS for name in (*TOOL_FIELDS, "server", "tool", "schema")
                       if name not in _FROM_A_SERVER and name not in locked}
        if kind == "workflow":
            nodes = others.pop("nodes", None)
            try:
                values["steps"] = [asdict(step) for step in steps_of(nodes)]
            except CantEdit as exc:
                values["steps"] = []
                locked.setdefault("steps", str(exc))
            locked |= {
                f"steps.{step['id']}.{name}": _HOLDS_A_KEY
                for step in values["steps"] for name, value in step.items()
                if name != "others" and self._holds_a_key(value)
            }
        return values, others, locked, None

    def _holds_a_key(self, value: Any) -> bool:
        if isinstance(value, dict):
            return self._holds_a_key([*value, *value.values()])
        if isinstance(value, (list, tuple)):
            return any(self._holds_a_key(item) for item in value)
        return isinstance(value, str) and self._project.runs.has_secret(value)

    # ── Working out an edit ──────────────────────────────────────────────────

    def _plan(self, edit: Edit) -> Plan:
        found = self._inspect()
        try:
            opened = self._open(found, edit.kind, edit.start)
        except NotThere as exc:
            if edit.start.source == "file" and edit.hash:  # It was there before
                raise Changed from exc
            raise
        if opened.hash != edit.hash:
            raise Changed
        try:
            return self._work_out(found, opened, edit)
        except _Refused as exc:
            return Plan(Preview(
                opened.name or "", [], self._project._hide(exc.problems), blocked=True, tries=[],
            ))

    def _work_out(self, before: ProjectChecker, opened: _Opened, edit: Edit) -> Plan:
        changes = self._valid(before, opened, edit)
        try:
            text = _apply(edit, opened, changes)
        except CantEdit as exc:
            raise _Refused(_mistake(None, str(exc), before, opened.path)) from exc
        name, path = self._result(before, opened, edit, changes, text)

        left: list[str] = []  # Other files with the name it had
        moved = opened.current is not None and path != opened.path
        planned = [FileChange(path, None if moved else opened.current, text, why="edited")]
        rows: dict[str, str] = {}  # Where a server's tools are in the form, by file
        if moved:
            assert opened.path is not None
            planned.append(
                FileChange(opened.path, opened.current, None, why="renamed", moved_to=path))
        renamed = opened.name and name != opened.name and not (
            _is_as_kept(edit) and _settings_of(opened.current or "") is None
        )  # A broken file is known by its file name, which nothing meant to use
        results = self._results_renamed(before, opened, changes, text) if (
            edit.kind == "agent") else {}
        if edit.kind == "server":
            renamed = renamed and not opened.is_program
            follows = bool(renamed) and not self._same_name(
                before, "server", opened.name or "", before.show(opened.path or path))
            others, rows = self._with_tools(before, opened, name, follows, changes.get("tools"))
            planned += others
        elif opened.name and (renamed or results):
            planned += self._follow(
                before, edit.kind, opened.name, name if renamed else opened.name, results)
        if renamed and opened.name:
            planned[0] = FileChange(path, planned[0].before, text, why="renamed")
            left = self._same_name(before, edit.kind, opened.name, before.show(opened.path or path))
        planned = [change for change in planned if change.before != change.after]

        files = ConfigFiles(before.root, {change.path: change.after for change in planned})
        after = self._inspect(files)
        blocked = self._blocking(before, after, opened, edit, before.show(path), changes)
        known = {_same_problem(problem) for problem in before.problems}
        touched = {before.show(change.path) for change in planned} | {before.show(path)}
        if opened.is_program:
            touched.discard(SETTINGS_FILE)
        users = [name] if edit.kind == "agent" else [
            agent for agent, (_, config, _) in after.agents.items()
            if edit.kind == "text" and name in after.texts_used(config)
        ]
        tries = [
            Tryable(agent, sorted(after.names_used(*after.agents[agent][1:]) - ALWAYS_FILLED_IN))
            for agent in sorted(users)
            if agent in after.agents and len(after.agent_files[agent]) == 1
        ]
        if edit.kind == "workflow" and name in after.workflows and (
            len(after.workflow_files[name]) == 1
        ):
            tries = [Tryable(name, workflow_target(after, name).variables)]
        matter = after.problems_for(edit.kind, name) if edit.kind in ("agent", "workflow") else []
        if opened.is_program:
            matter = after.server_problems_in(SETTINGS_FILE, name)
        problems = [
            problem for problem in after.problems
            if problem in matter or problem.file in touched or _same_problem(problem) not in known
        ]
        if left and opened.name:
            problems += self._now_used(before, edit.kind, opened.name, left)
        says = []
        asks = False
        if edit.kind in ("domain", "router"):
            problems = [
                replace(each, setting=field_of(each.setting)) if each.file == before.show(path) else each
                for each in problems]
            stops = [each for each in after.problems_for_asking() if each.severity == "error"]
            asks = after.top_level() is not None and not blocked and not stops
        if renamed and opened.name and not left and edit.kind in ("agent", "workflow", "domain"):
            problems += _mentions_in_asking(after, edit.kind, opened.name)
        if edit.kind == "server":
            values = {**self._fields("server", _Opened(path, None, text, None))[0], **changes}
            problems = [
                replace(each, setting=rows[each.file]) if each.file in rows else each
                for each in _at_rows(problems, before.show(path), values)]
            says = _server_says(before, after, before.show(path), opened, changes.get("tools"))
        if edit.kind == "tool":
            if renamed and opened.name and not left:
                problems += _mentions(after, opened.name)
            values = {**self._fields("tool", _Opened(path, None, text, None))[0], **changes}
            problems = _at_rows(problems, before.show(path), values)
            says = _says(before, after, None if opened.current is None else before.show(
                opened.path or path), before.show(path), name)
        return Plan(
            Preview(
                name=name, files=self._shown(before, planned),
                problems=self._project._hide(problems), blocked=bool(blocked),
                tries=tries, says=says, asks=asks,
            ),
            planned, files,
        )

    def _valid(
        self, found: ProjectChecker, opened: _Opened, edit: Edit
    ) -> dict[str, Any]:
        """Return the changes that differ from what the edit starts from.

        Raises:
            _Refused: if any of them isn't allowed.
        """
        allowed = _FIELDS[edit.kind]
        values, _, locked, unreadable = self._fields(edit.kind, opened)
        if edit.start.source == "copy":
            values["name"] = ""
            locked.pop("name", None)
        problems = []
        changes = {}
        for name, value in edit.changes.items():
            if name in locked:
                wrong = locked[name]
            elif name not in allowed:
                wrong = "This can't be changed here."
            elif name == "tools" and edit.kind == "server":
                mistakes = self._wrong_tools(found, opened, value)
                problems += [_mistake(each, why, found, opened.path) for each, why in mistakes]
                if not mistakes:
                    changes[name] = value
                continue
            elif name in ("members", "rules", "ask_a_model"):
                shaped = {
                    "members": are_members, "ask_a_model": lambda value: isinstance(value, bool),
                    "rules": lambda value: are_rules(value, values["rules"]),
                }[name](value)
                wrong = None if shaped else NOT_READ
            elif name == "steps":
                steps, wrong_steps = self._steps(found, opened, value, locked)
                problems += wrong_steps
                if steps is not None:
                    changes[name] = steps
                continue
            elif name in ("always", "keys", "take"):
                value = [] if value is None and name != "take" else value
                mistakes = [("", NOT_READ)] if not can_read(name, value) else list(
                    wrong_rows(name, value, self._not_allowed))
                problems += [
                    _mistake(f"{name}.{place}" if place else name, why, found, opened.path)
                    for place, why in mistakes
                ]
                if not mistakes and (value or values.get(name) or name in values):
                    changes[name] = value
                continue
            elif name in ("returns", "inputs"):
                rows, wrong_ones = self._rows(
                    found, opened, value, values.get(name), name,
                    INPUTS if name == "inputs" else RESULTS)
                problems += wrong_ones
                if not wrong_ones and (rows or values.get(name) or value is None and name in values):
                    changes[name] = rows
                continue
            else:
                value = value.strip() if name == "name" and isinstance(value, str) else value
                wrong = self._wrong(edit.kind, name, value)
            if wrong:
                problems.append(_mistake(name, wrong, found, opened.path))
            elif not (_is_unset(value) and _is_unset(values.get(name))) or (
                value is None and name in values
            ):
                changes[name] = value
        if _is_as_kept(edit):
            return {}  # Whatever is wrong with it, they can have it back
        if edit.kind in ("domain", "router") and unreadable is None:
            problems += [
                _mistake(place, why, found, opened.path)
                for place, why in self._wrong_places(found, edit.kind, values, changes)]
        if edit.kind != "router" and opened.current is None and not (changes.get("name") or values.get("name")):
            if not any(problem.setting == "name" for problem in problems):
                problems.append(_mistake("name", "Give it a name.", found, None))
        if unreadable is not None:
            problems.append(_mistake(None, locked["body"], found, opened.path))
        if problems:
            raise _Refused(*problems)
        return changes

    def _wrong_places(
        self, found: ProjectChecker, kind: EditKind, now: Mapping[str, Any], changes: Mapping[str, Any]
    ) -> Iterator[tuple[str, str]]:
        """Yield what names something that isn't there. Old mistakes don't stop other changes."""
        known = {"agent": found.agent_files, "workflow": found.workflow_files}
        had, has = now.get("members") or [], changes.get("members", now.get("members")) or []
        pairs = [(each["kind"], each["name"]) for each in has]
        gone = next((each for each in has if each not in had and each["name"] not in known[each["kind"]]), None)
        if "members" in changes and (why := self._not_allowed([each["name"] for each in has])):
            yield "members", why
        elif gone:
            yield "members", f"There is no {gone['kind']} called '{gone['name']}'."
        elif "members" in changes and len(set(pairs)) < len(pairs):
            yield "members", "This is chosen twice."
        elif "members" in changes and not has:
            yield "members", "This domain has nothing in it."
        for text in changes.get("context_files") or ():
            if text not in (now.get("context_files") or ()) and text not in self._text_names(found):
                yield "context_files", f"There is no shared text called '{text}'."
                break
        if name := changes.get("fallback"):
            kinds = [each for each, names in known.items() if name in names]
            here = [each for each, member in pairs if member == name]
            if not kinds:
                yield "fallback", f"There is no agent or workflow called '{name}'."
            elif len(here or kinds) > 1:
                yield "fallback", both(name)
        if "rules" in changes or "members" in changes:
            domains = list(found.domain_files)
            rows = changes.get("rules", now.get("rules")) or []
            for place, why in wrong_rules(
                rows, now.get("rules") or [],
                [name for _, name in pairs] if kind == "domain" else domains,
                [each["name"] for each in had] if kind == "domain" else domains,
                "in this domain" if kind == "domain" else "a domain", self._not_allowed,
            ):
                yield f"rules.{place}", why

    def _steps(
        self, found: ProjectChecker, opened: _Opened, changes: Any, locked: Mapping[str, str]
    ) -> tuple[list[tuple[int | None, dict[Any, Any]]] | None, list[Problem]]:
        """Return a workflow's changed steps, or None if they are the same, and mistakes."""
        nodes = read_settings(opened.text)[0].get("nodes") if opened.text else None
        if not isinstance(changes, dict):
            return None, [_mistake("steps", NOT_READ, found, opened.path)]
        changed = changes.get("changed")
        problems = [
            _mistake(f"nodes.{step}.{SETTINGS.get(name, name)}", why, found, opened.path)
            for step, new in (changed if isinstance(changed, dict) else {}).items()
            for name in (new if isinstance(new, dict) else {})
            if (why := locked.get(f"steps.{step}.{name}"))
        ]
        if problems:
            return None, problems
        try:
            steps = apply_steps(nodes, changes, self._not_allowed)
        except StepProblem as exc:
            return None, [
                _mistake(".".join(["nodes", step, *([setting] if setting else [])])
                         if step or setting else "steps", message, found, opened.path)
                for step, setting, message in exc.problems
            ]
        same = [place for place, _ in steps] == list(range(len(nodes or [])))
        return (None if same and [step for _, step in steps] == (nodes or []) else steps), []

    def _rows(
        self, found: ProjectChecker, opened: _Opened, value: Any,
        now: list[dict[str, Any]] | None, setting: str, words: Words,
    ) -> tuple[list[dict[str, Any]], list[Problem]]:
        """Return what an agent should give back, or a tool needs, and the mistakes, by position."""
        rows = [] if value is None else value
        names = [row["name"] for row in now or []]
        was = [row.get("was") for row in rows if isinstance(row, dict)] if (
            isinstance(rows, list)) else []
        was = [name for name in was if name is not None]
        readable = _are_rows(rows) and (words is RESULTS or can_read(setting, rows))
        if not readable or any(name not in names for name in was) or (
            any(was.count(name) > 1 for name in was)
        ):
            return [], [_mistake(setting, NOT_READ, found, opened.path)]
        wrong = [
            _mistake(f"{setting}.{place}", message, found, opened.path)
            for place, message in self._wrong_rows(rows, words.one, words)
        ]
        return rows, wrong

    def _wrong_rows(self, rows: list[dict[str, Any]], what: str, words: Words) -> Iterator[
        tuple[str, str]
    ]:
        """Yield where a mistake is, and what it is. Parts of a list's items are rows too."""
        seen: set[str] = set()
        for number, row in enumerate(rows):
            name, each = row["name"], row.get("each")
            secret = [
                (field, why) for field in ("name", "about", "choices", "sent_as")
                if (why := self._not_allowed(row.get(field)))
            ]
            yield from ((f"{number}.{field}", why) for field, why in secret)
            if not name:
                yield f"{number}.name", "Give it a name."
            elif name in seen:
                yield f"{number}.name", f"Another {what} has this name."
            seen.add(name)
            if each:
                yield from (
                    (f"{number}.each.{place}", why) for place, why in self._wrong_rows(each, "part", words))
            if secret or what == "part":  # Parts are checked with the list they are in
                continue
            try:
                # With a stand-in for a name that was reported above
                read_results({name or "a": setting_of(row)}, words)
            except ValidationError as exc:
                for detail in exc.errors():
                    place = [str(part) for part in detail["loc"][1:]]
                    if len(place) > 1 and each:
                        part = next(n for n, part in enumerate(each) if part["name"] == place[1])
                        if not each[part]["name"] or self._not_allowed([each[part]["name"]]):
                            continue
                        place = ["each", str(part), *(place[2:] or ["name"])]
                    yield ".".join([str(number), *(place or ["name"])]), " ".join(
                        value_problem(detail))

    def _not_allowed(self, value: Any) -> str | None:
        """Say why some text can't be in a file."""
        if self._holds_a_key(value):
            return "This contains one of the project's API keys. Remove it."
        if any(HIDDEN in text for text in (value if isinstance(value, list) else [value])
               if isinstance(text, str)):
            return f"Replace {HIDDEN}, which stands for an API key."
        return None

    def _wrong(self, kind: EditKind, name: str, value: Any) -> str | None:
        """Say why a field can't have a value."""
        if why := self._not_allowed(value):
            return why
        if name == "name" and kind in ("tool", "server"):
            if not value:
                return "Give it a name."
            problem = name_problem(str(value), of_part=True)
            return " ".join(problem) if problem else None
        if kind == "tool" and name in ("approval", "seconds"):
            return None  # Reading the file says what is wrong
        if name == "name":
            pattern = _TEXT_NAME if kind == "text" else _AGENT_NAME
            if not value:
                return "Give it a name."
            if not isinstance(value, str) or not pattern.fullmatch(value):
                spaces = "" if kind == "text" else "spaces, "
                return (
                    f"Use up to 60 letters, numbers, {spaces}'-' and '_', starting with a "
                    "letter or number."
                )
            return None
        if value is None:
            return None
        if name in LISTS:
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                return "Choose from the list."
            return "This is chosen twice." if len(set(value)) < len(value) else None
        if name in LIMITS:
            number = isinstance(value, (int, float) if name == "max_seconds" else int)
            if not number or isinstance(value, bool) or not 0 < value < 10**12:
                return "Use a number above 0."
            return None
        return None if isinstance(value, str) else "Use text."

    def _result(
        self, found: ProjectChecker, opened: _Opened, edit: Edit, changes: Mapping[str, Any],
        text: str,
    ) -> tuple[str, Path]:
        """Return the name and file that an edit leads to."""
        if edit.kind == "text":
            folder = opened.path.parent if opened.path else found.root / NEW_TEXT_FOLDER
            path = opened.path if opened.path and "name" not in changes else (
                folder / f"{changes['name']}{_TEXT_ENDING}"
            )
            if path != opened.path or opened.current is None:
                taken = [
                    other for other in self._text_names(found)
                    if found.context_path(other) != opened.path or opened.current is None
                ]
                if _is_taken(_text_key(found.root, path), taken):
                    raise _Refused(_mistake("name", "Another text has this name.", found, None))
                same_but_case = str(path).casefold() == str(opened.path).casefold()
                if path != opened.path and same_but_case:
                    raise _Refused(_mistake(
                        "name", "Change more than capital letters, which some computers ignore.",
                        found, None))
            return _text_key(found.root, path), path

        if edit.kind == "router":
            return ROUTER_NAME, found.root / ROUTER_FILE
        path = opened.path
        if opened.is_program and opened.name and path:
            return opened.name, path
        settings = (_settings_of(text) or {}) if _is_as_kept(edit) else read_settings(text)[0]
        files = _files(found, edit.kind)
        folder_name, ending = _PLACES[edit.kind]
        stand_in = path or Path(edit.start.name or edit.kind)
        name = name_of(stand_in, settings)
        if name != opened.name:
            if _is_taken(name, [other for other in files if other != opened.name]):
                raise _Refused(
                    _mistake("name", f"Another {edit.kind} has this name.", found, path))
        if path is None:
            slug = name if edit.kind in ("tool", "server") else (
                re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or edit.kind)
            path = _free_path(found.root / folder_name, slug, ending)
        return name, path

    def _wrong_tools(
        self, found: ProjectChecker, opened: _Opened, rows: Any
    ) -> list[tuple[str, str]]:
        """Return what is wrong with the tools chosen from a server, and where."""
        chosen = list(opened.chosen)
        if opened.name and len(found.server_files[opened.name]) > 1:
            return [("tools", f"Two servers are called '{opened.name}'. Rename one first.")]
        twice = next((each.name for each in chosen if len(found.tool_files[each.name]) > 1), None)
        if twice:
            return [("tools", f"Two tools are called '{twice}'. Rename one first.")]
        if not can_read_rows(rows, chosen):
            return [("tools", NOT_READ)]
        taken = {name.lower() for name in _files(found, "tool")}
        wrong = [(f"tools.{place}", why)
                 for place, why in wrong_tools(rows, chosen, taken, self._not_allowed)]
        return wrong + [
            ("tools", f"{used[:-1]}, so it can't be removed.")
            for used in self._tools_used(found, removed_from(chosen, rows))]

    def _tools_used(self, found: ProjectChecker, tools: Iterable[Chosen]) -> Iterator[str]:
        """Say who uses each of some tools, if anyone does."""
        for tool in tools:
            uses, in_the_way = self._uses(found, "tool", tool.name)
            if users := [*(use.name for use, _, _ in uses), *in_the_way]:
                yield f"{' and '.join(users)} use{'s' if len(users) == 1 else ''} {tool.name}."

    def _with_tools(
        self, found: ProjectChecker, opened: _Opened, server: str, renamed: bool,
        rows: list[dict[str, Any]] | None,
    ) -> tuple[list[FileChange], dict[str, str]]:
        """Return the changes to a server's tools, and where each is in the form, by its file."""
        chosen, changes, places, problems = list(opened.chosen), [], {}, []
        for number, done in kept_changes(chosen, rows, server, renamed):
            place = "name" if number is None else f"tools.{number}"
            if isinstance(done, CantEdit):
                problems.append(_mistake(place, str(done), found, None))
                continue
            changes.append(done)
            if number is not None:
                places[found.show(done.path)] = place
        for number, row in enumerate(rows or ()):
            if row.get("was"):
                continue
            path = _free_path(found.root / _PLACES["tool"][0], row["name"], _PLACES["tool"][1])
            try:
                changes.append(FileChange(path, None, new_tool(row, server), why="edited"))
            except CantEdit as exc:
                problems.append(_mistake(f"tools.{number}", str(exc), found, None))
            places[found.show(path)] = f"tools.{number}"
        if problems:
            raise _Refused(*problems)
        changes += [FileChange(tool.path, tool.text, None, why="deleted")
                    for tool in removed_from(chosen, rows)]
        return changes, places

    def _follow(
        self, found: ProjectChecker, kind: EditKind, old: str, new: str,
        results: Mapping[str, str],
    ) -> list[FileChange]:
        """Update everything that refers to something, or to its results, by an old name."""
        if kind != "text" and len(_files(found, kind)[old]) > 1:
            return []  # Another one still has the old name
        uses, in_the_way = self._uses(found, kind, old) if new != old else ([], [])
        problems = [
            _mistake("name", f"{file} mentions this name, and has to be edited by hand.", found, None)
            for file in in_the_way
        ]
        # Every new value in a file, so that it is only written once
        wanted: dict[Path, dict[SettingPath, Any]] = {
            path: dict.fromkeys(places, new) for _, path, places in uses
        }
        taken, unclear = self._results_taken(found, old, results)
        for use in taken:
            step, field, _, *rest = use.reference.split(".")
            reference = ".".join([step, field, results[use.result], *rest])
            wanted.setdefault(use.path, {})[use.place] = reference
        problems += [
            _mistake("returns", f"{found.show(path)} may use this, and has to be edited by hand.",
                     found, None)
            for path in unclear if found.show(path) not in in_the_way
        ]
        changes = []
        for path, values in wanted.items():
            text = _read(path)
            try:
                _plain(text)
                after = change(text, values)
            except CantEdit as exc:
                setting = "name" if new != old else "returns"
                problems.append(
                    _mistake(setting, f"{found.show(path)} uses this name. {exc}", found, None))
            else:
                changes.append(FileChange(path, text, after, why="edited"))
        if problems:
            raise _Refused(*problems)
        return changes

    def _results_renamed(
        self, found: ProjectChecker, opened: _Opened, changes: Mapping[str, Any], text: str
    ) -> dict[str, str]:
        """Return the new name of each result that steps may use, by its name in the file now.

        Raises:
            _Refused: if a step uses one that would be gone.
        """
        now = _results_in(opened.current or "")
        if not now or not opened.name or len(_files(found, "agent").get(opened.name, ())) != 1:
            return {}
        rows = changes["returns"] if "returns" in changes else [
            {"name": name, "was": name} for name in _results_in(text)]
        names = {row["was"]: row["name"] for row in rows if row.get("was")}
        # Steps that use one of these mean what has the name from now on
        new = {row["name"] for row in rows if row.get("was") not in now}
        gone = {name for name in now if name not in names and name not in new}
        taken = self._results_taken(found, opened.name, gone)[0]
        if taken:
            said = dict.fromkeys((use.step, use.workflow, use.result) for use in taken)
            raise _Refused(*(
                _mistake("returns", f"The step '{step}' in {workflow} uses '{result}'. Change what "
                         "it receives first.", found, opened.path)
                for step, workflow, result in said
            ))
        return {was: name for was, name in names.items() if was in now and name != was}

    def _results_taken(
        self, found: ProjectChecker, agent: str, results: Collection[str]
    ) -> tuple[list[_Taken], list[Path]]:
        """Find the steps that take some of an agent's results.

        Returns:
            What each one takes, and the workflows that can't be read and may take some.
        """
        taken, unclear = [], []
        paths = found.files.matching("workflows", "*.workflow.md") if results else []
        for path in paths:
            try:
                settings = found.files.read(path)[0]
            except Exception:  # Whatever is wrong with it, it may use one
                text = _read(path)
                if agent in text and any(result in text for result in results):
                    unclear.append(path)
                continue
            nodes = settings.get("nodes")
            steps = [(number, node) for number, node in enumerate(
                nodes if isinstance(nodes, list) else []) if isinstance(node, dict)]
            # A repeated step gives back one list, whatever its agent does
            makers = {str(node.get("id")) for _, node in steps
                      if node.get("agent") == agent and not node.get("foreach")}
            for number, node in steps:
                inputs = node.get("inputs")
                for place, reference in [
                    (("foreach",), node.get("foreach")),
                    *((("inputs", key), value) for key, value in (
                        inputs.items() if isinstance(inputs, dict) else ())),
                    *rule_values(node),
                ]:
                    if not isinstance(reference, str) or is_plain_text(reference):
                        continue
                    step, field, *names = reference.split(".")
                    if step in makers and field == "artifacts" and names and names[0] in results:
                        taken.append(_Taken(
                            path, name_of(path, settings), str(node.get("id")),
                            ("nodes", number, *place), reference, names[0]))
        return taken, unclear

    def _now_used(
        self, found: ProjectChecker, kind: EditKind, name: str, left: list[str]
    ) -> list[Problem]:
        """Say what refers to other files, now that one no longer has their name."""
        users = sorted(use.name for use, _, _ in self._uses(found, kind, name)[0])
        if len(left) > 1 and users:
            what = f"{len(left)} files still use the name '{name}', so {' and '.join(users)} can't run."
            return [Problem("warning", what)]
        return [
            Problem("warning", f"{user} uses '{name}', which will now be the one in {left[0]}.")
            for user in users
        ]

    def _uses(
        self, found: ProjectChecker, kind: EditKind, name: str
    ) -> tuple[list[tuple[Use, Path, list[SettingPath]]], list[str]]:
        """Find what refers to something by name.

        Returns:
            What uses it, with the settings that do, and files that mention it, or
            might, and can't be changed.
        """
        uses: list[tuple[Use, Path, list[SettingPath]]] = []
        in_the_way: list[str] = []
        if kind == "server":  # By way of its tools
            for tool in {each: None for each, files in found.tool_files.items()
                         if any(found.server_of.get(file) == name for file in files)}:
                more, mentions = self._uses(found, "tool", tool)
                uses += [each for each in more if each[0] not in [use for use, _, _ in uses]]
                in_the_way += [each for each in mentions if each not in in_the_way]
            return uses, in_the_way

        def look(user: Any, paths: list[Path]) -> None:
            for path in paths:
                file = found.show(path)
                try:
                    settings = found.files.read(path)[0]
                except Exception:  # Whatever is wrong with it, it may use this name
                    if name in _read(path):
                        in_the_way.append(file)
                    continue
                if user == "workflow":
                    nodes = settings.get("nodes")
                    places: list[SettingPath] = [
                        ("nodes", number, "agent")
                        for number, node in enumerate(nodes if isinstance(nodes, list) else [])
                        if isinstance(node, dict) and node.get("agent") == name
                    ]
                elif user == "agent":
                    places = [
                        (setting, *place)
                        for setting in (("context_files",) if kind == "text" else _TOOL_LISTS)
                        for place in _places(settings.get(setting), name)
                    ]
                else:
                    profile = settings.get("type") == "profile"
                    places = list(_places(settings, name)) if profile else []
                if places:
                    called = name_of(path, settings) if user != "text" else _text_key(
                        found.root, path)
                    uses.append((Use(user, called, file), path, places))

        if kind == "agent":
            look("workflow", found.files.matching("workflows", "*.workflow.md"))
        elif kind == "tool":
            look("agent", found.files.matching("agents", f"*{_AGENT_ENDING}"))
        elif kind == "text":
            look("agent", found.files.matching("agents", f"*{_AGENT_ENDING}"))
            look("text", [found.context_path(other) for other in sorted(self._text_names(found))])
        if kind in ("agent", "workflow", "text", "domain"):
            self._asking_uses(found, kind, name, uses, in_the_way)
        for path in found.unused_files():
            if path.name == ROUTER_FILE and kind in ("agent", "workflow", "domain"):
                continue  # Looked at above, as it is understood
            try:
                mentioned = any(_places(found.files.read(path)[0], name))
            except Exception:
                mentioned = True
            if mentioned:
                in_the_way.append(found.show(path))
        return uses, in_the_way

    def _asking_uses(
        self, found: ProjectChecker, kind: EditKind, name: str,
        uses: list[tuple[Use, Path, list[SettingPath]]], in_the_way: list[str],
    ) -> None:
        """Add the domains, and what says where messages go first, that refer to something."""
        everywhere = {"agent"} if name in found.agent_files else set()
        everywhere |= {"workflow"} if name in found.workflow_files else set()
        for path in found.asking.paths():
            file = found.show(path)
            is_router = path.name == ROUTER_FILE
            try:
                settings = found.files.read(path)[0]
            except Exception:  # Whatever is wrong with it, it may use this name
                if name in _read(path):
                    in_the_way.append(file)
                continue
            places: list[SettingPath] = []
            members = {each for each, setting in (("agent", "agents"), ("workflow", "workflows"))
                       if isinstance(settings.get(setting), list) and name in settings[setting]}
            for place in _places(settings, name):
                field = field_of(str(place[0]))
                if field == "members":
                    meant = {"agent" if place[0] == "agents" else "workflow"}
                elif field == "context_files":
                    meant = {"text"}
                elif field == "fallback":
                    meant = members or everywhere
                elif field == "rules" and place[-1] in ("routeTo", "route_to"):
                    meant = members or everywhere if not is_router else (
                        {"domain"} if name in found.domain_files else everywhere)
                elif field in ("name", "description", "router_model"):
                    continue
                else:  # Only an application knows what it means
                    in_the_way.append(file)
                    break
                if kind in meant and len(meant) > 1:
                    in_the_way.append(file)
                    break
                if kind in meant:
                    places.append(place)
            else:
                if places:
                    uses.append((
                        Use("router", ROUTER_NAME, file) if is_router
                        else Use("domain", name_of(path, settings), file), path, places))

    def _blocking(
        self, before: ProjectChecker, after: ProjectChecker, opened: _Opened, edit: Edit,
        file: str, changes: Mapping[str, Any],
    ) -> list[Problem]:
        """Return the errors that stop an edit from being saved."""
        changed, touched = set(changes), _touched(opened, changes)
        known = {_same_problem(problem) for problem in before.problems}
        # Until a file's first mistake is fixed, others in it may not be found
        was_sound = {
            "text": True, "agent": opened.name in before.agents,
            "workflow": file in before.sound_workflows,
            "tool": before.tools_by_file.get(file) is not None,
            "server": opened.is_program or before.servers_by_file.get(file) is not None,
            "domain": opened.name in before.domains, "router": before.asking.router is not None,
        }[edit.kind]
        blocking = []
        for problem in after.problems:
            if problem.severity != "error" or problem.message in (NOT_INSTALLED, NO_MODEL):
                continue  # Nothing in a project's files can put that right
            new = _same_problem(problem) not in known
            setting = (problem.setting or "").split(".")[0]
            setting = "require_approval" if setting == "requireApproval" else setting
            if edit.kind in ("domain", "router"):
                setting = field_of(setting) or ""
            if problem.file != file:
                stops = new
            elif _is_as_kept(edit):
                stops = False
            elif opened.current is None:
                stops = True
            elif setting == "nodes":
                in_changed = any(
                    f"{problem.setting}.".startswith(f"nodes.{step}.") for step in touched)
                of_all = problem.setting == "nodes" and bool(touched)
                stops = in_changed or (new and (was_sound or of_all))
            else:
                stops = problem.setting is None or setting in changed or (new and was_sound)
            if stops:
                blocking.append(problem)
        return blocking

    def _shown(self, found: ProjectChecker, changes: list[FileChange]) -> list[ShownChange]:
        moved = {change.moved_to: change for change in changes if change.moved_to}
        shown = []
        for each in changes:
            if each.after is None and each.moved_to:
                continue  # Shown with where it goes
            old = moved.get(each.path)
            before = old.before if old else each.before
            shown.append(ShownChange(
                found.show(each.path), found.show(old.path) if old else None,
                _lines_changed(*(self._project.runs.hide(text or "") for text in (before, each.after))),
            ))
        return shown


# ── Helpers ──────────────────────────────────────────────────────────────────


def _files(found: ProjectChecker, kind: EditKind) -> dict[str, list[str]]:
    """Return the files that define each agent, workflow or tool."""
    if kind != "tool":
        return {
            "agent": found.agent_files, "server": found.server_files, "domain": found.domain_files,
            "router": found.router_files,
        }.get(kind, found.workflow_files)
    # Two tools can't have the same name, whatever kind they are
    files = {**{name: [SETUP_FILE] for name in found.from_setup},
             **{name: [file] for name, file in found.python_tools.items()}}
    return {name: [*found.tool_files.get(name, ()), *files.get(name, ())]
            for name in {**files, **found.tool_files}}


def _at_rows(
    problems: list[Problem], file: str | None, values: Mapping[str, Any]
) -> list[Problem]:
    """Say where the problems of a tool's file are in the form."""
    return [
        problem if problem.file != file
        else replace(problem, setting="body") if problem.message in (
            NOTHING_SAID, KEY_IN_TEXT, KEY_IN_NOTES)
        else replace(problem, setting=place_of(problem.setting, values)) if problem.setting
        else problem
        for problem in problems
    ]


def _mentions(found: ProjectChecker, old: str) -> list[Problem]:
    """Find instructions with a tool's old name in them. Changing prose isn't safe."""
    name = _as_a_word(old)
    return [
        Problem("warning", f"{agent}'s instructions mention {old}. Change that by hand.", file)
        for agent, (file, _, prompt) in found.agents.items() if name.search(prompt)
    ]


def _mentions_in_asking(found: ProjectChecker, kind: EditKind, old: str) -> list[Problem]:
    """Find what tells a model where messages go, with an old name in it."""
    name = _as_a_word(old)
    problems = []
    for domain, (file, text) in found.asking.instructions().items():
        if name.search(text) and (kind != "domain" or domain is None):
            whose = f"{domain}'s instructions" if domain else "The instructions in Where messages go"
            problems.append(Problem(
                "warning", f"{whose} mention {old}. If that means this one, change it by hand.", file))
    return problems


def _as_a_word(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")


def _says(
    before: ProjectChecker, after: ProjectChecker, was: str | None, file: str, name: str
) -> list[str]:
    """Say where a tool's keys would go, and whether it would run unasked, if that is new."""
    old, new = before.tools_by_file.get(was or ""), after.tools_by_file.get(file)
    if new is None:
        return []
    says = [] if isinstance(new, ServerTool) else _sends(
        None if isinstance(old, ServerTool) else old, new)
    if not new.approval and (old is None or old.approval):
        users = sorted(agent for agent, (_, config, _) in after.agents.items() if name in config.tools)
        says.append("It will run without asking, for every agent that uses it"
                    f"{': ' if users else ''}{', '.join(users)}.")
    return says


def _sends(old: WebTool | McpServer | None, new: WebTool | McpServer) -> list[str]:
    """Say which keys would go where they didn't before."""
    known = {(key.variable, key.header, key.query, old.service) for key in old.keys} if old else set()
    return list(dict.fromkeys(
        f"Sends {key.variable} to {new.service}." for key in new.keys
        if (key.variable, key.header, key.query, new.service) not in known
    ))


def _server_says(
    before: ProjectChecker, after: ProjectChecker, file: str, opened: _Opened,
    rows: list[dict[str, Any]] | None,
) -> list[str]:
    """Say where a server's keys would go, and what would happen to its tools."""
    new = after.servers_by_file.get(file)
    says = _sends(None if opened.current is None else before.servers_by_file.get(file), new) if new else []
    says += [f"Adds the tool {row['name']}." for row in rows or () if not row.get("was")]
    for tool in opened.chosen:
        now = after.tools_by_file.get(tool.file)
        if isinstance(now, ServerTool) and not (
            tool.now and is_same(tool.now, now.about, now.inputs)
        ):
            says.append(f"Changes what the model is told about {tool.name}.")
    return says + [
        f"Removes the tool {tool.name}." for tool in removed_from(list(opened.chosen), rows)]


def _free_path(folder: Path, name: str, ending: str) -> Path:
    """Return where a new file can go."""
    names = [name, *(f"{name}-{number}" for number in range(2, 1000))]
    used = {other.name.lower() for other in (folder.iterdir() if folder.is_dir() else ())}
    return folder / next(
        f"{each}{ending}" for each in names if f"{each}{ending}".lower() not in used)


def _touched(opened: _Opened, changes: Mapping[str, Any]) -> set[str]:
    """Return the names of the steps that an edit changed or added."""
    if "steps" not in changes:
        return set()
    nodes = (_settings_of(opened.text) or {}).get("nodes") or []
    return {
        str(step.get("id", "")) for place, step in changes["steps"]
        if place is None or step != nodes[place]
    }


def _is_as_kept(edit: Edit) -> bool:
    """Whether an edit puts an earlier version back exactly."""
    return edit.start.source == "version" and not edit.changes


def _settings_of(text: str) -> dict[str, Any] | None:
    """Return a file's settings, even if they can't be edited, or None if they can't be read."""
    try:
        return parse_prompt_string(text.removeprefix("\ufeff"))[0]
    except Exception:  # Whatever is wrong with it
        return None


def _apply(edit: Edit, opened: _Opened, changes: Mapping[str, Any]) -> str:
    """Return a file's new text."""
    if _is_as_kept(edit):
        return opened.text
    if opened.is_program:
        return opened.text
    if edit.kind in ("tool", "server"):
        return _apply_to_tool(edit, opened, changes)
    if edit.kind in ("domain", "router"):
        return _apply_to_domain(edit, opened, changes)
    settings = {
        name: value for name, value in changes.items() if name not in ("body", "steps", "returns")
    }
    results = _results_to_write(opened.text, changes["returns"]) if "returns" in changes else None
    body = changes.get("body")
    if edit.kind == "text":
        return opened.text if body is None else change(opened.text, {}, body)
    if edit.start.source == "new":
        chosen = {
            name: settings[name] for name in AGENT_FIELDS if not _is_unset(settings.get(name))
        }
        text = new_file(chosen, body or "")
        text = change_named(text, "returns", results) if results else text
        return change_steps(text, changes["steps"]) if "steps" in changes else text
    _plain(opened.text)
    existing = read_settings(opened.text)[0]
    if "requireApproval" in existing and "require_approval" in settings:
        settings["requireApproval"] = settings.pop("require_approval")
    places: dict[SettingPath, Any] = {
        (name,): REMOVE if value is None else value for name, value in settings.items()
    }
    text = change(opened.text, places, body)
    text = text if results is None else change_named(text, "returns", results)
    return change_steps(text, changes["steps"]) if "steps" in changes else text


def _apply_to_tool(edit: Edit, opened: _Opened, changes: Mapping[str, Any]) -> str:
    if edit.start.source == "new" and edit.kind == "server":
        settings = {name: value for name, value in settings_from(changes).items() if value}
        return ended(new_file(settings, changes.get("body") or "", spread=True))
    if edit.start.source == "new":
        return new_file(settings_for_new(changes), changes.get("body") or "", spread=True)
    _plain(opened.text)
    text, now = opened.text, read_settings(opened.text)[0]
    settings = settings_from(changes)
    rows = changes.get("inputs") or []
    settings |= _address_renamed(settings.get("address", now.get("address")), rows)
    text = change(text, {
        (name,): REMOVE if value is None else value
        for name, value in settings.items() if name not in ROWS
    }, changes.get("body"))
    if "inputs" in changes:
        own = now.get("inputs") or {}
        text = change_named(text, "inputs", [
            (row.get("was"), row["name"],
             None if row.get("was") and _same_input(own[row["was"]], input_setting(row))
             else input_setting(row))
            for row in rows
        ])
    blocks = {name: settings[name] for name in ("always", "keys", "take") if name in settings}
    if blocks.get("always"):  # In the order that the file has
        new = blocks["always"]
        blocks["always"] = {**{name: new[name] for name in now.get("always") or () if name in new}, **new}
    return change_blocks(text, blocks)


def _apply_to_domain(edit: Edit, opened: _Opened, changes: Mapping[str, Any]) -> str:
    if edit.start.source == "new":
        chosen = {name: value for name, value in domain_settings(changes, {}).items() if value is not None}
        return new_file(chosen, changes.get("body") or "", spread=True)
    _plain(opened.text)
    settings = domain_settings(changes, read_settings(opened.text)[0])
    text = change(opened.text, {
        (name,): REMOVE if value is None else value
        for name, value in settings.items() if not is_rules(name)
    }, changes.get("body"))
    return change_blocks(text, {name: value for name, value in settings.items() if is_rules(name)})


def _address_renamed(address: Any, rows: list[dict[str, Any]]) -> dict[str, str]:
    """Use the new names of inputs in an address."""
    new = {row["was"]: row["name"] for row in rows if row.get("was")}
    here = names_in(address) if isinstance(address, str) else []
    if all(new.get(name, name) == name for name in here):
        return {}
    return {"address": re.sub(
        r"\{([^{}]*)\}", lambda found: "{%s}" % new.get(found[1], found[1]), address)}


def _same_input(now: Any, new: Any) -> bool:
    def read(setting: Any) -> Any:
        own = setting if isinstance(setting, Mapping) else {}
        return read_results({"a": setting}, INPUTS)["a"], own.get("to"), own.get("as")
    return read(now) == read(new)


def _results_in(text: str) -> Results:
    """Return what a file says that its agent gives back, or nothing if that can't be read."""
    try:
        return read_results((_settings_of(text) or {}).get("returns"))
    except ValidationError:
        return {}


def _results_to_write(text: str, rows: list[dict[str, Any]]) -> list[tuple[str | None, str, Any]]:
    """Return an agent's results, with no setting for those that stay as they are."""
    now = _results_in(text)
    written = []
    for row in rows:
        was, setting = row.get("was"), setting_of(row)
        same = was is not None and read_results({"a": setting})["a"] == now.get(was)
        written.append((was, row["name"], None if same else setting))
    return written


def _are_rows(rows: Any) -> bool:
    return isinstance(rows, list) and all(
        isinstance(row, dict) and isinstance(row.get("name"), str)
        and isinstance(row.get("was"), (str, type(None)))
        and (row.get("each") is None or _are_rows(row["each"]))
        for row in rows
    )


def _named(results: Results | None) -> list[NamedResult] | None:
    if results is None:
        return None
    return [
        NamedResult(name, result.kind, list(result.choices or ())) for name, result in results.items()]


def _read(path: Path) -> str:
    """Read a file, whatever is in it. Writing the result gives the same bytes."""
    return path.read_bytes().decode("utf-8", "surrogateescape")


def _plain(text: str) -> None:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise CantEdit("This file isn't plain text.") from exc


def _is_unset(value: Any) -> bool:
    return value is None or value == "" or value == []


def _is_taken(name: str, others: Any) -> bool:
    return name.casefold() in {other.casefold() for other in others}


def _text_key(root: Path, path: Path) -> str:
    folder = path.parent.relative_to(root).as_posix()
    return path.name if folder == "agents" else f"{folder}/{path.name}"


def _label(name: str) -> str:
    name = name.removesuffix(_TEXT_ENDING)
    return name.removeprefix(f"{NEW_TEXT_FOLDER}/") if "/" in name else f"agents/{name}"


def _providers(settings: ProjectSettings) -> list[str]:
    return [*settings.providers, *PROVIDER_TYPES]


def _places(value: Any, name: str) -> Iterator[SettingPath]:
    """Yield where a name is, inside some settings."""
    if value == name:
        yield ()
    parts = value.items() if isinstance(value, dict) else (
        enumerate(value) if isinstance(value, list) else ()
    )
    for key, item in parts:
        for place in _places(item, name):
            yield (key, *place)


def _mistake(name: str | None, message: str, found: ProjectChecker, path: Path | None) -> Problem:
    return Problem("error", message, found.show(path) if path else None, name)


def _same_problem(problem: Problem) -> tuple[str, str | None, str | None, str]:
    return problem.severity, problem.file, problem.setting, problem.message


def _lines_changed(before: str, after: str) -> list[Any]:
    """Return the lines that differ, with three lines around them."""
    old, new = ([line.rstrip("\r") for line in text.split("\n")] for text in (before, after))
    for lines in (old, new):
        if lines[-1] == "":
            lines.pop()
    shown: list[Any] = []
    groups = difflib.SequenceMatcher(None, old, new, autojunk=False).get_grouped_opcodes(3)
    for number, group in enumerate(groups):
        if number:
            shown.append(("gap", ""))
        for kind, a, b, c, d in group:
            if kind == "equal":
                shown += [("same", line) for line in old[a:b]]
            else:
                shown += [("removed", line) for line in old[a:b]]
                shown += [("added", line) for line in new[c:d]]
    return shown

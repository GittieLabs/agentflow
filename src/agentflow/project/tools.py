"""A project's tools, of every kind: listing them, describing one, and offering them to a run."""
from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from agentflow.agent.tool_runner import tool_name
from agentflow.project.git import GitFile
from agentflow.project.problems import Problem
from agentflow.results import rows_of
from agentflow.tools._call import WebServiceTool
from agentflow.tools._safe import Called, ToolFailed
from agentflow.tools.mcp_server import ServerTool
from agentflow.tools.registry import ToolRegistry
from agentflow.tools.web_service import Key, Taken, WebTool, as_sent, key_problem

if TYPE_CHECKING:
    from agentflow.project.checks import ProjectChecker
    from agentflow.project.python_files import PythonFiles
    from agentflow.tools._connect import Connections

MOST_TRIES = 10  # At once
LONGEST_TRY = 300  # Seconds to wait for a Python tool. Web services have their own limit

ToolKind = Literal["python", "web", "server", "project"]  # The last is added by project.py


class TooManyTries(Exception):
    """The message is for a person."""

    def __init__(self) -> None:
        super().__init__(f"{MOST_TRIES} tries are already going. Wait for one to finish.")


@dataclass(frozen=True)
class ToolTarget:
    """A tool, and who uses it."""

    name: str
    label: str
    description: str
    kind: ToolKind
    used_by: list[str]
    asks: bool  # Whether it asks before each use, whichever agent uses it
    address: str  # Its name, or its file if that isn't enough to find it
    file: str = ""  # Empty if nobody knows
    same_name: list[str] = field(default_factory=list)  # Other files that use its name
    problems: list[Problem] = field(default_factory=list)
    git: GitFile | None = None


@dataclass(frozen=True)
class ToolPage:
    """Everything a person can know about a tool. Keys have a name and never a value."""

    target: ToolTarget
    inputs: list[dict[str, Any]] | None = None  # None if nobody can tell
    calls: str | None = None
    service: str | None = None
    always: list[dict[str, Any]] = field(default_factory=list)
    keys: list[dict[str, Any]] = field(default_factory=list)
    gives_back: list[dict[str, Any]] | None = None  # None for the whole answer
    form: dict[str, Any] | None = None  # The inputs as JSON Schema, for trying it
    server: dict[str, str] | None = None  # The one it is from: its name, label and address


def tools_of(
    python: PythonFiles, setup: ToolRegistry | None, found: ProjectChecker
) -> list[ToolTarget]:
    """Return every tool, in the order of their labels."""
    def used_by(name: str) -> list[str]:
        return sorted(agent for agent, (_, config, _) in found.agents.items() if name in config.tools)

    tools = []
    for name, info in python.tools.items():
        tools.append(ToolTarget(
            name, info.label, info.description, "python", used_by(name), info.needs_approval,
            address=name, file=python.tool_files.get(name, ""),
            same_name=found.tool_files.get(name, []),
        ))
    for name, definition in _added(python, setup):
        tools.append(ToolTarget(
            name, name, str(definition.get("description") or ""), "project", used_by(name), False,
            address=name, same_name=found.tool_files.get(name, []),
        ))
    others = {tool.name: tool.file for tool in tools}
    for name, files in found.tool_files.items():
        for file in files:
            tool = found.tools_by_file[file]
            same_name = [other for other in files if other != file]
            if others.get(name):
                same_name.append(others[name])
            tools.append(ToolTarget(
                name, tool.label if tool else found.labels[file], tool.about if tool else "",
                "server" if file in found.server_of else "web", used_by(name),
                tool.approval if tool else True,
                address=file if len(files) > 1 or name in others else name, file=file,
                same_name=same_name, problems=[p for p in found.problems if p.file == file],
            ))
    return sorted(tools, key=lambda tool: (tool.label.casefold(), tool.name, tool.file))


def _added(
    python: PythonFiles, setup: ToolRegistry | None
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Return the tools that project.py added, with how a model sees each."""
    for definition in setup.list_tools() if setup else ():
        name = tool_name(definition)
        if name and name not in python.tools:
            yield name, definition.get("function", definition)


def page_of(
    target: ToolTarget, python: PythonFiles, setup: ToolRegistry | None, found: ProjectChecker,
    env: Mapping[str, str],
) -> ToolPage:
    """Describe one tool."""
    if target.kind == "web":
        tool = found.tools_by_file[target.file]
        return _web_page(target, tool, env) if isinstance(tool, WebTool) else ToolPage(target)
    if target.kind == "server":
        tool = found.tools_by_file[target.file]
        return _server_page(target, tool, env, found) if isinstance(
            tool, ServerTool) else ToolPage(target)
    if target.kind == "python":
        form = python.tools[target.name].input_schema
    else:
        definition = dict(_added(python, setup))[target.name]
        form = definition.get("input_schema") or definition.get("parameters")
    return ToolPage(target, inputs=rows_in(form), form=form)


def _web_page(target: ToolTarget, tool: WebTool, env: Mapping[str, str]) -> ToolPage:
    inputs = rows_of(tool.inputs)
    for row in inputs:
        each = tool.inputs[row["name"]]
        row.update(to=each.to, sent_as=each.sent_as)
    always = tool.always
    return ToolPage(
        target, inputs=inputs, calls=tool.calls, service=tool.service,
        always=[
            {"place": place, "name": name, "value": _shown(value)}
            for place, values in (
                ("query", always.query), ("header", always.headers), ("body", always.body))
            for name, value in values.items()
        ],
        keys=key_rows(tool.keys, env), gives_back=taken_rows(tool.take),
        form=WebServiceTool(tool, {}).definition["input_schema"],
    )


def _server_page(
    target: ToolTarget, tool: ServerTool, env: Mapping[str, str], found: ProjectChecker
) -> ToolPage:
    server = tool.server
    files = found.server_files[server.name]
    return ToolPage(
        target, inputs=rows_in(tool.inputs), calls=tool.calls, service=tool.server.label,
        keys=key_rows(tool.keys, env), gives_back=taken_rows(tool.take), form=dict(tool.inputs),
        server={"name": server.name, "label": server.label,
                "address": files[0] if len(files) > 1 else server.name},
    )


def key_rows(keys: Iterable[Key], env: Mapping[str, str]) -> list[dict[str, Any]]:
    rows = []
    for key in keys:
        problem = key_problem(key, env.get(key.variable))
        rows.append({
            "variable": key.variable, "place": "header" if key.header else "query",
            "name": key.header or key.query, "problem": problem[0] if problem else None,
        })
    return rows


def taken_rows(take: str | Mapping[str, Taken] | None) -> list[dict[str, Any]] | None:
    """Return what is taken from an answer as the rows of a form."""
    if take is None:
        return None
    if isinstance(take, str):
        return [{"name": "", "from": take, "each": None}]
    return [
        {"name": name, "from": taken.source, "each": None if taken.each is None else [
            {"name": part, "from": place} for part, place in taken.each.items()]}
        for name, taken in take.items()
    ]


def _shown(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str) if isinstance(
        value, (list, dict)) or value is None else as_sent(value)


_KINDS = {"string": "text", "boolean": "yes or no", "number": "number", "integer": "number"}


def rows_in(form: Any) -> list[dict[str, Any]] | None:
    """Describe the inputs of a tool, as well as their types say.

    A server can send anything here. What can't be described has no kind.
    """
    parts = form.get("properties") if isinstance(form, Mapping) else None
    if not isinstance(parts, Mapping):
        return None
    needed = form.get("required")
    needed = needed if isinstance(needed, list) else []
    return [
        {
            "name": str(name), "kind": _kind_of(part), "about": str(part.get("description") or ""),
            "choices": [str(each) for each in _listed(_main(part), "enum")],
            "optional": name not in needed,
        }
        for name, given in parts.items() for part in [given if isinstance(given, Mapping) else {}]
    ]


def _main(part: Mapping[str, Any]) -> Mapping[str, Any]:
    """Look past "or nothing", which Python types often have."""
    options = [each for each in _listed(part, "anyOf")
               if not isinstance(each, Mapping) or each.get("type") != "null"]
    return options[0] if len(options) == 1 and isinstance(options[0], Mapping) else part


def _listed(part: Mapping[str, Any], name: str) -> list[Any]:
    found = part.get(name)
    return found if isinstance(found, list) else []


def _kind_of(part: Mapping[str, Any]) -> str | None:
    part = _main(part)
    if all(isinstance(each, str) for each in _listed(part, "enum") or (None,)):
        return "choice"
    kind = part.get("type")
    if isinstance(kind, list):
        others = [each for each in kind if each != "null"]
        kind = others[0] if len(others) == 1 else None
    if kind == "array":
        items = part.get("items")
        return "list" if isinstance(items, Mapping) and items.get("type") == "string" and (
            "enum" not in items) else None
    return None if "enum" in part else _KINDS.get(str(kind))


async def try_python(registry: ToolRegistry, name: str, values: Mapping[str, Any]) -> Called:
    """Use a tool from Python, and return what happened. It doesn't raise."""
    began = time.monotonic()
    try:
        async with asyncio.timeout(LONGEST_TRY) as limit:
            text, failed = str(await registry.dispatch(name, dict(values))), False
    except Exception as exc:
        failed = True
        text = (
            f"It didn't finish in {LONGEST_TRY} seconds. It may still be going."
            if limit.expired() else str(exc) or type(exc).__name__
        )
    return Called(None, round(time.monotonic() - began, 3), None, text, failed)


# ── For a run ────────────────────────────────────────────────────────────────


def registry_for(
    setup: ToolRegistry, found: ProjectChecker, env: Mapping[str, str],
    connections: Connections | None,
) -> ToolRegistry:
    """Return the tools that a run can use, with those that have a file as it is now.

    Args:
        connections: For tools from servers. Needed if there are any.
    """
    if not found.file_tools:
        return setup
    registry = ToolRegistry()
    registry.add_dispatcher(_names(setup), setup)
    for _, tool in found.file_tools.values():
        if isinstance(tool, ServerTool):
            assert connections is not None
            # The model only ever gets what a person accepted, which is in the file
            registry.add_tool(tool.name, _through(connections, tool), tool.about, tool.inputs)
            continue
        web = WebServiceTool(tool, env)
        made = web.definition
        registry.add_tool(tool.name, web.call, made["description"], made["input_schema"])
    return registry


def _through(connections: Connections, tool: ServerTool) -> Callable[..., Awaitable[str]]:
    async def call(**values: Any) -> str:
        called = await connections.use(tool, values)
        if called.failed:
            raise ToolFailed(called.text)
        return called.text

    return call


def _names(registry: ToolRegistry) -> set[str]:
    return {name for tool in registry.list_tools() if (name := tool_name(tool))}


def always_ask(python: PythonFiles, found: ProjectChecker | None) -> Collection[str]:
    """Return the tools that ask before each use, whichever agent uses them."""
    asks = {info.name for info in python.tools.values() if info.needs_approval}
    return asks | {
        name for name, (_, tool) in (found.file_tools if found else {}).items() if tool.approval
    }

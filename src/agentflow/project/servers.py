"""A project's MCP servers: listing them, describing one, and what was seen in one."""
from __future__ import annotations

import re
import shlex
import unicodedata
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from agentflow.project.git import GitFile
from agentflow.project.problems import Problem
from agentflow.project.settings import SETTINGS_FILE
from agentflow.project.tools import ToolTarget, key_rows, rows_in
from agentflow.tools.mcp_server import McpServer, ServerTool, is_same
from agentflow.tools.mcp_server import package_problem as mcp_problem
from agentflow.tools.web_service import readable_name

if TYPE_CHECKING:
    from agentflow.project.checks import ProjectChecker
    from agentflow.tools._connect import Offered

LONGEST_NAME = 60
_OUR_PACKAGE = re.compile(r"gittielabs-agentflow(?:\[([^\]]*)\])?")


@dataclass(frozen=True)
class ServerTarget:
    """A server, and who uses it."""

    name: str
    label: str
    kind: Literal["address", "program"]
    place: str  # Its address, or its exact command. Empty if its file has a mistake
    address: str  # Its name, or its file if that isn't enough to find it
    file: str
    tools: list[str]  # Names of those that were chosen
    used_by: list[str]
    same_name: list[str] = field(default_factory=list)  # Other files that use its name
    problems: list[Problem] = field(default_factory=list)
    git: GitFile | None = None


@dataclass(frozen=True)
class ServerPage:
    """Everything a person can know about a server without connecting to it."""

    target: ServerTarget
    keys: list[dict[str, Any]]
    notes: str
    tools: list[dict[str, Any]]
    install: str | None  # What to run, or the line to change, if the mcp package is missing


@dataclass(frozen=True)
class SeenTool:
    """A tool that a server has now, beside what was accepted of it."""

    tool: str
    title: str
    about: str
    inputs: list[dict[str, Any]]
    form: dict[str, Any]
    says: list[str]
    name: str  # What it is called here, or would be
    state: Literal["new", "same", "changed", "unusable"]
    before: dict[str, Any] | None = None  # What was accepted, if it has changed
    warning: str | None = None


@dataclass(frozen=True)
class Looked:
    """What was seen in a server."""

    tools: list[SeenTool] = field(default_factory=list)
    gone: list[str] = field(default_factory=list)  # Chosen ones that the server no longer has
    problem: str | None = None  # Why nothing could be seen


def servers_of(found: ProjectChecker, tools: Iterable[ToolTarget]) -> list[ServerTarget]:
    """Return every server, in the order of their labels."""
    tools = list(tools)
    targets = []
    for name, files in found.server_files.items():
        chosen = [tool for tool in tools if found.server_of.get(tool.file) == name]
        for file in files:
            is_program = file == SETTINGS_FILE
            server = found.settings.programs[name] if is_program else found.servers_by_file[file]
            targets.append(ServerTarget(
                name, server.label if server else found.labels[file],
                "program" if is_program else "address", _place(server) if server else "",
                # Programs share a file, so only its name says which one it is
                address=name if is_program or len(files) == 1 else file, file=file,
                tools=[tool.name for tool in chosen],
                used_by=sorted({agent for tool in chosen for agent in tool.used_by}),
                same_name=[other for other in files if other != file],
                problems=found.server_problems_in(file, name),
            ))
    return sorted(targets, key=lambda each: (each.label.casefold(), each.name, each.file))


def _place(server: McpServer) -> str:
    """Return an address, or a command as someone would type it."""
    return server.address or shlex.join([server.command or "", *server.args])


def server_page_of(
    target: ServerTarget, found: ProjectChecker, tools: Iterable[ToolTarget], env: Mapping[str, str]
) -> ServerPage:
    is_program = target.kind == "program"
    server = found.settings.programs[target.name] if is_program else found.servers_by_file[target.file]
    keys = []
    if server and is_program:
        keys = [{"variable": name, "place": "program", "name": "",
                 "problem": None if env.get(name) else f"{name} isn't set."} for name in server.env]
    elif server:
        keys = key_rows(server.keys, env)
    chosen = []
    for tool in tools:
        if found.server_of.get(tool.file) == target.name:
            chosen.append({
                "name": tool.name, "label": tool.label, "tool": found.called_there.get(tool.file, ""),
                "asks": tool.asks, "used_by": tool.used_by, "address": tool.address})
    return ServerPage(target, keys, server.notes if server else "", chosen,
                      _how_to_install(found.folder) if mcp_problem() else None)


def missing_package(folder: Path) -> str | None:
    """Return that servers can't be used yet, and what to do about it."""
    if not (problem := mcp_problem()):
        return None
    line = _how_to_install(folder)
    what = ("Run" if line.startswith("pip ")
            else "Make this line in your Dockerfile say this, then run docker compose up --build")
    return f"{problem[0]} {what}: {line}"


def _how_to_install(folder: Path) -> str:
    """Return the line to change in the project's Dockerfile, as it should be, or what to run."""
    try:
        lines = (folder / "Dockerfile").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        if not line.lstrip().startswith("#") and (ours := _OUR_PACKAGE.search(line)):
            extras = [each.strip() for each in (ours[1] or "").split(",") if each.strip()]
            if "mcp" in extras:
                return line.strip()
            changed = f"gittielabs-agentflow[{','.join([*extras, 'mcp'])}]"
            return (line[:ours.start()] + changed + line[ours.end():]).strip()
    return "pip install 'gittielabs-agentflow[mcp]'"


# ── What was seen ────────────────────────────────────────────────────────────


def seen_in(server: McpServer, offered: Iterable[Offered], found: ProjectChecker) -> Looked:
    """Compare what a server has with what was chosen from it."""
    chosen: dict[str, tuple[str, ServerTool | None]] = {}  # By what the server calls it
    for name, files in found.tool_files.items():
        for file in files:
            if found.server_of.get(file) == server.name:
                tool = found.tools_by_file[file]
                chosen.setdefault(found.called_there.get(file, ""), (
                    name, tool if isinstance(tool, ServerTool) else None))
    taken = {name.lower() for name in (*found.tools, *found.tool_files)}
    seen: dict[str, SeenTool] = {}
    for each in offered:
        if each.tool in seen:
            continue  # Only the first could be used
        name, tool = chosen.get(each.tool, (None, None))
        if name is None:
            name = _name_for(server.name, each.tool, taken)
            taken.add(name.lower())
        state: Literal["new", "same", "changed", "unusable"] = "new"
        if each.inputs is None:
            state = "unusable"
        elif tool is not None:
            state = "same" if is_same(tool, each.about, each.inputs) else "changed"
        elif each.tool in chosen:
            state = "changed"  # Its file has a mistake, which accepting it again corrects
        seen[each.tool] = SeenTool(
            each.tool, each.title or readable_name(each.tool), each.about,
            rows_in(each.inputs) or [], each.inputs or {}, list(each.says), name, state,
            before={"about": tool.about, "inputs": rows_in(tool.inputs) or [], "form": dict(tool.inputs)}
            if tool and state == "changed" else None,
            warning=_warning(each),
        )
    return Looked(list(seen.values()), [name for there, (name, _) in chosen.items() if there not in seen])


def _name_for(server: str, tool: str, taken: Collection[str]) -> str:
    """Return a name that nothing else has, which starts with the server's."""
    plain = unicodedata.normalize("NFKD", tool).encode("ascii", "ignore").decode()
    whole = f"{server}_{re.sub(r'[^A-Za-z0-9_-]', '_', plain) or 'tool'}"
    name, number = whole[:LONGEST_NAME], 1
    while name.lower() in taken:
        number += 1
        name = f"{whole[:LONGEST_NAME - len(f'_{number}')]}_{number}"
    return name


def _warning(offered: Offered) -> str | None:
    if {"oneOf", "anyOf", "allOf"} & set(offered.inputs or ()):
        return "Some models may not accept this tool's inputs."
    if not offered.about.strip():
        return "The server doesn't say what this does, so models can only go by its name."
    return None

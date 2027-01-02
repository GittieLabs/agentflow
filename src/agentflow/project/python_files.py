"""Loading a project's own Python: ``tools/`` and ``project.py``."""
from __future__ import annotations

import hashlib
import importlib
import inspect
import sys
import traceback
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

from agentflow.agent.tool_runner import tool_name
from agentflow.project.problems import Problem, ProjectError
from agentflow.protocols import ToolDispatcher
from agentflow.tools.decorators import (
    HANDLER_ATTRIBUTE,
    TOOL_ATTRIBUTE,
    HandlerInfo,
    ToolInfo,
    handler,
    results_of,
)
from agentflow.tools.registry import ToolRegistry
from agentflow.types import NodeOutput
from agentflow.workflow.executor import HandlerFn

SETUP_FILE = "project.py"
_SETUP_FIX = (
    "Define 'async def setup(project):' with @asynccontextmanager above it and a 'yield' inside, "
    "or delete the file."
)


@dataclass
class PythonFiles:
    """What a project's Python files define."""

    tools: dict[str, ToolInfo] = field(default_factory=dict)
    handlers: dict[str, HandlerInfo] = field(default_factory=dict)
    setup: Callable[[ProjectSetup], AbstractAsyncContextManager[Any]] | None = None
    problems: list[Problem] = field(default_factory=list)
    hashes: dict[str, str] = field(default_factory=dict)  # Of the files as they were loaded
    tool_files: dict[str, str] = field(default_factory=dict)  # Where each tool is


class ProjectSetup:
    """What ``setup(project)`` in ``project.py`` is given, to add to the project."""

    def __init__(self, python: PythonFiles) -> None:
        self.registry = ToolRegistry()
        for info in python.tools.values():
            self.registry.add_tool(info.name, info.call, info.description, info.input_schema)
        self.handlers: dict[str, HandlerFn] = {
            info.name: info.call for info in python.handlers.values()
        }

    @property
    def tool_names(self) -> set[str]:
        return _names(self.registry)

    def add_tools(self, dispatcher: ToolDispatcher) -> None:
        """Add every tool of a registry or other dispatcher."""
        names = _names(dispatcher)
        if taken := names & self.tool_names:
            raise _taken("tool", sorted(taken)[0])
        self.registry.add_dispatcher(names, dispatcher)

    def add_handler(self, name: str, fn: HandlerFn) -> None:
        """Add a function that workflow steps can use as a handler."""
        if name in self.handlers:
            raise _taken("handler", name)

        def call(message: str, prior_outputs: dict[str, NodeOutput]) -> Any:
            return fn(message, prior_outputs)

        call.__name__ = name
        described = handler(call, returns=results_of(fn))
        self.handlers[name] = getattr(described, HANDLER_ATTRIBUTE).call


def _names(dispatcher: ToolDispatcher) -> set[str]:
    return {name for tool in dispatcher.list_tools() if (name := tool_name(tool))}


def _taken(kind: str, name: str) -> ProjectError:
    return ProjectError([Problem(
        "error", f"There are two {kind}s called '{name}'.", SETUP_FILE, fix="Rename one of them."
    )])


def load_python(folder: Path) -> PythonFiles:
    """Load a project's tools, handlers and setup function.

    A file that fails to load is reported, and the others still load.
    """
    folder = folder.resolve()
    _forget_loaded_project()
    sys.path[:] = [str(folder), *(path for path in sys.path if path != str(folder))]
    importlib.invalidate_caches()
    if not (folder / "tools" / "__init__.py").exists():
        # Otherwise any installed package called "tools" would be used instead
        package = ModuleType("tools")
        package.__path__ = [str(folder / "tools")]
        sys.modules["tools"] = package

    found = PythonFiles(hashes=hash_files(folder))
    sources: dict[tuple[str, str], str] = {}
    for path in sorted((folder / "tools").glob("*.py")):
        if path.name.startswith("_"):
            continue
        file = f"tools/{path.name}"
        module = _load(f"tools.{path.stem}", file, folder, found.problems)
        if module is None:
            continue
        for value in list(vars(module).values()):
            if getattr(value, "__module__", None) != module.__name__:
                continue  # Imported from elsewhere
            for kind, attribute, into in (
                ("tool", TOOL_ATTRIBUTE, found.tools),
                ("handler", HANDLER_ATTRIBUTE, found.handlers),
            ):
                info = getattr(value, attribute, None)
                if info is None or info is into.get(info.name):
                    continue
                if info.name in into:
                    other = sources[kind, info.name]
                    found.problems.append(Problem(
                        "error", f"The {kind} '{info.name}' is also defined in {other}.", file,
                        fix="Rename one of them.",
                    ))
                    continue
                into[info.name] = info
                sources[kind, info.name] = file
                if kind == "tool":
                    found.tool_files[info.name] = file

    if (folder / SETUP_FILE).exists():
        before = len(found.problems)
        module = _load("project", SETUP_FILE, folder, found.problems)
        setup = getattr(module, "setup", None)
        # @asynccontextmanager keeps the original function, which must be a generator
        if callable(setup) and inspect.isasyncgenfunction(inspect.unwrap(setup)) and hasattr(
            setup, "__wrapped__"
        ):
            found.setup = setup
        elif len(found.problems) == before:
            found.problems.append(Problem(
                "error", "This file has no usable setup function.", SETUP_FILE, fix=_SETUP_FIX
            ))
    return found


def hash_files(folder: Path) -> dict[str, str]:
    """Hash the files that are read only once, when a project is created."""
    hashes = {}
    for path in (*(folder / "tools").rglob("*.py"), folder / SETUP_FILE, folder / ".env"):
        try:
            content = path.read_bytes()
        except OSError:
            continue
        hashes[path.relative_to(folder).as_posix()] = hashlib.sha256(content).hexdigest()
    return hashes


def _forget_loaded_project() -> None:
    """Drop another project's modules, which have the same names."""
    for name in list(sys.modules):
        if name in ("tools", "project") or name.startswith("tools."):
            del sys.modules[name]


def _load(name: str, file: str, folder: Path, problems: list[Problem]) -> ModuleType | None:
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as exc:
        missing = (exc.name or "").split(".")[0]
        if missing in ("tools", "project"):
            problems.append(Problem(
                "error", f"This file needs '{exc.name}', which isn't in this project.", file,
                fix="Check the name, or add the file to the project's tools/ folder.",
            ))
            return None
        problems.append(Problem(
            "error", f"This file needs '{exc.name}', which isn't installed.", file,
            fix=f"Add the package that provides '{missing}' to requirements.txt and install it.",
        ))
    except SyntaxError as exc:
        problems.append(Problem(
            "error", f"This file has a Python mistake on line {exc.lineno}: {exc.msg}.", file,
            fix="Correct that line.",
        ))
    except (Exception, SystemExit) as exc:
        lines = [
            frame.lineno for frame in traceback.extract_tb(exc.__traceback__)
            if Path(frame.filename) == folder / file
        ]
        where = f" on line {lines[-1]}" if lines else ""
        detail = str(exc) or type(exc).__name__
        problems.append(Problem(
            "error", f"This file couldn't be loaded. It stopped{where}: {detail}", file,
            fix="Correct the file, then try again.",
        ))
    return None

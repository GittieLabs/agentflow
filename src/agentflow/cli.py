"""The ``agentflow`` command."""
from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import logging
import os
import re
import shlex
import socket
import sys
from collections.abc import Awaitable, Callable, Mapping
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

from agentflow import __version__, events
from agentflow._threads import in_thread
from agentflow.agent.tool_runner import ToolApproval, ToolApprovalRequest
from agentflow.project import Problem, Project, ProjectError, Run, RunEvent, RunRecord
from agentflow.project.create import add_docker, create_project
from agentflow.project.models import KINDS, is_installed
from agentflow.project.runs import valid_unicode
from agentflow.project.settings import PROVIDER_TYPES, load_environment
from agentflow.results import joined
from agentflow.workflow.choice import OTHERWISE

COULD_NOT_START = 2
CANCELLED = 130  # What shells use for Ctrl-C

_OUTCOMES = {
    "completed": "Completed",
    "completed_with_errors": "Completed with errors",
    "failed": "Failed",
    "cancelled": "Cancelled",
}


def main(argv: list[str] | None = None) -> int:
    """Run the command, and return its exit code."""
    try:
        args = _parser().parse_args(argv)
        if args.command is _init:
            if args.docker and (args.provider or args.model):
                args.usage_error("--docker uses the project's own provider and model")
            if not args.docker and not args.folder:
                args.usage_error("say which folder to create the project in")
    except SystemExit as exc:  # argparse has already said what is wrong
        return exc.code if isinstance(exc.code, int) else COULD_NOT_START

    # Problems are reported below, in words. This keeps the library's own log
    # messages, which repeat them with tracebacks, off the screen.
    logging.getLogger("agentflow").addHandler(logging.NullHandler())
    out = sys.stdout
    try:
        # What a project prints mustn't get mixed up with the answer
        with redirect_stdout(sys.stderr):
            return asyncio.run(args.command(args, out))
    except KeyboardInterrupt:
        return CANCELLED
    except OSError as exc:
        _say(f"Stopped: {exc}")
        return 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentflow", description="Create, check and run AgentFlow projects."
    )
    parser.add_argument("--version", action="version", version=f"agentflow {__version__}")
    commands = parser.add_subparsers(title="commands", required=True, metavar="COMMAND")

    project = argparse.ArgumentParser(add_help=False)
    project.add_argument(
        "--project", type=Path, default=Path("."), metavar="FOLDER",
        help="the project's folder, if it isn't the current one",
    )

    init = commands.add_parser("init", help="create a small working project")
    init.add_argument("folder", type=Path, nargs="?", help="where to create it")
    init.add_argument(
        "--docker", action="store_true",
        help="only add the files for Docker, to a project that already exists",
    )
    init.add_argument(
        "--provider", choices=PROVIDER_TYPES, help="by default, the one whose key is set"
    )
    init.add_argument("--model", help="required for the OpenAI providers")
    init.set_defaults(command=_init, usage_error=init.error)

    check = commands.add_parser(
        "check", parents=[project], help="report problems without calling a model"
    )
    check.add_argument(
        "--setup", action="store_true",
        help="also run project.py, which may connect to real systems",
    )
    check.set_defaults(command=_check)

    run = commands.add_parser("run", parents=[project], help="run a workflow, or one agent")
    run.add_argument("target", help="the workflow's name, or the agent's with --agent")
    run.add_argument("message", help="what to ask")
    run.add_argument("--agent", action="store_true", help="run one agent by itself")
    run.add_argument(
        "--var", type=_variable, action="append", default=[], metavar="NAME=VALUE",
        help="a value for {{NAME}} in prompts; can be repeated",
    )
    run.set_defaults(command=_run)

    ask = commands.add_parser(
        "ask", parents=[project], help="choose what answers a message, and run it")
    ask.add_argument("message", help="what to ask")
    ask.add_argument(
        "--where", action="store_true", help="only say where it would go, without running anything")
    ask.add_argument(
        "--var", type=_variable, action="append", default=[], metavar="NAME=VALUE",
        help="a value for {{NAME}} in prompts; can be repeated",
    )
    ask.set_defaults(command=_ask)

    serve = commands.add_parser(
        "serve", parents=[project], help="run and watch the project in a browser"
    )
    serve.add_argument(
        "--host", default="127.0.0.1", metavar="ADDRESS",
        help="address to listen on; the default is only reachable from this computer",
    )
    serve.add_argument("--port", type=int, default=8400)
    serve.add_argument(
        "--allow-host", action="append", default=[], metavar="NAME",
        help="another host name the page may be opened with; can be repeated",
    )
    serve.add_argument(
        "--read-only", action="store_true", help="don't let the page change agents or shared text"
    )
    serve.set_defaults(command=_serve)
    return parser


def _variable(text: str) -> tuple[str, str]:
    name, separator, value = text.partition("=")
    if not separator or not re.fullmatch(r"\w+", name):
        raise argparse.ArgumentTypeError(f"'{text}' should look like NAME=VALUE")
    return name, value


def _open(folder: Path) -> Project:
    # So that tools can read their own keys from .env
    for name, value in load_environment(folder).items():
        os.environ.setdefault(name, value)
    return Project(folder)


# ── init ─────────────────────────────────────────────────────────────────────


async def _init(args: argparse.Namespace, out: TextIO) -> int:
    try:
        if args.docker:
            add_docker(args.folder or Path())
            print("Added the files for Docker. Next:\n\n  docker compose up --build", file=out)
            return 0
        provider = create_project(args.folder, args.provider, args.model, os.environ)
    except ProjectError as exc:
        _show_problems(exc.problems, sys.stderr)
        return COULD_NOT_START

    key = KINDS[provider].key_variable
    steps = []
    if args.folder.resolve() != Path.cwd():
        steps.append(f"cd {shlex.quote(str(args.folder))}")
    if not is_installed(provider):
        steps.append("pip install -r requirements.txt")
    if not os.environ.get(key):
        steps.append(f"cp .env.example .env    # then add your {key}")
    steps += ["agentflow check", 'agentflow run article "The history of tea"']
    steps.append("agentflow serve         # the same, in your browser")
    print("Created a project that writes short articles. Next:\n", file=out)
    for step in steps:
        print(f"  {step}", file=out)
    return 0


# ── check ────────────────────────────────────────────────────────────────────


async def _check(args: argparse.Namespace, out: TextIO) -> int:
    try:
        problems = await _open(args.project).check(setup=args.setup)
    except ProjectError as exc:
        problems = exc.problems
    _show_problems(problems, out)
    counts = []
    for severity in ("error", "warning"):
        if number := sum(problem.severity == severity for problem in problems):
            counts.append(f"{number} {severity}{'s' if number > 1 else ''}")
    print(", ".join(counts) or "No problems found", file=out)
    return 1 if any(problem.severity == "error" for problem in problems) else 0


def _show_problems(problems: list[Problem], out: TextIO) -> None:
    for problem in problems:
        place = problem.file or ""
        if problem.setting:
            place = f"{place}  ({problem.setting})" if place else problem.setting
        print(_visible(f"{problem.severity:<9}{place}"), file=out)
        for line in (problem.message, problem.fix):
            if line:
                print(_visible(f"         {line}"), file=out)
        print(file=out)


# ── run ──────────────────────────────────────────────────────────────────────


async def _run(args: argparse.Namespace, out: TextIO) -> int:
    def start(project: Project) -> Awaitable[Run]:
        return project.start(
            args.target, args.message,
            kind="agent" if args.agent else "workflow",
            variables=dict(args.var),
            approve=approver(),
            on_event=_progress(project.tool_label),
        )

    return await _run_it(args, out, start)


async def _ask(args: argparse.Namespace, out: TextIO) -> int:
    if args.where:
        return await _show_where(args, out)

    def start(project: Project) -> Awaitable[Run]:
        return project.ask(
            args.message, variables=dict(args.var), approve=approver(),
            on_event=_progress(project.tool_label),
        )

    return await _run_it(args, out, start)


async def _show_where(args: argparse.Namespace, out: TextIO) -> int:
    try:
        async with _open(args.project) as project:
            where = await project.where(args.message)
    except ProjectError as exc:
        _show_problems(exc.problems, sys.stderr)
        return COULD_NOT_START
    for number, step in enumerate(where.steps):
        print(_visible(valid_unicode(_went(step, number))), file=out, flush=True)
    if where.problem:
        _say(where.problem)
    given = dict(args.var)
    if needs := [name for name in where.needs if not given.get(name)]:
        _say(f"To run, it also needs {', '.join(needs)}. Give it with "
             f"{' '.join(f'--var {name}=...' for name in needs)}")
    return 0 if where.to and not needs else 1


def _went(step: Mapping[str, Any], number: int) -> str:
    """Say where a message went, and why."""
    if step["how"] == "nothing fits":
        text = f"Nothing fits, so to {step['name']}" if step["name"] else "Nothing fits"
    else:
        text = f"{'Then' if number else 'Went'} to {step['name'] or 'nobody'}"
    if step["how"] == "only one":
        return f"{text}, the only choice"
    why = " ".join(step["why"].split())
    return f"{text}: {why if step['how'] == 'rule' else json.dumps(why, ensure_ascii=False)}" if why else text


async def _run_it(
    args: argparse.Namespace, out: TextIO, start: Callable[[Project], Awaitable[Run]]
) -> int:
    code = COULD_NOT_START  # If closing the project fails, how the run itself ended
    try:
        project = _open(args.project)
        async with project:
            run = await start(project)
            code = 1
            _show_problems(run.problems, sys.stderr)
            try:
                record = await run.wait()
            except asyncio.CancelledError:
                code = CANCELLED
                _show_outcome(await run.cancel())
                raise
            _show_outcome(record)
            if record.answer:
                print(valid_unicode(record.answer), file=out, flush=True)
    except ProjectError as exc:
        _show_problems(exc.problems, sys.stderr)
        return code
    return 0 if record.status == "completed" else 1


def _show_outcome(record: RunRecord) -> None:
    started, ended = (
        datetime.fromisoformat(time) for time in (record.started_at, record.finished_at or "")
    )
    _say(
        f"{_OUTCOMES[record.status]} in {(ended - started).total_seconds():.1f}s, "
        f"{sum(record.tokens.values()):,} tokens. Saved as {record.id}"
    )
    if record.error:
        _say(record.error)
    if record.needs:
        _say(f"For example: {' '.join(f'--var {name}=...' for name in record.needs)}")


def _progress(label: Callable[[str], str]) -> Callable[[RunEvent], Awaitable[None]]:
    choices: set[str] = set()  # Each is told in one line
    places = itertools.count()

    async def show(event: RunEvent) -> None:
        data = event.data
        step = data.get("node")
        if event.type == events.PLACE_CHOSEN:
            _say(_went(data, next(places)))
        if not step:
            return
        tool = label(data["tool"]) if "tool" in data else ""
        text = None
        if event.type == events.NODE_STARTED:
            if data.get("choice"):
                choices.add(step)
            else:
                text = "started"
        elif event.type == events.PATH_CHOSEN:
            why = data["why"] if data["paths"] else data["why"].replace("No", "no", 1)
            text = f"took {joined(data['paths'] or [OTHERWISE])}, as {why}"
        elif event.type == events.TOOL_CALLED:
            text = f"{tool} {json.dumps(data['input'], ensure_ascii=False)}"
        elif event.type == events.TOOL_RESULT and data["is_error"]:
            text = f"{tool} failed: {data['result']}"
        elif event.type == events.FOREACH_ITERATION:
            text = f"{data['index'] + 1} of {data['total']}"
        elif event.type == events.LOOP_LIMIT_REACHED:
            text = f"reached {data['limit']}, so it is answering now"
        elif event.type == events.ERROR:
            text = f"failed: {data['error']}"
        elif event.type == events.NODE_COMPLETED and not data["error"] and step not in choices:
            text = "done"
        if text:
            _say(_shorten(f"{step}: {text}"))

    return show


# ── serve ────────────────────────────────────────────────────────────────────


async def _serve(args: argparse.Namespace, out: TextIO) -> int:
    try:
        from agentflow.server.serve import serve
    except ModuleNotFoundError as exc:
        if exc.name not in ("starlette", "uvicorn"):
            raise
        _say('The browser page needs more packages: pip install "gittielabs-agentflow[serve]"')
        return COULD_NOT_START

    try:
        listener = socket.create_server(
            (args.host, args.port), family=socket.AF_INET6 if ":" in args.host else socket.AF_INET
        )
    except (OSError, OverflowError) as exc:
        reason = getattr(exc, "strerror", None) or exc
        _say(f"Couldn't use port {args.port}: {reason}. Choose another with --port.")
        return COULD_NOT_START

    # Docker may publish a different port from the one used inside
    port = os.environ.get("AGENTFLOW_PORT") or args.port
    with listener:
        try:
            async with _open(args.project) as project:
                description = project.describe()
                _show_problems(description.problems, sys.stderr)

                def ready(token: str) -> None:
                    _say(f"{description.name} is running. Open this link to sign in:")
                    _say(f"\n  http://127.0.0.1:{port}/#token={token}\n")
                    _say("Press Ctrl-C to stop.")

                await serve(project, listener, args.allow_host, args.read_only, ready)
        except ProjectError as exc:
            _show_problems(exc.problems, sys.stderr)
            return COULD_NOT_START
    return 0


# ── Approval ─────────────────────────────────────────────────────────────────


def approver() -> Callable[[ToolApprovalRequest], Awaitable[ToolApproval]]:
    """Return a function that asks the person at the terminal about a tool."""
    one_at_a_time = asyncio.Lock()

    async def ask(request: ToolApprovalRequest) -> ToolApproval:
        name = request.label or request.call.name
        async with one_at_a_time:
            if not _can_ask():
                _say(f"{name} needs approval, and there is no terminal to ask in. Denied.")
                return ToolApproval(False, "this needs approval, and there was nobody to ask")
            _say(f"\n{name} ({request.call.name}) needs approval, for {request.agent}:")
            if request.calls:
                _say(f"It calls {request.calls}")
            _say(json.dumps(request.call.input, indent=2, ensure_ascii=False, default=str))
            print("Allow it? [y/N] ", end="", file=sys.stderr, flush=True)
            answer = await in_thread(_read_answer)
            return ToolApproval(answer.strip().lower() in ("y", "yes"))

    return ask


def _can_ask() -> bool:
    return sys.stdin.isatty() and sys.stderr.isatty()


def _read_answer() -> str:
    terminal = sys.stdin.fileno()
    try:
        import termios
        # Keys pressed before the question was shown aren't an answer to it
        termios.tcflush(terminal, termios.TCIFLUSH)
    except (ImportError, OSError):
        pass  # Windows
    # Not input(): Python can crash on exit if a thread is still waiting in it
    return os.read(terminal, 1024).decode(errors="replace")


# ── Output ───────────────────────────────────────────────────────────────────


def _say(text: str) -> None:
    print(_visible(text), file=sys.stderr, flush=True)


def _visible(text: str) -> str:
    """Show control characters as codes.

    A model chooses some of this text. In a terminal, control characters could
    hide part of what a person is being asked to approve.
    """
    return "".join(
        char if char.isprintable() or char == "\n" else json.dumps(char)[1:-1] for char in text
    )


def _shorten(text: Any, length: int = 160) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= length else f"{text[:length - 1]}…"

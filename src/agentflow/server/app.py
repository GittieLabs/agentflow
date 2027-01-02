"""What the page asks the server for."""
from __future__ import annotations

from collections.abc import Collection
from dataclasses import asdict
from pathlib import Path

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from agentflow._threads import in_thread
from agentflow.project import Project, ProjectError
from agentflow.project.editing import Start
from agentflow.project.tools import TooManyTries
from agentflow.server import editing
from agentflow.server.access import SIGN_IN, AccessControl, read_json, refusal
from agentflow.server.live import LiveRun, LiveRuns, TooManyRuns
from agentflow.server.stream import follow

STATIC = Path(__file__).with_name("static")  # Built from web/
LISTED = 50


def create_app(
    project: Project, token: str, allowed_hosts: Collection[str] = (), read_only: bool = False
) -> Starlette:
    """Create the server's app for a project that is already open."""
    page = (
        Mount("/", StaticFiles(directory=STATIC, html=True))
        if (STATIC / "index.html").exists() else Route("/", page_missing)
    )
    app = Starlette(
        routes=[
            Route(SIGN_IN, is_signed_in, methods=["GET"]),
            Route(SIGN_IN, sign_in, methods=["POST"]),
            Route("/api/project", describe),
            Route("/api/config/{kind}/{name:path}", show_config),
            Route("/api/tools/try", try_tool, methods=["POST"]),
            Route("/api/servers/look", look_at_server, methods=["POST"]),
            Route("/api/runs", list_runs, methods=["GET"]),
            Route("/api/runs", start_run, methods=["POST"]),
            Route("/api/where", show_where, methods=["POST"]),
            Route("/api/runs/{run_id}/stream", stream_run),
            Route("/api/runs/{run_id}/stop", stop_run, methods=["POST"]),
            Route(
                "/api/runs/{run_id}/approvals/{approval_id}", answer_approval, methods=["POST"]
            ),
            *editing.routes,
            Route("/api/{rest:path}", unknown_address, methods=["GET", "POST"]),
            page,
        ],
        middleware=[Middleware(AccessControl, token=token, allowed_hosts=allowed_hosts)],
        exception_handlers={HTTPException: _refused, ProjectError: _has_problems,
                            **editing.refusals},
    )
    app.state.project = project
    app.state.read_only = read_only
    app.state.runs = LiveRuns(project)
    app.state.closing = False  # Set to end open streams, which would hold up stopping
    return app


async def _refused(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, HTTPException)
    message = "There is nothing at this address." if exc.status_code == 404 else exc.detail
    return refusal(exc.status_code, message)


async def _has_problems(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, ProjectError)
    problems = [asdict(problem) for problem in exc.problems]
    return JSONResponse({"message": "The project has problems.", "problems": problems}, 422)


async def unknown_address(request: Request) -> Response:
    raise HTTPException(404)  # Rather than looking for a file with this name


async def page_missing(request: Request) -> Response:
    return PlainTextResponse(
        "This copy of AgentFlow doesn't include the browser page. Install a released version:\n"
        '  pip install "gittielabs-agentflow[serve]"\n'
        "or, in a copy of the source, build it:\n"
        "  cd web && npm ci --ignore-scripts && npm run build\n", 503,
    )


async def is_signed_in(request: Request) -> Response:
    access: AccessControl = request.state.access
    if access.is_signed_in(request.scope):
        return Response(status_code=204)
    return refusal(401, "Sign in with the link shown in the terminal.")


async def sign_in(request: Request) -> Response:
    access: AccessControl = request.state.access
    if not access.is_token((await read_json(request)).get("token")):
        return refusal(401, "That isn't the right token.")
    response = Response(status_code=204)
    access.sign_in(response)
    return response


async def describe(request: Request) -> Response:
    project: Project = request.app.state.project
    description = await in_thread(project.describe)
    if request.app.state.read_only:
        description.editing = "read-only"
    return JSONResponse(asdict(description))


async def show_config(request: Request) -> Response:
    project: Project = request.app.state.project
    kind, name = request.path_params["kind"], request.path_params["name"]
    if kind not in ("agent", "workflow", "tool", "server", "domain", "router"):
        raise HTTPException(404)
    try:
        if kind == "tool":
            return JSONResponse(asdict(await in_thread(project.tool_page, name)))
        if kind == "server":
            return JSONResponse(asdict(await in_thread(project.server_page, name)))
        if kind in ("domain", "router"):
            start = Start("file", name)
            return JSONResponse(asdict(await in_thread(project.editor.open, kind, start)))
        return JSONResponse(asdict(await in_thread(project.details, kind, name)))
    except KeyError as exc:
        raise HTTPException(404) from exc


async def try_tool(request: Request) -> Response:
    """Use a tool once. Pressing the button is the approval."""
    project: Project = request.app.state.project
    body = await read_json(request)
    name, inputs = body.get("name"), body.get("inputs")
    edit = editing.read_edit(request, body["edit"]) if "edit" in body else None
    if edit and edit.kind != "tool" or not edit and not isinstance(name, str):
        raise HTTPException(422, "Choose a tool.")
    if not isinstance(inputs, dict):
        raise HTTPException(422, "The request couldn't be read.")
    try:
        return JSONResponse(asdict(await project.try_tool(name or "", inputs, edit)))
    except TooManyTries as exc:
        return refusal(409, str(exc))
    except editing.NotThere:
        raise
    except KeyError as exc:
        raise HTTPException(404) from exc


async def look_at_server(request: Request) -> Response:
    """Connect to a server, or start it, to see its tools. It can take a minute."""
    project: Project = request.app.state.project
    body = await read_json(request)
    name = body.get("name")
    edit = editing.read_edit(request, body["edit"]) if "edit" in body else None
    if edit and edit.kind != "server" or not edit and not isinstance(name, str):
        raise HTTPException(422, "Choose a server.")
    try:
        return JSONResponse(asdict(await project.look_at(name or "", edit)))
    except TooManyTries as exc:
        return refusal(409, str(exc))
    except editing.NotThere:
        raise
    except KeyError as exc:
        raise HTTPException(404) from exc


# ── Runs ─────────────────────────────────────────────────────────────────────


def _find(request: Request) -> LiveRun | None:
    """Return the run a request is about, or None if this server isn't running it."""
    run_id = request.path_params["run_id"]
    live = request.app.state.runs.get(run_id)
    if live is None:
        try:
            request.app.state.project.runs.follow(run_id)
        except KeyError as exc:
            raise HTTPException(404) from exc
    return live


async def list_runs(request: Request) -> Response:
    project: Project = request.app.state.project
    live_runs: LiveRuns = request.app.state.runs
    runs = []
    for summary in await in_thread(project.runs.summaries, LISTED):
        live = live_runs.get(summary.id)
        runs.append({
            **asdict(summary),
            "message": _shorten(summary.message),
            "waiting": len(live.approvals) if live else 0,
        })
    return JSONResponse({"runs": runs})


def _shorten(text: str, length: int = 200) -> str:
    return text if len(text) <= length else f"{text[:length - 1]}…"


async def start_run(request: Request) -> Response:
    body = await read_json(request)
    kind, target, message = body.get("kind"), body.get("target"), body.get("message")
    variables = body.get("variables", {})
    target = "" if kind == "ask" else target
    if kind not in ("workflow", "agent", "ask") or not isinstance(target, str):
        raise HTTPException(422, "Choose a workflow or an agent.")
    if not isinstance(message, str) or not message.strip():
        raise HTTPException(422, "Type a message first.")
    if not isinstance(variables, dict) or not all(isinstance(v, str) for v in variables.values()):
        raise HTTPException(422, "Every value must be text.")
    live_runs: LiveRuns = request.app.state.runs
    try:
        edit = editing.read_edit(request, body["edit"]) if "edit" in body else None
        run = await live_runs.start(kind, target, message, variables, edit)
    except TooManyRuns as exc:
        return refusal(409, str(exc))
    return JSONResponse({"id": run.id}, 201)


async def show_where(request: Request) -> Response:
    """Say where a message would go. Nothing runs, and nothing is kept."""
    body = await read_json(request)
    message = body.get("message")
    if not isinstance(message, str) or not message.strip():
        raise HTTPException(422, "Type a message first.")
    edit = editing.read_edit(request, body["edit"]) if "edit" in body else None
    try:
        return JSONResponse(asdict(await request.app.state.project.where(message, edit=edit)))
    except TooManyTries as exc:
        return refusal(409, str(exc))


async def stream_run(request: Request) -> Response:
    state = request.app.state
    live = _find(request)
    after = request.headers.get("last-event-id") or request.query_params.get("after", "")
    messages = follow(
        state.project.runs, request.path_params["run_id"], live,
        int(after) if after.isdecimal() and len(after) < 16 else 0, lambda: state.closing,
    )
    return StreamingResponse(messages, media_type="text/event-stream")


async def stop_run(request: Request) -> Response:
    live = _find(request)
    if live is None or not live.is_running:
        return refusal(409, "This run has ended, or was started somewhere else.")
    await live.run.cancel()
    return Response(status_code=202)


async def answer_approval(request: Request) -> Response:
    live = _find(request)
    body = await read_json(request)
    approved, reason = body.get("approved"), body.get("reason", "")
    if not isinstance(approved, bool) or not isinstance(reason, str):
        raise HTTPException(422, "Allow it or deny it.")
    if live is None or not live.answer(request.path_params["approval_id"], approved, reason):
        return refusal(409, "This was already answered, or the run has ended.")
    return Response(status_code=204)

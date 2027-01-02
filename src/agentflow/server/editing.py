"""Changing agents, shared text, workflows, tools and servers from the page."""
from __future__ import annotations

from dataclasses import asdict
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from agentflow._threads import in_thread
from agentflow.project.editing import Changed, Edit, Editor, EditKind, NotThere, Start
from agentflow.project.saving import NotSaved
from agentflow.server.access import read_json, refusal


def _editor(request: Request) -> Editor:
    return request.app.state.project.editor


def _must_be_on(request: Request) -> None:
    if request.app.state.read_only:
        raise HTTPException(403, "Editing is turned off on this server.")


async def choices(request: Request) -> Response:
    return JSONResponse(asdict(await in_thread(_editor(request).choices)))


async def open_edit(request: Request) -> Response:
    body = await read_json(request)
    kind, start = _kind(body), _start(body.get("start"))
    return JSONResponse(asdict(await in_thread(_editor(request).open, kind, start)))


async def preview(request: Request) -> Response:
    edit = read_edit(request, await read_json(request))
    return JSONResponse(asdict(await in_thread(_editor(request).preview, edit)))


async def save(request: Request) -> Response:
    edit = read_edit(request, await read_json(request))
    return JSONResponse({"name": await in_thread(_editor(request).save, edit)})


async def delete(request: Request) -> Response:
    _must_be_on(request)
    body = await read_json(request)
    kind, name, hash = _kind(body), body.get("name"), body.get("hash")
    if not isinstance(name, str) or not isinstance(hash, str):
        raise HTTPException(422, "Choose what to delete.")
    await in_thread(_editor(request).delete, kind, name, hash)
    return Response(status_code=204)


async def versions(request: Request) -> Response:
    """Return the earlier versions of one thing, or everything that was deleted."""
    body = await read_json(request)
    if body:
        name = body.get("name")
        if not isinstance(name, str):
            raise HTTPException(422, "Choose whose versions to show.")
        found = await in_thread(_editor(request).versions, _kind(body), name)
    else:
        found = await in_thread(_editor(request).deleted)
    return JSONResponse({"versions": [asdict(version) for version in found]})


def read_edit(request: Request, body: Any) -> Edit:
    """Return the edit that a request describes."""
    _must_be_on(request)
    body = body if isinstance(body, dict) else {}
    hash, changes = body.get("hash"), body.get("changes")
    if not isinstance(changes, dict) or not (hash is None or isinstance(hash, str)):
        raise HTTPException(422, "The request couldn't be read.")
    return Edit(_kind(body), _start(body.get("start")), hash, changes)


def _kind(body: dict[str, Any]) -> EditKind:
    kind = body.get("kind")
    if kind not in ("agent", "text", "workflow", "tool", "server"):
        raise HTTPException(422, "Choose an agent, shared text, a workflow, a tool or a server.")
    return kind


def _start(value: Any) -> Start:
    value = value if isinstance(value, dict) else {}
    source, name, version = value.get("source"), value.get("name"), value.get("version")
    needed = {"new": "", "file": name, "copy": name, "version": version}
    if not isinstance(source, str) or not isinstance(needed.get(source), str):
        raise HTTPException(422, "The request couldn't be read.")
    return Start(source, name if source in ("file", "copy") else None,  # type: ignore[arg-type]
                 version if source == "version" else None)


async def _changed(request: Request, exc: Exception) -> Response:
    return refusal(409, "This file has changed since you started editing it.")


async def _not_saved(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, NotSaved)
    problems = [asdict(problem) for problem in exc.problems]
    return JSONResponse({"message": str(exc), "problems": problems}, 422)


async def _missing(request: Request, exc: Exception) -> Response:
    return refusal(404, "This isn't here any more.")


routes = [
    Route("/api/edit/choices", choices),
    Route("/api/edit/open", open_edit, methods=["POST"]),
    Route("/api/edit/preview", preview, methods=["POST"]),
    Route("/api/edit/save", save, methods=["POST"]),
    Route("/api/edit/delete", delete, methods=["POST"]),
    Route("/api/edit/versions", versions, methods=["POST"]),
]
refusals: dict[Any, Any] = {Changed: _changed, NotSaved: _not_saved, NotThere: _missing}

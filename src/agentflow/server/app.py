"""What the page asks the server for."""
from __future__ import annotations

import json
from collections.abc import Collection
from dataclasses import asdict
from typing import Any

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from agentflow._threads import in_thread
from agentflow.project import Project, ProjectError
from agentflow.server.access import SIGN_IN, AccessControl, refusal

LONGEST_BODY = 1_000_000


def create_app(project: Project, token: str, allowed_hosts: Collection[str] = ()) -> Starlette:
    """Create the server's app for a project that is already open."""
    app = Starlette(
        routes=[
            Route(SIGN_IN, is_signed_in, methods=["GET"]),
            Route(SIGN_IN, sign_in, methods=["POST"]),
            Route("/api/project", describe),
        ],
        middleware=[Middleware(AccessControl, token=token, allowed_hosts=allowed_hosts)],
        exception_handlers={HTTPException: _refused, ProjectError: _has_problems},
    )
    app.state.project = project
    return app


async def _refused(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, HTTPException)
    message = "There is nothing at this address." if exc.status_code == 404 else exc.detail
    return refusal(exc.status_code, message)


async def _has_problems(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, ProjectError)
    problems = [asdict(problem) for problem in exc.problems]
    return JSONResponse({"message": "The project has problems.", "problems": problems}, 422)


async def read_json(request: Request) -> dict[str, Any]:
    """Return a request's body, or an empty dict if it isn't an object."""
    body = b""
    async for piece in request.stream():
        body += piece
        if len(body) > LONGEST_BODY:
            raise HTTPException(413, "This is too long to send.")
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise HTTPException(422, "The request couldn't be read.") from exc
    return data if isinstance(data, dict) else {}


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
    return JSONResponse(asdict(await in_thread(project.describe)))

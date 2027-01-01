"""Who may use the server.

A page can approve tools that act on real systems, so other websites open in the
same browser must not be able to use it, and neither must other people.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
from collections.abc import Collection
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import HTTPConnection, Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from agentflow.project.problems import ProjectError, not_permitted
from agentflow.project.runs import IGNORE_HISTORY

logger = logging.getLogger("agentflow.server")

THIS_COMPUTER = frozenset({"localhost", "127.0.0.1", "[::1]"})
SIGN_IN = "/api/session"
LONGEST_BODY = 1_000_000
_COOKIE_LASTS = 30 * 24 * 60 * 60
_HOST = re.compile(r"(\[[0-9a-fA-F:.]+\]|[A-Za-z0-9._-]+)(:\d+)?")
_HEADERS = {
    "Content-Security-Policy":
        "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def load_token(folder: Path) -> str:
    """Return a project's login token, creating it the first time."""
    home = folder / ".agentflow"
    path = home / "token"
    try:
        try:
            if token := path.read_text(encoding="utf-8").strip():
                return token
        except FileNotFoundError:
            pass
        return _create_token(home, path)
    except PermissionError as exc:
        raise ProjectError([not_permitted(path if _exists(path) else home)]) from exc


def _exists(path: Path) -> bool:
    try:
        return path.exists()
    except PermissionError:  # Some Python versions raise it for folders they can't open
        return False


def _create_token(home: Path, path: Path) -> str:
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    ignore = home / ".gitignore"
    if not ignore.exists():
        ignore.write_text(IGNORE_HISTORY, encoding="utf-8")
    token = secrets.token_urlsafe(32)
    path.unlink(missing_ok=True)  # So that the new file's permissions are ours
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(token + "\n")
    return token


def refusal(status: int, message: str) -> JSONResponse:
    return JSONResponse({"message": message, "problems": []}, status)


class AccessControl:
    """Checks every request before it reaches the app, and adds protective headers."""

    def __init__(self, app: ASGIApp, token: str, allowed_hosts: Collection[str] = ()) -> None:
        self._app = app
        self._token = token
        self._hosts = THIS_COMPUTER | {host.lower() for host in allowed_hosts}
        # Browsers share cookies between ports, so each project needs its own name
        self._cookie = f"agentflow_{hashlib.sha256(token.encode()).hexdigest()[:8]}"

    def is_token(self, given: object) -> bool:
        return isinstance(given, str) and secrets.compare_digest(
            given.encode("utf-8", "replace"), self._token.encode()
        )

    def sign_in(self, response: Response) -> None:
        response.set_cookie(
            self._cookie, self._token, max_age=_COOKIE_LASTS, httponly=True, samesite="strict"
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started = False

        async def protected(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = MutableHeaders(scope=message)
                headers.update(_HEADERS)
                if scope["path"].startswith("/api/"):
                    headers["Cache-Control"] = "no-store"
                elif scope["path"].startswith("/assets/") and message["status"] == 200:
                    # Their names change whenever their contents do
                    headers["Cache-Control"] = "public, max-age=31536000, immutable"
                else:
                    headers["Cache-Control"] = "no-cache"
            await send(message)

        scope.setdefault("state", {})["access"] = self
        try:
            app = self._refuse(scope) or self._app
            await app(scope, receive, protected)
        except Exception:
            logger.exception("%s %s failed", scope["method"], scope["path"])
            if started:
                raise
            response = refusal(500, "Something went wrong. The terminal has the details.")
            await response(scope, receive, protected)

    def _refuse(self, scope: Scope) -> Response | None:
        headers = Headers(scope=scope)
        host = headers.get("host", "").lower()
        match = _HOST.fullmatch(host)
        if not match or match[1] not in self._hosts:
            return refusal(
                403, "This address isn't allowed. Open the link shown in the terminal, or start "
                "the server with --allow-host.",
            )
        if scope["method"] not in ("GET", "HEAD"):
            origin = urlsplit(headers.get("origin", ""))
            if origin.scheme not in ("http", "https") or origin.netloc.lower() != host:
                return refusal(403, "Requests from other websites aren't allowed.")
            if headers.get("content-type", "").split(";")[0].strip() != "application/json":
                return refusal(403, "Requests must contain JSON.")
        path = scope["path"]
        if path.startswith("/api/") and path != SIGN_IN and not self.is_signed_in(scope):
            return refusal(401, "Sign in with the link shown in the terminal.")
        return None

    def is_signed_in(self, scope: Scope) -> bool:
        return self.is_token(HTTPConnection(scope).cookies.get(self._cookie))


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

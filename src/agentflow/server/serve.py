"""Starting and stopping the server."""
from __future__ import annotations

import contextlib
import signal
import socket
from collections.abc import Callable, Collection, Iterator
from types import FrameType
from typing import Any

import uvicorn
from starlette.applications import Starlette

from agentflow.project import Project
from agentflow.server.access import load_token
from agentflow.server.app import create_app

_SIGNALS = (signal.SIGINT, signal.SIGTERM)


async def serve(
    project: Project,
    listener: socket.socket,
    allowed_hosts: Collection[str],
    read_only: bool,
    ready: Callable[[str], None],
) -> None:
    """Serve an open project until the program is told to stop.

    Args:
        read_only: Whether to refuse changes to agents and shared text.
        ready: Called with the login token just before requests are answered.
    """
    token = load_token(project.folder)
    app = create_app(project, token, allowed_hosts, read_only)
    config = uvicorn.Config(
        app, log_level="warning", access_log=False, lifespan="off", server_header=False,
        timeout_graceful_shutdown=3,
    )
    ready(token)
    try:
        await _Server(config, app).serve(sockets=[listener])
    finally:
        await app.state.runs.close()


class _Server(uvicorn.Server):
    """Ends open streams when stopping. Otherwise it would wait for pages to be closed."""

    def __init__(self, config: uvicorn.Config, app: Starlette) -> None:
        super().__init__(config)
        self._app = app

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        self._app.state.closing = True
        super().handle_exit(sig, frame)

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        # uvicorn sends itself the signal again afterwards, which would end the
        # program before its runs are saved and the project is closed
        before: dict[int, Any] = {sig: signal.signal(sig, self.handle_exit) for sig in _SIGNALS}
        try:
            yield
        finally:
            for sig, handler in before.items():
                signal.signal(sig, handler)

"""A small service on this computer, for tools to call."""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qsl

import pytest


@dataclass
class Received:
    method: str
    path: str  # As it was sent
    headers: dict[str, str]
    body: bytes

    @property
    def query(self) -> list[tuple[str, str]]:
        return parse_qsl(self.path.partition("?")[2], keep_blank_values=True)

    @property
    def json(self) -> Any:
        return json.loads(self.body)


@dataclass
class Service:
    """``answer`` is what it answers: a value, or a function that is given the request.

    Text, bytes and anything JSON can hold are sent with status 200. For more, use
    ``(status, headers, body)``, where the body can also be many pieces.
    """

    answer: Any = field(default_factory=lambda: {"ok": True})
    received: list[Received] = field(default_factory=list)
    port: int = 0

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def last(self) -> Received:
        return self.received[-1]


def _handler(service: Service) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def handle_one_request(self) -> None:
            try:
                super().handle_one_request()
            except OSError:  # The tool stopped listening
                self.close_connection = True

        def reply(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            headers = {name.lower(): value for name, value in self.headers.items()}
            service.received.append(Received(self.command, self.path, headers, body))
            answer = service.answer
            if callable(answer):
                answer = answer(service.last)
            status, sent, body = answer if isinstance(answer, tuple) else (200, {}, answer)
            if status is None:  # Hangs up
                self.close_connection = True
                return
            if isinstance(body, str):
                body = body.encode()
                sent = {"Content-Type": "text/plain; charset=utf-8", **sent}
            elif isinstance(body, (dict, list, int, float)):
                body = json.dumps(body).encode()
                sent = {"Content-Type": "application/json", **sent}
            self.send_response(status)
            for name, value in sent.items():
                self.send_header(name, value)
            self.end_headers()
            for piece in [body] if isinstance(body, bytes) else body:
                self.wfile.write(piece)
                self.wfile.flush()

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = reply

    return Handler


def running(service: Service, tls: Any = None) -> ThreadingHTTPServer:
    """Start a service. Shut down what this returns."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(service))
    server.daemon_threads = True
    server.handle_error = lambda *args: None
    if tls:
        server.socket = tls.wrap_socket(server.socket, server_side=True)
    service.port = server.server_address[1]
    threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
    return server


@pytest.fixture
def service():
    found = Service()
    server = running(found)
    yield found
    server.shutdown()
    server.server_close()

"""MCP servers on this computer, for tests: at an address, and as programs."""
from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from agentflow.tools.mcp_server import McpServer, ServerInputs, ServerTool
from agentflow.tools.web_service import Key
from tests.service import Received, Service, running

TOKEN = "long-library-key-1"
PROGRAM = str(Path(__file__).with_name("mcp_program.py"))
QUERY = {
    "type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}},
    "required": ["query"],
}


def offer(name: str, about: str = "", inputs: Any = None, **more: Any) -> dict[str, Any]:
    return {"name": name, "description": about, "inputSchema": inputs or {"type": "object", "properties": {}}, **more}


def text(said: str, **more: Any) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": said}], **more}


@dataclass
class Library:
    """A server at an address. Tests change ``tools`` and ``answers`` while it runs."""

    service: Service
    tools: list[dict[str, Any]] = field(default_factory=lambda: [
        offer("search_books", "Search the catalog by title or author.", QUERY, title="Search the catalog",
              annotations={"readOnlyHint": True}),
        offer("lookup_book", "Look up a book by its exact title."),
        offer("order_book", "Orders a copy. It is charged to your account.",
              annotations={"destructiveHint": True}),
    ])
    answers: dict[str, Any] = field(default_factory=dict)  # By tool: a result, an error, or an HTTP answer
    refuses: Any = None  # An HTTP answer to everything
    page: int = 100
    lists: int = 0
    used: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    @property
    def address(self) -> str:
        return f"{self.service.address}/mcp"

    def server(self, **changes: Any) -> McpServer:
        return McpServer(**{"name": "library", "label": "Library", "address": self.address, **changes})

    def chosen(self, tool: str = "search_books", **changes: Any) -> ServerTool:
        found = next(each for each in self.tools if each["name"] == tool)
        return ServerTool(**{
            "name": f"library_{tool}", "label": tool, "about": found["description"],
            "server": self.server(), "tool": tool, "inputs": ServerInputs(found["inputSchema"]), **changes})

    def reply(self, request: Received) -> Any:
        if self.refuses is not None:
            return self.refuses
        if request.method != "POST":
            return 405, {}, ""
        asked = request.json
        if "id" not in asked:
            return 202, {}, ""
        method, given = asked["method"], asked.get("params") or {}
        if method == "initialize":
            result: Any = {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
                           "serverInfo": {"name": "library", "version": "1"}}
        elif method == "tools/list":
            self.lists += 1
            at = int(given.get("cursor") or 0)
            result = {"tools": self.tools[at:at + self.page]}
            if at + self.page < len(self.tools):
                result["nextCursor"] = str(at + self.page)
        elif method == "tools/call":
            self.used.append((given["name"], given.get("arguments") or {}))
            result = self.answers.get(given["name"], text(f"{given['name']} worked"))
            if callable(result):
                result = result(given.get("arguments") or {})
            if isinstance(result, tuple):
                return result
        else:
            result = {"error": {"code": -32601, "message": "Method not found"}}
        answer = result if "error" in result else {"result": result}
        return {
            "jsonrpc": "2.0", "id": asked["id"], **answer}


@pytest.fixture
def library():
    service = Service()
    found = Library(service)
    service.answer = found.reply
    server = running(service)
    yield found
    server.shutdown()
    server.server_close()


def program(kind: str = "good", started: Path | None = None, **changes: Any) -> McpServer:
    args = (PROGRAM, kind, *([str(started)] if started else []))
    return McpServer(**{"name": "files", "label": "Files", "command": sys.executable, "args": args, **changes})


def of_program(server: McpServer, tool: str, **changes: Any) -> ServerTool:
    from tests.mcp_program import TOOLS

    about, inputs = TOOLS[tool]
    return ServerTool(**{"name": f"files_{tool}", "label": tool, "about": about, "server": server,
                         "tool": tool, "inputs": ServerInputs(inputs), **changes})


def with_key(**changes: Any) -> dict[str, Any]:
    return {"keys": (Key("LIBRARY_TOKEN", "Authorization", before="Bearer "),), **changes}


def left_running(started: Path) -> list[int]:
    """Return the programs that are still there, after a moment for the last ones to go."""
    numbers = [int(line) for line in started.read_text().split()] if started.exists() else []
    until = time.monotonic() + 1
    while (left := [each for each in numbers if _is_there(each)]) and time.monotonic() < until:
        time.sleep(0.02)
    return left


def _is_there(number: int) -> bool:
    try:
        os.kill(number, 0)
    except ProcessLookupError:
        return False
    return True

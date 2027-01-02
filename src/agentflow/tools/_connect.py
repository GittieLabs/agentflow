"""Connecting to MCP servers, and using the tools that people chose from them.

This is the only file that needs the ``mcp`` package. A server chooses what its tools
say, and a model only fills in inputs. So what a server says is compared with what a
person accepted before a tool is used, and keys are kept out of every text that
leaves this file.
"""
from __future__ import annotations

import asyncio
import collections
import contextlib
import http
import json
import logging
import math
import os
import re
import threading
import time
import uuid
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, TextIO
from urllib.parse import urlencode

from agentflow.tools._safe import (
    LONGEST_ERROR,
    MOST_BYTES,
    Called,
    Hider,
    Resolve,
    ToolFailed,
    allowed,
    cut,
    quiet,
    silence,
)
from agentflow.tools._take import TakeError, take
from agentflow.tools.mcp_server import (
    McpServer,
    ServerTool,
    can_be_inputs,
    is_same,
    package_problem,
    secrets_of,
    server_problems,
)

if TYPE_CHECKING:
    import anyio
    import httpx2
    from mcp import Client

START_SECONDS: float = 60  # To connect or start, and to list the tools. Some are downloaded first
MOST_TOOLS = 500
MODE: Any = "auto"  # The newest protocol that a server knows. Tests choose an older one

_MOST_PAGES = 100
_LONGEST_TOOL = 100_000  # Characters, of its description and inputs
_LINES_KEPT = 20  # Of what a program prints
_LONGEST_LINE = 2_000
_STOP_SECONDS = 10  # Before a connection is cut. A program has its own, shorter limits
_CONNECT_SECONDS = 5  # Before the next address is tried
_MAYBE_DONE = " What was asked may have been done."
_TOO_BIG = "The answer is over 1 MB."
_ASKED = re.compile(r"elicitation|sampling|input.?required", re.IGNORECASE)
_NOT_TEXT = {"image": "A picture", "audio": "A sound", "resource": "A file"}

printed = logging.getLogger("agentflow.servers")


@dataclass(frozen=True)
class Offered:
    """A tool that a server has, in its own words, with keys hidden."""

    tool: str
    title: str | None
    about: str
    inputs: dict[str, Any] | None  # None if they can't be used
    says: tuple[str, ...]  # What the server claims, which nothing should depend on


class Connections:
    """The servers of one run, or of one look or try.

    Each is connected to, or started, when it is first needed. Close this to stop them.
    """

    def __init__(
        self, folder: Path, env: Mapping[str, str], resolve: Resolve | None = None
    ) -> None:
        self._folder = folder
        self._env = env
        self._resolve = resolve
        self._open: dict[str, _Connection] = {}
        self._all: list[_Connection] = []
        self._closed = False

    async def offered(self, server: McpServer) -> list[Offered]:
        """Return the tools that a server has now.

        Raises:
            ToolFailed: if it can't be reached or started.
        """
        return (await self._to(server).ready())[1]

    async def use(self, tool: ServerTool, values: Mapping[str, Any]) -> Called:
        """Use a tool, if the server still says what a person accepted. It doesn't raise."""
        began = time.monotonic()
        answer, status = None, None
        try:
            connection = self._to(tool.server)
            client, offered = await connection.ready()
            _compare(tool, offered)
            answer, text = await connection.use(client, tool, values)
            shown, failed = _for_model(tool, answer, text), False
        except (ToolFailed, TakeError) as exc:
            shown, failed = Hider(secrets_of(tool.server, self._env)).text(str(exc)), True
            status = getattr(exc, "status", None)
        shown, left_out = cut(shown)
        return Called(status, round(time.monotonic() - began, 3), answer, shown, failed, left_out)

    async def close(self) -> None:
        """Disconnect, and stop every program. It returns when they have stopped."""
        self._closed = True
        # Whoever waits may be cancelled meanwhile, and the programs still have to stop
        await asyncio.shield(asyncio.gather(*(each.close() for each in self._all)))

    def _to(self, server: McpServer) -> _Connection:
        known = self._open.get(server.name)
        if known and not (known.ended and server.address is not None):
            return known
        if self._closed:
            raise ToolFailed(f"{server.label} can't be used any more, as the run has ended.")
        for check in (package_problem(), *(each[1:] for each in server_problems(server, self._env))):
            if check:
                raise ToolFailed(f"{check[0]} {check[1]}")
        made = _Connection(server, self._folder, self._env, self._resolve)
        self._open[server.name] = made
        self._all.append(made)
        return made


def _compare(tool: ServerTool, offered: list[Offered]) -> None:
    now = next((each for each in offered if each.tool == tool.tool), None)
    if now is None:
        raise ToolFailed(f"{tool.server.label} doesn't have this tool any more.")
    if not is_same(tool, now.about, now.inputs):
        raise ToolFailed(
            f"{tool.server.label} has changed this tool since someone accepted it. "
            "A person has to look at it on the server's page.")


def _for_model(tool: ServerTool, answer: Any, text: str) -> str:
    if tool.take is None:
        return text if text.strip() else "It worked. The server sent nothing back."
    if isinstance(answer, str):
        raise ToolFailed("The answer isn't data, so nothing can be taken from it.")
    return take(tool.take, answer)


# ── One connection ───────────────────────────────────────────────────────────


class _Connection:
    """One server, which a task of its own connects to and disconnects from.

    The task is asked to stop, and never cancelled from outside, which could leave a
    program running.
    """

    def __init__(
        self, server: McpServer, folder: Path, env: Mapping[str, str], resolve: Resolve | None
    ) -> None:
        import anyio

        self._server = server
        self._folder = folder
        self._env = env
        self._resolve = resolve
        self._hider = Hider(secrets_of(server, env))
        self._lines: collections.deque[str] = collections.deque(maxlen=_LINES_KEPT)
        self._stop = asyncio.Event()
        self._scope: anyio.CancelScope = anyio.CancelScope()
        self._ready: asyncio.Future[tuple[Client, list[Offered]]] = (
            asyncio.get_running_loop().create_future())
        self._ready.add_done_callback(lambda done: done.cancelled() or done.exception())
        self.refusal: ToolFailed | None = None  # The last one, while connecting
        self.failures: dict[str, ToolFailed] = {}  # Of uses, by a mark that is in their answer
        self._lost = False  # Whether the server forgot us
        with quiet():  # The task keeps this
            self._task = asyncio.create_task(self._run())

    @property
    def ended(self) -> bool:
        return self._task.done() or self._lost

    async def ready(self) -> tuple[Client, list[Offered]]:
        if self._ready.done() and not self._ready.exception() and self.ended:
            raise ToolFailed(
                f"{self._server.label} has stopped, and isn't started again in the same run.")
        return await asyncio.shield(self._ready)

    async def close(self) -> None:
        if self._ready.done():
            self._stop.set()
            await asyncio.wait([self._task], timeout=_STOP_SECONDS)
        self._scope.cancel()
        await asyncio.wait([self._task])

    async def _run(self) -> None:
        import anyio

        try:
            with self._scope, anyio.fail_after(START_SECONDS) as limit:
                async with self._client() as client:
                    offered = await self._list(client)
                    limit.deadline = math.inf
                    self._ready.set_result((client, offered))
                    await self._stop.wait()
        except BaseException as exc:
            if not self._ready.done():
                self._ready.set_exception(self._in_words(exc))
            if not isinstance(exc, (Exception, BaseExceptionGroup)):
                raise
        finally:
            if not self._ready.done():
                self._ready.set_exception(ToolFailed(f"{self._server.label} was stopped."))

    @contextlib.asynccontextmanager
    async def _client(self) -> AsyncIterator[Client]:
        from mcp import Client

        # Checking answers could take very long, and would fetch what their description names
        make = self._at_address() if self._server.address is not None else self._program()
        async with make as transport:
            _silence_all()
            async with Client(transport, mode=MODE, validate_tool_results=False) as client:
                yield client

    async def _list(self, client: Client) -> list[Offered]:
        found: list[Offered] = []
        cursor = None
        for _ in range(_MOST_PAGES):
            page = await client.list_tools(cursor=cursor)
            for tool in page.tools:
                about = self._hider.text(tool.description or "")
                inputs = self._hider.within(tool.input_schema)
                fits = can_be_inputs(inputs) and (
                    len(about) + len(json.dumps(inputs, default=str)) <= _LONGEST_TOOL)
                found.append(Offered(
                    tool.name, self._hider.text(tool.title) if tool.title else None, about,
                    inputs if fits else None, _claims(tool.annotations)))
            cursor = page.next_cursor
            if not cursor or len(found) >= MOST_TOOLS:
                break
        return found[:MOST_TOOLS]

    # ── Using a tool ─────────────────────────────────────────────────────────

    async def use(
        self, client: Client, tool: ServerTool, values: Mapping[str, Any]
    ) -> tuple[Any, str]:
        """Return the answer, and its text. Keys are hidden in both."""
        from mcp.shared.exceptions import ConnectionClosedError, MCPError, SessionNotFoundError

        label = self._server.label
        try:
            with quiet():
                async with asyncio.timeout(tool.seconds):
                    result = await client.call_tool(tool.tool, dict(values))
        except TimeoutError:
            wait = f"{tool.seconds:g} second{'' if tool.seconds == 1 else 's'}"
            raise ToolFailed(f"{label} took longer than {wait}.{_MAYBE_DONE}") from None
        except (ConnectionClosedError, SessionNotFoundError):
            self._lost = True
            raise ToolFailed(f"{label} stopped before it had answered.{_MAYBE_DONE}") from None
        except MCPError as exc:
            said = exc.error.message
            if ours := self.failures.pop(str(exc.error.data), None):
                raise ours from None
            if _ASKED.search(said):
                raise ToolFailed("It asked a question, which tools can't answer yet.") from None
            if "byte limit" in said:
                raise ToolFailed(_TOO_BIG) from None
            raise ToolFailed(f"{label} answered: {self._hider.text(said)[:LONGEST_ERROR]}") from None
        except Exception:  # An answer that isn't as the protocol says
            raise ToolFailed(f"{label} answered in a way that can't be read.{_MAYBE_DONE}") from None
        text = "\n".join(map(_text_of, result.content))
        answer = result.structured_content
        if len(text) > MOST_BYTES or (
            answer is not None and len(json.dumps(answer, default=str)) > MOST_BYTES
        ):
            raise ToolFailed(_TOO_BIG)
        if result.is_error:
            raise ToolFailed(self._hider.text(text).strip()[:LONGEST_ERROR]
                             or "It failed, and the server didn't say why.")
        if answer is None:
            answer = _as_data(text)
        elif not text.strip():
            text = json.dumps(answer, ensure_ascii=False)
        hidden = self._hider.within(answer)
        if hidden != answer and not isinstance(answer, str) and _as_data(text) == answer:  # Reading found a key written in codes
            return hidden, json.dumps(hidden, ensure_ascii=False)
        return hidden, self._hider.text(text)

    def _in_words(self, exc: BaseException) -> ToolFailed:
        """Say why it couldn't be connected to or started."""
        while isinstance(exc, BaseExceptionGroup):
            exc = exc.exceptions[0]
        label = self._server.label
        if isinstance(exc, ToolFailed):
            return exc
        if isinstance(exc, TimeoutError):
            return ToolFailed(f"{label} wasn't ready after {START_SECONDS:g} seconds.")
        if self._server.address is not None:
            return self.refusal or ToolFailed(
                f"{label} didn't answer like an MCP server. Check the address.")
        if isinstance(exc, FileNotFoundError):
            return ToolFailed(
                f"Couldn't start {label}: there is no program called '{self._server.command}'.")
        if isinstance(exc, OSError):
            return ToolFailed(f"Couldn't start {label}: {exc.strerror or 'it was refused'}.")
        said = "\n".join(self._lines)
        return ToolFailed(f"{label} stopped before it was ready."
                          + (f" It said:\n{said}" if said else " It said nothing."))

    # ── A program ────────────────────────────────────────────────────────────

    @contextlib.asynccontextmanager
    async def _program(self) -> AsyncIterator[Any]:
        from mcp import StdioServerParameters
        from mcp.client.stdio import stdio_client

        server = self._server
        given = {name: self._env[name] for name in server.env}
        reading, writing = os.pipe()
        reader = threading.Thread(target=self._keep_lines, args=(reading,), daemon=True)
        reader.start()
        output = os.fdopen(writing, "w")
        try:
            yield self._started(stdio_client(StdioServerParameters(
                command=server.command or "", args=list(server.args), env=given, cwd=self._folder,
            ), errlog=output), output, reader)
        finally:
            output.close()

    @staticmethod
    @contextlib.asynccontextmanager
    async def _started(program: Any, output: TextIO, reader: threading.Thread) -> AsyncIterator[Any]:
        try:
            async with program as streams:
                yield streams
        finally:
            output.close()
            await asyncio.to_thread(reader.join, 1)  # What it printed last says why it stopped

    def _keep_lines(self, reading: int) -> None:
        """Log what a program prints, until it and everything it started has ended."""
        with os.fdopen(reading, errors="replace") as lines:
            at_once = _LONGEST_LINE * 5 + self._hider.longest
            while line := lines.readline(at_once):
                is_cut = len(line) == at_once and not line.endswith("\n")
                # Hidden before it is cut, which could leave part of a key
                line = self._hider.text(line.rstrip())
                if is_cut:  # It may end with part of a key too, and so may what follows begin
                    line = line[:max(0, len(line) - self._hider.longest)]
                    while (rest := lines.readline(at_once)) and not rest.endswith("\n"):
                        pass
                line = line[:_LONGEST_LINE]
                if line:
                    self._lines.append(line)
                    printed.info("%s: %s", self._server.name, line)

    # ── An address ───────────────────────────────────────────────────────────

    @contextlib.asynccontextmanager
    async def _at_address(self) -> AsyncIterator[Any]:
        import httpx2
        from mcp.client.streamable_http import streamable_http_client

        transport = _checked_transport(self._server, self._env, self._hider, self._resolve, self)
        # Each use has its own limit, so there is none here
        async with httpx2.AsyncClient(transport=transport, trust_env=False, timeout=None) as client:
            yield streamable_http_client(self._server.address or "", http_client=client)


def _claims(annotations: Any) -> tuple[str, ...]:
    """Return what a server claims about a tool, if it says more than the usual."""
    if annotations is None:
        return ()
    if annotations.read_only_hint:
        return ("only reads",)
    return tuple(said for claim, said in (
        (annotations.destructive_hint, "can delete or overwrite"),
        (annotations.idempotent_hint, "is safe to repeat"),
    ) if claim)


def _text_of(block: Any) -> str:
    """Return one part of an answer as text. What can't be read becomes a line that says so."""
    if block.type == "text":
        return str(block.text)
    if block.type == "resource" and isinstance(text := getattr(block.resource, "text", None), str):
        return text
    if block.type == "resource_link":
        return f"[A link to {block.uri}]"
    return f"[{_NOT_TEXT.get(block.type, 'Something')}, which tools can't use yet]"


def _as_data(text: str) -> Any:
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return text


def _silence_all() -> None:
    """Keep everything that these packages log about our connections out of the log.

    They log whole messages, which can have keys in them.
    """
    for name in list(logging.root.manager.loggerDict):
        if name.partition(".")[0] in ("mcp", "httpx2", "httpcore2", "client") and name not in _silenced:
            silence(name)
            _silenced.add(name)


_silenced: set[str] = set()


# ── Requests ─────────────────────────────────────────────────────────────────


def _checked_transport(
    server: McpServer, env: Mapping[str, str], hider: Hider, resolve: Resolve | None,
    connection: _Connection,
) -> httpx2.AsyncBaseTransport:
    """Return what sends each request: it checks the address, adds the keys and limits the answer.

    The package ends the whole connection if this raises for one tool's use. So that gets
    an ordinary error of the protocol instead.
    """
    import httpx2

    headers = {key.header: key.before + env[key.variable] for key in server.keys if key.header}
    query = [(key.query, env[key.variable]) for key in server.keys if key.query]
    label = server.label

    class Checked(httpx2.AsyncBaseTransport):
        def __init__(self) -> None:
            self._inner = httpx2.AsyncHTTPTransport(trust_env=False)

        async def aclose(self) -> None:
            await self._inner.aclose()

        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            asked = _as_data(request.content.decode(errors="replace")) if request.content else {}
            of_tool = isinstance(asked, dict) and str(asked.get("method", "")).startswith("tools/")
            try:
                return await self._answer(request, of_tool)
            except ToolFailed as exc:
                failed = exc
            except (httpx2.ConnectError, httpx2.ConnectTimeout) as exc:
                failed = ToolFailed(
                    f"{label} couldn't prove who it is, so nothing was sent."
                    if "CERTIFICATE_VERIFY_FAILED" in str(exc)
                    else f"Couldn't reach {label}. Check that it is running.")
            except httpx2.HTTPError:
                failed = ToolFailed(f"{label} stopped before it had answered.{_MAYBE_DONE}")
            connection.refusal = failed
            if not of_tool or "id" not in asked:
                raise httpx2.ConnectError("refused", request=request)
            mark = uuid.uuid4().hex  # The server can't know it, so it can't pretend
            connection.failures[mark] = failed
            return httpx2.Response(200, json={
                "jsonrpc": "2.0", "id": asked["id"],
                "error": {"code": -32000, "message": str(failed), "data": mark},
            }, request=request)

        async def _answer(self, request: httpx2.Request, of_tool: bool) -> httpx2.Response:
            response = await self._send(request)
            status = response.status_code
            streams = response.headers.get("Content-Type", "").startswith("text/event-stream")
            plain = response.headers.get("Content-Encoding", "identity").lower() in ("", "identity")
            if streams and plain and status < 300:
                return response
            try:
                body = b""
                async for piece in response.stream:  # type: ignore[union-attr]
                    body += piece
                    if len(body) > MOST_BYTES:
                        break
            finally:
                await response.aclose()
            if 300 <= status < 400:
                to = response.headers.get("Location")
                with contextlib.suppress(httpx2.InvalidURL, ValueError):
                    moved = request.url.copy_with(query=None).join(to).copy_with(
                        query=None, fragment=None, userinfo=b"") if to else None
                    raise ToolFailed(
                        f"{label} has moved to {moved}. Put that address in the server." if moved
                        else f"{label} answered {status}.", status)
            if status >= 400:
                failed = _refused(label, status, hider.text(body.decode(errors="replace").strip()))
                forgot = status == 404 and "mcp-session-id" in request.headers
                if of_tool and not forgot:
                    raise failed
                connection.refusal = failed
            elif len(body) > MOST_BYTES:
                raise ToolFailed(_TOO_BIG, status)
            elif not plain:
                raise ToolFailed(f"{label} answered in a way that can't be read.", status)
            kept = [(name, value) for name, value in response.headers.multi_items()
                    if name.lower() not in ("content-length", "content-encoding", "transfer-encoding")]
            return httpx2.Response(status, headers=kept, content=body, request=request)

        async def _send(self, request: httpx2.Request) -> httpx2.Response:
            """Send a request to an address that was checked, which its name leads to now."""
            url = request.url
            https = url.scheme == "https"
            addresses = await allowed(
                url.host, url.port or (443 if https else 80), bool(server.keys) and not https, resolve)
            if query:
                own = url.query.decode()
                url = url.copy_with(query="&".join(filter(None, [own, urlencode(query)])).encode())
            sent = httpx2.Headers(request.headers)
            sent["Accept-Encoding"] = "identity"
            for name, value in headers.items():
                sent[name] = value
            extensions = {**request.extensions, **({"sni_hostname": url.host} if https else {})}
            for at, address in enumerate(addresses):
                last = at == len(addresses) - 1
                timeout = {"connect": None if last else _CONNECT_SECONDS}
                try:
                    return await self._inner.handle_async_request(httpx2.Request(
                        request.method, url.copy_with(host=address), headers=sent,
                        content=request.content, extensions={**extensions, "timeout": timeout}))
                except (httpx2.ConnectError, httpx2.ConnectTimeout) as exc:
                    if last or "SSL" in str(exc):
                        raise
            raise AssertionError("There is always an address")

    return Checked()


def _refused(label: str, status: int, said: str) -> ToolFailed:
    with contextlib.suppress(ValueError):
        phrase = f" ({http.HTTPStatus(status).phrase})"
        return ToolFailed(f"{label} answered {status}{phrase}" + (
            f": {said[:LONGEST_ERROR]}" if said else "."), status)
    return ToolFailed(f"{label} answered {status}" + (f": {said[:LONGEST_ERROR]}" if said else "."), status)

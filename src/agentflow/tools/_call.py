"""Calling a web service for a tool.

A person chooses the service, and a model only fills in inputs. So everything here
keeps an input from changing where a request goes, and keeps keys out of every
text that leaves this file.
"""
from __future__ import annotations

import asyncio
import codecs
import contextlib
import copy
import functools
import html
import http
import ipaddress
import json
import logging
import re
import socket
import ssl
import time
import zlib
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, quote_plus, unquote, urlencode

import httpx

from agentflow.results import INPUTS, ResultError, check_values, form_of, joined
from agentflow.tools._take import TakeError, take
from agentflow.tools.web_service import WebTool, as_sent, key_problems, names_in

HIDDEN = "[hidden]"
MOST_BYTES = 1_000_000
MOST_CHARACTERS = 20_000  # That a model reads
LONGEST_ERROR = 2_000
_CONNECT_SECONDS = 5  # Before the next address is tried

# Cloud servers hand out their own passwords at these. Link-local ones are found by their kind
_NEVER = frozenset(map(ipaddress.ip_address, (
    "fd00:ec2::254", "fd20:ce::254", "100.100.100.200", "192.0.0.192", "168.63.129.16",
)))
_NEVER_NETWORKS = tuple(map(ipaddress.ip_network, ("0.0.0.0/8", "240.0.0.0/4")))
# What OrbStack calls this computer in a container, as host.docker.internal
_ORBSTACK = ipaddress.ip_network("0.250.250.254/32")
_PRIVATE = (_ORBSTACK, *map(ipaddress.ip_network, (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7",
)))
_WITH_V4_AT_THE_END = tuple(map(ipaddress.ip_network, ("64:ff9b::/96", "::/96")))
_6TO4 = ipaddress.ip_network("2002::/16")
_FILES = ("image/", "audio/", "video/", "font/", "application/pdf", "application/zip",
          "application/octet-stream")

Resolve = Callable[[str, int], Awaitable[list[str]]]


class ToolFailed(Exception):
    """A tool couldn't do what it was asked. The message never has a key in it."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status  # If the service answered


@dataclass(frozen=True)
class Called:
    """What happened when a tool was used. Keys are hidden in all of it."""

    status: int | None  # None if nothing answered
    seconds: float
    answer: Any  # From JSON, or else text
    text: str  # What the model reads, or why it failed
    failed: bool
    cut: int = 0  # How many characters the model isn't given


class WebServiceTool:
    """Calls one service, as one tool's file says."""

    def __init__(
        self, tool: WebTool, env: Mapping[str, str], resolve: Resolve | None = None
    ) -> None:
        self.tool = tool
        self._env = {key.variable: env.get(key.variable, "") for key in tool.keys}
        self._problems = key_problems(tool, env)
        self._resolve = resolve or _look_up
        self._forms = _forms(self._env.values())

    @property
    def definition(self) -> dict[str, Any]:
        """How it is described to a model."""
        return {
            "name": self.tool.name,
            "description": self.tool.about,
            "input_schema": form_of(self.tool.inputs, all_needed=False),
        }

    async def call(*args: Any, **values: Any) -> str:  # An input can be called "self"
        """Use the tool, and return what the model reads.

        Raises:
            ToolFailed: if it didn't work, for any reason.
        """
        self, = args
        called = await self.try_it(values)
        if called.failed:
            raise ToolFailed(called.text)
        return called.text

    async def try_it(self, values: Mapping[str, Any]) -> Called:
        """Use the tool, and return everything that happened. It doesn't raise."""
        began = time.monotonic()
        status, answer = None, None
        try:
            request, private_only = self._request(values)
            with _quiet():
                status, text = await self._answer(request, private_only)
            answer, text = self._read(text)
            shown, failed = self._for_model(answer, text), False
        except (ToolFailed, TakeError) as exc:
            shown, failed = self._hide(str(exc)), True
            status = status or getattr(exc, "status", None)
        cut = max(0, len(shown) - MOST_CHARACTERS)
        if cut:
            shown = f"{shown[:MOST_CHARACTERS]}\n\n[{cut:,} more characters aren't shown]"
        return Called(status, round(time.monotonic() - began, 3), answer, shown, failed, cut)

    # ── The request ──────────────────────────────────────────────────────────

    def _request(self, values: Mapping[str, Any]) -> tuple[httpx.Request, bool]:
        """Return the request, and whether it may only go to a private address."""
        tool = self.tool
        given = self._check(values)
        for _, message, fix in self._problems:
            raise ToolFailed(f"{message} {fix}")
        query = _pairs(tool.always.query) + [
            pair for name, each in tool.inputs.items() if each.to == "query"
            for pair in _pairs({each.sent_as: given.get(name)})
        ]
        headers = httpx.Headers({
            "User-Agent": f"AgentFlow/{_version()}", "Accept": "application/json, */*;q=0.9",
        })
        headers.update(tool.always.headers)
        for key in tool.keys:
            value = self._env[key.variable]
            if key.header:
                headers[key.header] = key.before + value
            else:
                query.append((key.query or "", value))
        content, kind = self._message(given)
        if kind and "Content-Type" not in headers:
            headers["Content-Type"] = kind
        headers["Accept-Encoding"] = "identity"
        url = httpx.URL(self._address(given))
        if query:
            url = url.copy_with(params=query)
        request = httpx.Request(tool.method, url, headers=headers, content=content)
        return request, bool(tool.keys) and url.scheme != "https"

    def _check(self, values: Mapping[str, Any]) -> dict[str, Any]:
        """Return the values that were given, as they should be."""
        inputs = self.tool.inputs
        if unknown := [name for name in values if name not in inputs]:
            takes = joined(inputs) if inputs else "none"
            raise ToolFailed(f"`{unknown[0]}` isn't one of its inputs. It takes {takes}.")
        try:
            checked = check_values(inputs, values, exact=False, words=INPUTS)
        except ResultError as exc:
            message = str(exc)
        else:
            return {name: value for name, value in checked.items() if value is not None}
        raise ToolFailed(message)

    def _address(self, given: Mapping[str, Any]) -> str:
        """Fill in an address. An input always stays one part of it, or a piece of one."""
        for name in names_in(self.tool.address):
            if as_sent(given[name]) == "":
                raise ToolFailed(f"`{name}` can't be empty in an address.")
        parts = self.tool.address.split("/")
        for at, part in enumerate(parts):
            if names := list(dict.fromkeys(names_in(part))):
                parts[at] = re.sub(
                    r"\{([^{}]*)\}", lambda found: quote(as_sent(given[found[1]]), safe=""), part)
                if unquote(parts[at]) in (".", ".."):  # These would change the address
                    which = joined([f"`{name}`" for name in names])
                    raise ToolFailed(f"{which} can't be '{unquote(parts[at])}' in an address.")
        return "/".join(parts)

    def _message(self, given: Mapping[str, Any]) -> tuple[bytes | None, str | None]:
        """Return the message to send, and its kind."""
        tool = self.tool
        inputs = {name: each for name, each in tool.inputs.items() if each.to == "body"}
        if not inputs and not tool.always.body:
            return None, None
        if tool.send == "form":
            pairs = _pairs(tool.always.body)
            for name, each in inputs.items():
                pairs += _pairs({each.sent_as: given.get(name)})
            return urlencode(pairs).encode(), "application/x-www-form-urlencoded"
        body = copy.deepcopy(tool.always.body)
        for name, each in inputs.items():
            if name in given:
                *outer, last = each.sent_as.split(".")
                holder = body
                for part in outer:
                    holder = holder.setdefault(part, {})
                holder[last] = _without_gaps(given[name])
        return json.dumps(body, ensure_ascii=False, default=str).encode(), "application/json"

    # ── The answer ───────────────────────────────────────────────────────────

    async def _answer(self, request: httpx.Request, private_only: bool) -> tuple[int, str]:
        """Send a request, and return the status and the text of a good answer."""
        tool, began = self.tool, False
        try:
            async with asyncio.timeout(tool.seconds):
                addresses = await self._allowed(request.url, private_only)
                async with httpx.AsyncHTTPTransport(
                    verify=_certificates() if request.url.scheme == "https" else False
                ) as transport:
                    response = await self._connect(transport, request, addresses)
                    began = True
                    try:
                        return response.status_code, await self._text(response, request.url)
                    finally:
                        await response.aclose()
        except ToolFailed:
            raise
        except TimeoutError:
            wait = f"{tool.seconds:g} second{'' if tool.seconds == 1 else 's'}"
            problem = f"{tool.service} took longer than {wait}.{self._maybe_done()}"
        except Exception as exc:  # Their messages can have an address in them, with its key
            problem = self._in_words(exc, began)
        raise ToolFailed(problem)

    async def _allowed(self, url: httpx.URL, private_only: bool) -> list[str]:
        """Return the addresses a name leads to, if all of them may be called."""
        port = url.port or (443 if url.scheme == "https" else 80)
        try:
            found = await self._resolve(url.host, port)
        except (OSError, UnicodeError, OverflowError):
            found = []
        if not found:
            raise ToolFailed(f"Couldn't find {url.host}. Check the address.") from None
        if not all(map(may_be_called, found)):
            raise ToolFailed(f"{url.host} leads to an address that tools may not call.")
        if private_only and not all(map(is_private, found)):
            raise ToolFailed(
                f"{url.host} isn't on this computer or a private network, so a key is only sent to "
                "it over https. Start the address with https://."
            )
        return list(dict.fromkeys(found))

    async def _connect(
        self, transport: httpx.AsyncHTTPTransport, request: httpx.Request, addresses: list[str]
    ) -> httpx.Response:
        """Send a request to the first address that connects.

        A failed connection is the only reason to try another, as nothing was sent yet.
        """
        url = request.url
        extensions: dict[str, Any] = {}
        if url.scheme == "https":
            extensions["sni_hostname"] = url.host
        for at, address in enumerate(addresses):
            last = at == len(addresses) - 1
            extensions["timeout"] = {"connect": None if last else _CONNECT_SECONDS}
            to_address = httpx.Request(
                request.method, url.copy_with(host=address), headers=request.headers,
                content=request.content, extensions=extensions,
            )
            try:
                return await transport.handle_async_request(to_address)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                if last or _is_about_security(exc):
                    raise
        raise AssertionError("There is always an address")

    async def _text(self, response: httpx.Response, url: httpx.URL) -> str:
        """Return the text of an answer, or raise if it isn't a good one."""
        status, service = response.status_code, self.tool.service
        good = 200 <= status < 300
        if 300 <= status < 400 and (to := response.headers.get("Location")):
            try:
                moved = url.join(to).copy_with(query=None, fragment=None, userinfo=b"")
            except (httpx.InvalidURL, ValueError):
                raise ToolFailed(f"{service} has moved, and didn't say where.", status) from None
            raise ToolFailed(f"It has moved to {moved}. Put that address in the tool.", status)
        body = await _read_body(response, good)
        text = None if body is None else _decoded(response, body)
        if good:
            if text is None:
                raise ToolFailed(f"{service} answered with a file, which tools can't use yet.", status)
            return text
        with contextlib.suppress(ValueError):
            service = f"{service} answered {status} ({http.HTTPStatus(status).phrase})"
        if service == self.tool.service:
            service = f"{service} answered {status}"
        said = self._hide((text or "").strip())[:LONGEST_ERROR]
        raise ToolFailed(f"{service}: {said}" if said else f"{service}.", status)

    def _in_words(self, exc: Exception, began: bool) -> str:
        service = self.tool.service
        if _is_about_security(exc):
            if "CERTIFICATE_VERIFY_FAILED" in str(exc):
                return f"The service couldn't prove that it is {service}, so nothing was sent."
            return f"Couldn't connect securely to {service}, so nothing was sent."
        if not began and isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
            return f"Couldn't reach {service}. Check that it is running."
        return f"{service} stopped before it had answered.{self._maybe_done()}"

    def _maybe_done(self) -> str:
        return "" if self.tool.method == "GET" else " What was asked may have been done."

    def _read(self, text: str) -> tuple[Any, str]:
        """Return an answer as it is and as text, with keys hidden in both."""
        try:
            answer = json.loads(text)
        except (ValueError, RecursionError):
            hidden = self._hide(text)
            return hidden, hidden
        hidden = self._hide_in(answer)
        # A key can be written in JSON with codes that only reading it finds
        return hidden, self._hide(text) if hidden == answer else json.dumps(hidden, ensure_ascii=False)

    def _for_model(self, answer: Any, text: str) -> str:
        what = self.tool.take
        if what is None:
            return text if text.strip() else "It worked. The service sent nothing back."
        if not text.strip():
            raise ToolFailed("The service sent nothing back, so nothing can be taken from it.")
        if isinstance(answer, str) and answer == text:
            raise ToolFailed("The answer isn't JSON, so nothing can be taken from it.")
        return take(what, answer)

    # ── Keys ─────────────────────────────────────────────────────────────────

    def _hide(self, text: str) -> str:
        return self._forms.sub(HIDDEN, text) if self._forms else text

    def _hide_in(self, value: Any) -> Any:
        if isinstance(value, str):
            return self._hide(value)
        if isinstance(value, list):
            return [self._hide_in(item) for item in value]
        if isinstance(value, dict):
            return {self._hide(name): self._hide_in(item) for name, item in value.items()}
        if isinstance(value, (int, float)) and not isinstance(value, bool) and (
            self._hide(str(value)) != str(value)
        ):
            return HIDDEN
        return value


def _forms(values: Any) -> re.Pattern[str] | None:
    """Return a pattern for keys in every way that a service might repeat them."""
    forms: set[str] = set()
    for value in filter(None, values):
        escaped = {value, json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1]}
        escaped |= {form.replace("/", "\\/") for form in escaped}
        escaped |= {json.dumps(form)[1:-1] for form in escaped}
        forms |= escaped | {
            quote(value, safe=""), quote(value), quote_plus(value), html.escape(value),
            html.escape(value, quote=False),
        }
    if not forms:
        return None
    # Longest first, as one may be inside another. Codes such as %2F can also be written small
    longest = sorted(forms, key=len, reverse=True)
    return re.compile("|".join([
        *(re.sub(r"%[0-9A-F]{2}", lambda found: f"(?i:{found[0]})", re.escape(form))
          for form in longest),
        *("".join(map(_in_any_code, value)) for value in sorted(filter(None, values), key=len, reverse=True)),
    ]))


def _in_any_code(char: str) -> str:
    """Return a pattern for one character of a key, as some services write only a few in codes."""
    # At most 4, or a long run of backslashes would take very long to search
    units = char.encode("utf-16-be").hex()
    json_code = "".join(rf"\\{{1,4}}u{units[at:at + 4]}" for at in range(0, len(units), 4))
    percent = "".join(f"%{byte:02x}" for byte in char.encode())
    return (rf"(?:\\{{0,4}}{re.escape(char)}|(?i:{json_code}|&#0*{ord(char)};|&#x0*{ord(char):x};|{percent})"
            rf"|{re.escape(html.escape(char))})")


# ── Addresses ────────────────────────────────────────────────────────────────


def may_be_called(address: str) -> bool:
    """Whether tools may call an address, whichever way it is written."""
    return not any(
        ip in _NEVER or ip.is_link_local or ip.is_multicast or ip.is_unspecified
        or (ip not in _ORBSTACK and any(
            ip in network for network in _NEVER_NETWORKS if network.version == ip.version
        ))
        for ip in _all_forms(address)
    )


def is_private(address: str) -> bool:
    """Whether an address is this computer, or on a private network."""
    ip = _all_forms(address)[-1]
    return any(ip in network for network in _PRIVATE if network.version == ip.version)


def _all_forms(address: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """Return an address, and the older kind of address that is inside it, if there is one."""
    ip = ipaddress.ip_address(address.partition("%")[0])
    if isinstance(ip, ipaddress.IPv4Address) or ip.is_loopback or ip.is_unspecified:
        return [ip]
    if ip.ipv4_mapped:
        return [ip, ip.ipv4_mapped]
    if any(ip in network for network in _WITH_V4_AT_THE_END):
        return [ip, ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)]
    if ip in _6TO4:
        return [ip, ipaddress.IPv4Address(int(ip) >> 80 & 0xFFFFFFFF)]
    return [ip]


async def _look_up(name: str, port: int) -> list[str]:
    found = await asyncio.get_running_loop().getaddrinfo(name, port, type=socket.SOCK_STREAM)
    return [str(each[4][0]) for each in found]


@functools.lru_cache(maxsize=1)
def _certificates() -> ssl.SSLContext:
    return httpx.create_ssl_context()


def _is_about_security(exc: BaseException | None) -> bool:
    while exc is not None:
        if isinstance(exc, ssl.SSLError):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


# ── Reading and writing ──────────────────────────────────────────────────────


async def _read_body(response: httpx.Response, good: bool) -> bytes | None:
    """Return what was sent, or None if it is packed in a way that can't be read."""
    packed = response.headers.get("Content-Encoding", "identity").strip().lower()
    length = response.headers.get("Content-Length", "")
    too_big = length.isdecimal() and int(length) > MOST_BYTES
    body = b""
    if not (too_big and good):
        async for piece in response.aiter_raw():
            body += piece
            too_big = len(body) > MOST_BYTES
            if too_big:
                break
    if packed in ("gzip", "x-gzip", "deflate") and not too_big:
        unpacking = zlib.decompressobj(zlib.MAX_WBITS | 32)
        try:
            body = unpacking.decompress(body, MOST_BYTES + 1)
        except zlib.error:
            return None
        too_big = len(body) > MOST_BYTES
    elif packed not in ("", "identity", "gzip", "x-gzip", "deflate"):
        return None
    if too_big and good:
        raise ToolFailed("The answer is over 1 MB.", response.status_code)
    return body[:MOST_BYTES]


def _decoded(response: httpx.Response, body: bytes) -> str | None:
    """Return the text in an answer, or None if it is a file."""
    kind = response.headers.get("Content-Type", "").lower()
    if body and (kind.startswith(_FILES) or b"\0" in body[:1000] and "utf-16" not in kind):
        return None
    named = response.charset_encoding
    try:
        if named and codecs.lookup(named).name not in ("utf-8", "ascii"):
            return body.decode(named, errors="replace")
    except (LookupError, ValueError):
        pass  # A name that nobody knows
    try:
        return body.decode("utf-8-sig")
    except UnicodeDecodeError:
        return body.decode("cp1252", errors="replace")


def _pairs(values: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Return values as a form has them. A list has its name again for each item."""
    return [
        (name, as_sent(item)) for name, value in values.items() if value is not None
        for item in (value if isinstance(value, list) else [value])
    ]


def _without_gaps(value: Any) -> Any:
    """Leave out what was left out of a list's items."""
    if not isinstance(value, list):
        return value
    return [
        {name: part for name, part in item.items() if part is not None}
        if isinstance(item, dict) else item
        for item in value
    ]


def _version() -> str:
    import agentflow  # Not at the top, because it imports this

    return agentflow.__version__


# ── Logs ─────────────────────────────────────────────────────────────────────

_calling: ContextVar[bool] = ContextVar("calling", default=False)


def _not_ours(record: logging.LogRecord) -> bool:
    return not _calling.get()


for _name in ("httpcore.connection", "httpcore.http11", "httpcore.http2", "httpcore.proxy"):
    logging.getLogger(_name).addFilter(_not_ours)


@contextlib.contextmanager
def _quiet() -> Iterator[None]:
    """Keep what is sent and received out of the log, where keys would be written."""
    token = _calling.set(True)
    try:
        yield
    finally:
        _calling.reset(token)

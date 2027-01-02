"""What everything that calls a service for a tool has in common.

Which addresses may be called, how keys are kept out of every text, and how much of
an answer is read.
"""
from __future__ import annotations

import asyncio
import contextlib
import html
import ipaddress
import json
import logging
import re
import socket
from collections.abc import Awaitable, Callable, Iterable, Iterator
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, quote_plus

HIDDEN = "[hidden]"
MOST_BYTES = 1_000_000
MOST_CHARACTERS = 20_000  # That a model reads
LONGEST_ERROR = 2_000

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


def cut(text: str) -> tuple[str, int]:
    """Return as much as a model reads, and how many characters were left out."""
    left_out = max(0, len(text) - MOST_CHARACTERS)
    if left_out:
        text = f"{text[:MOST_CHARACTERS]}\n\n[{left_out:,} more characters aren't shown]"
    return text, left_out


# ── Keys ─────────────────────────────────────────────────────────────────────


class Hider:
    """Hides keys in what a service says."""

    def __init__(self, values: Iterable[str]) -> None:
        values = list(values)
        self._forms = _forms(values)
        # Written in codes, a character takes up to about 20
        self.longest = 20 * max(map(len, values), default=0)

    def text(self, text: str) -> str:
        return self._forms.sub(HIDDEN, text) if self._forms else text

    def within(self, value: Any) -> Any:
        """Hide keys everywhere in an answer."""
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, list):
            return [self.within(item) for item in value]
        if isinstance(value, dict):
            return {self.text(name): self.within(item) for name, item in value.items()}
        if isinstance(value, (int, float)) and not isinstance(value, bool) and (
            self.text(str(value)) != str(value)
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


async def allowed(
    host: str, port: int, private_only: bool, resolve: Resolve | None = None
) -> list[str]:
    """Return the addresses a name leads to, if all of them may be called.

    Raises:
        ToolFailed: if it leads nowhere, or somewhere that tools may not call.
    """
    try:
        found = await (resolve or _look_up)(host, port)
    except (OSError, UnicodeError, OverflowError):
        found = []
    if not found:
        raise ToolFailed(f"Couldn't find {host}. Check the address.") from None
    if not all(map(may_be_called, found)):
        raise ToolFailed(f"{host} leads to an address that tools may not call.")
    if private_only and not all(map(is_private, found)):
        raise ToolFailed(
            f"{host} isn't on this computer or a private network, so a key is only sent to "
            "it over https. Start the address with https://."
        )
    return list(dict.fromkeys(found))


# ── Logs ─────────────────────────────────────────────────────────────────────

_calling: ContextVar[bool] = ContextVar("calling", default=False)


def _not_ours(record: logging.LogRecord) -> bool:
    return not _calling.get()


def silence(*loggers: str) -> None:
    """Keep these out of the log while ``quiet()`` is on."""
    for name in loggers:
        logging.getLogger(name).addFilter(_not_ours)


silence("httpcore.connection", "httpcore.http11", "httpcore.http2", "httpcore.proxy")


@contextlib.contextmanager
def quiet() -> Iterator[None]:
    """Keep what is sent and received out of the log, where keys would be written."""
    token = _calling.set(True)
    try:
        yield
    finally:
        _calling.reset(token)

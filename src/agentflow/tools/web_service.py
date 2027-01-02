"""A web service tool's file: what each setting means, and what is wrong with it.

Nothing here calls a service. See ``_call.py`` for that.
"""
from __future__ import annotations

import difflib
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx
from pydantic import ValidationError

from agentflow.results import INPUTS, Mistakes, Result, joined, name_problem, read_results

Method = Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
Place = Literal["address", "query", "body"]

METHODS: tuple[Method, ...] = ("GET", "POST", "PUT", "PATCH", "DELETE")
PLACES: tuple[Place, ...] = ("address", "query", "body")
TOOL_SETTINGS = (
    "name", "label", "method", "address", "inputs", "always", "keys", "take", "send", "approval",
    "seconds",
)
WHOLE_ANSWER = "."
SHORTEST_KEY = 8  # Hiding a shorter one would blank out ordinary text
LONGEST_WAIT = 300

_IN_ADDRESS = re.compile(r"\{([^{}]*)\}")
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")
_HEADER = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+")
# Kept the same as web/src/address.ts. What a name ends with, and what comes before "key"
_KEY_ENDS = (
    "authorization", "apikey", "accesskey", "token", "secret", "password", "signature", "cookie",
    "credential", "credentials",
)
_KEY_WORDS = {"auth", "pwd", "sig"}
_BEFORE_KEY = {"api", "access", "app", "auth", "private", "secret", "subscription"}
_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
KEY_STARTS = re.compile(
    r"(?<![A-Za-z0-9])((sk-|sk_|ghp_|gho_|github_pat_|glpat-|hf_|xox[a-z]-|AKIA|AIza|eyJ)\S{8,}"
    r"|(bot)?\d{6,}:[\w-]{30,})"
)
_RANDOM = re.compile(r"(?=[\w+=]{0,60}[A-Za-z])(?=(?:[A-Za-z_+=]{0,60}\d){3})[A-Za-z0-9_+=]{20,}")
_OUR_HEADERS = {
    "host", "content-length", "transfer-encoding", "connection", "accept-encoding", "upgrade",
    "expect", "te",
}
LOOKS_LIKE_A_KEY = ("This looks like a key.", "Put it in .env, and its variable's name under keys.")
NOTHING_SAID = "Nothing says what this tool does."  # Where its text should be
KEY_IN_TEXT = "What this tool does has something that looks like a key in it."
NOT_TEXT = ("This isn't text.", "Put quotes around it.")
REQUIRED = ("This setting is required.", "Add it.")
_LINE_BREAK = ("This has a line break in it.", "Remove it.")

_At = tuple[str, ...]


class Input(Result):
    """Something a tool needs, and where it goes in the request."""

    to: Place
    sent_as: str  # Its name at the service


@dataclass(frozen=True)
class Always:
    """What is sent each time."""

    query: dict[str, Any] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)
    body: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Key:
    """A key's variable, and where its value goes: in a header, or after the ``?``."""

    variable: str
    header: str | None = None
    query: str | None = None
    before: str = ""


@dataclass(frozen=True)
class Taken:
    """Where one named part is in an answer."""

    source: str
    each: dict[str, str] | None = None  # The parts of each item of a list, and where they are


@dataclass(frozen=True)
class WebTool:
    """A web service tool, as its file describes it."""

    name: str
    label: str
    method: Method
    address: str
    about: str
    inputs: dict[str, Input] = field(default_factory=dict)
    always: Always = field(default_factory=Always)
    keys: tuple[Key, ...] = ()
    take: str | dict[str, Taken] | None = None  # None for the whole answer
    send: Literal["json", "form"] = "json"
    approval: bool = True
    seconds: float = 30

    @property
    def service(self) -> str:
        """The service's part of the address, as a browser would ask for it."""
        return httpx.URL(split_address(self.address)[0]).netloc.decode()

    @property
    def calls(self) -> str:
        """What a person is told that it calls."""
        start, rest = split_address(self.address)
        return f"{self.method} {httpx.URL(start).scheme}://{self.service}{rest}"


def read_tool(name: str, settings: Mapping[str, Any], about: str) -> WebTool:
    """Read a tool's settings.

    Args:
        name: What it's called if the settings don't say.
        about: The text below the settings.

    Raises:
        ValidationError: with every mistake, and where it is.
    """
    reader = _Reader(settings)
    tool = reader.read(name, about)
    if tool is None:
        raise ValidationError.from_exception_data("tool", reader.mistakes.found)
    return tool


def names_in(address: str) -> list[str]:
    """Return the names of the inputs in an address."""
    return _IN_ADDRESS.findall(address)


def looks_like_a_key(name: str, value: Any) -> bool:
    """Whether something that is always sent is probably a key."""
    text = str(value)
    words = [word.lower() for word in _WORDS.findall(name)] or [""]
    if words[-1].endswith(_KEY_ENDS) or words[-1] in _KEY_WORDS or KEY_STARTS.search(text):
        return True
    if words[-1] == "key" and _BEFORE_KEY.intersection(words[:-1]):
        return True
    if words in (["key"], ["appid"]):
        return len(text) >= 16 and " " not in text
    return "key" in words and bool(_RANDOM.search(text))


def key_problems(tool: WebTool, env: Mapping[str, str]) -> list[tuple[str, str, str]]:
    """Say which keys can't be used: the setting, what is wrong, and what to do."""
    found = []
    for index, key in enumerate(tool.keys):
        if problem := key_problem(key, env.get(key.variable)):
            found.append((f"keys.{index}.variable", *problem))
    return found


def key_problem(key: Key, value: str | None) -> tuple[str, str] | None:
    """Say why a key can't be used, without its value."""
    name, change = key.variable, "Correct it in .env, then restart."
    if not value:
        return f"{name} isn't set.", "Add it to .env, then restart."
    if value != value.strip():
        return f"{name} has a space or line break at its start or end.", change
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        return f"{name} has a line break in it.", change
    if len(value) < SHORTEST_KEY:
        return f"{name} is too short to hide safely.", (
            f"A key needs at least {SHORTEST_KEY} characters."
        )
    if key.header and not value.isascii():
        return f"{name} has accents or symbols that can't be sent in a header.", change
    return None


# ── Reading ──────────────────────────────────────────────────────────────────


class FileReader:
    """Reads what the files of servers and of both kinds of tool have in common.

    It gathers what is wrong, so that everything can be said at once.
    """

    def __init__(self, settings: Mapping[str, Any]) -> None:
        self.settings = settings
        self.mistakes = Mistakes(INPUTS)

    def add(self, place: _At, problem: tuple[str, str]) -> None:
        self.mistakes.add(place, *problem)

    def naming(self, name: str) -> tuple[str, str]:
        """Return the name and the label."""
        name = self.name(self.settings.get("name") or name)
        return name, self.text("label", self.settings.get("label")) or readable_name(name)

    def approval(self) -> bool:
        approval = self.settings.get("approval", True)
        if not isinstance(approval, bool):
            self.add(("approval",), (
                "This has to be true or false.", "Without it, the tool asks before each use."))
            return True
        return approval

    def seconds(self) -> float:
        seconds = self.settings.get("seconds", 30)
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not (
            1 <= seconds <= LONGEST_WAIT
        ):
            self.add(("seconds",), (
                f"This has to be a number from 1 to {LONGEST_WAIT}.", "Change it."))
            return 30
        return seconds

    def check_about(self, about: str) -> None:
        if not about.strip():
            self.add((), (NOTHING_SAID, "Write it below the settings. The model reads it."))

    def check_written(self, *settings: str) -> None:
        """Find keys in what people write in these settings."""
        for setting in settings:
            for place, value in _texts(self.settings.get(setting), (setting,)):
                if isinstance(value, str) and KEY_STARTS.search(value):
                    self.add(place, LOOKS_LIKE_A_KEY)

    def check_names(self, given: Mapping[Any, Any], known: tuple[str, ...], place: _At) -> None:
        for name in map(str, given):
            if name not in known:
                match = difflib.get_close_matches(name.lower(), known, n=1, cutoff=0.6)
                self.add((*place, name), (
                    f"There is no setting '{name}'.",
                    f"Did you mean '{match[0]}'?" if match else f"Use {joined(known)}.",
                ))

    def text(self, place: str, value: Any) -> str:
        if value is None or isinstance(value, str):
            return (value or "").strip()
        self.add((place,), NOT_TEXT)
        return ""

    def name(self, name: Any) -> str:
        if not isinstance(name, str):
            self.add(("name",), NOT_TEXT)
            return ""
        if problem := name_problem(name, of_part=True):
            self.add(("name",), problem)
        return name

    def check_header(self, place: _At, name: str, value: Any) -> None:
        text = as_sent(value)
        if not _HEADER.fullmatch(name):
            self.add(place, ("This can't be a header's name.", "Use letters, numbers and '-'."))
        elif name.lower() in _OUR_HEADERS:
            self.add(place, ("This header is set by AgentFlow.", "Remove it."))
        elif re.search(r"[\x00-\x08\x0a-\x1f\x7f]", text):
            self.add(place, _LINE_BREAK)
        elif not text.isascii():
            self.add(place, ("A header can't have accents or symbols.", "Use plain letters."))

    # ── Keys ─────────────────────────────────────────────────────────────────

    def keys(self) -> list[Key]:
        given = self.settings.get("keys") or []
        if not isinstance(given, list):
            self.add(("keys",), ("This isn't a list.", "Start each key with '- '."))
            return []
        return [key for at, each in enumerate(given) if (key := self.key(("keys", str(at)), each))]

    def key(self, place: _At, given: Any) -> Key | None:
        if not isinstance(given, Mapping):
            self.add(place, ("This can't be read.", "Write its variable, and a header or query."))
            return None
        before = len(self.mistakes.found)
        self.check_names(given, ("variable", "header", "query", "before"), place)
        variable = given.get("variable")
        if variable is None:
            self.add((*place, "variable"), REQUIRED)
        elif not is_variable(variable):
            self.add((*place, "variable"), (
                "It must be a variable's name, such as WEATHER_API_KEY, not the key itself.",
                "Change it."))
        header, query, text = given.get("header"), given.get("query"), given.get("before") or ""
        if bool(header) == bool(query):
            self.add(place, ("Say where the key goes.", "Add header or query, and not both."))
        elif not isinstance(header or query, str):
            self.add((*place, "header" if header else "query"), NOT_TEXT)
        elif header:
            self.check_header((*place, "header"), header, "")
        if not isinstance(text, str):
            self.add((*place, "before"), NOT_TEXT)
        elif text and query:
            self.add((*place, "before"), ("Only a header can have text before the key.", "Remove it."))
        elif looks_like_a_key("before", text) or _RANDOM.search(text):
            self.add((*place, "before"), LOOKS_LIKE_A_KEY)
        elif text and not text.isascii() or not text.isprintable():
            self.add((*place, "before"), ("A header can't have accents or symbols.",
                                          "Use plain letters."))
        if len(self.mistakes.found) > before:
            return None
        return Key(variable, header or None, query or None, text)

    # ── What is taken from an answer ─────────────────────────────────────────

    def take(self) -> str | dict[str, Taken] | None:
        given = self.settings.get("take")
        if given is None:
            return None
        if isinstance(given, str):
            return self.source(("take",), given)
        if not isinstance(given, Mapping) or not given:
            self.add(("take",), _NO_PLACE)
            return None
        found = {}
        for name, each in given.items():
            place = ("take", str(name))
            self.check_part(name, place)
            if isinstance(each, Mapping):
                self.check_names(each, ("from", "each"), place)
                if each.get("from") is None:
                    self.add((*place, "from"), REQUIRED)
                    continue
                source = self.source((*place, "from"), each["from"])
                found[str(name)] = Taken(source, self.each((*place, "each"), each.get("each")))
            else:
                found[str(name)] = Taken(self.source(place, each))
        return found

    def each(self, place: _At, given: Any) -> dict[str, str] | None:
        if given is None:
            return None
        if not isinstance(given, Mapping) or not given:
            self.add(place, ("This can't be read.", "Write each part's name, and where it is."))
            return None
        for name in given:
            self.check_part(name, (*place, str(name)))
        return {str(name): self.source((*place, str(name)), at) for name, at in given.items()}

    def check_part(self, name: Any, place: _At) -> None:
        if not isinstance(name, str):
            self.add(place, ("This name isn't read as text.", "Put quotes around it."))
        elif problem := name_problem(name, of_part=True):
            self.add(place, problem)

    def source(self, place: _At, given: Any) -> str:
        if isinstance(given, str) and (given == WHOLE_ANSWER or all(given.split("."))):
            return given
        self.add(place, _NO_PLACE)
        return ""


class _Reader(FileReader):
    """Reads the settings of one web service tool."""

    def read(self, name: str, about: str) -> WebTool | None:
        self.check_names(self.settings, TOOL_SETTINGS, ())
        name, label = self.naming(name)
        method, send = self.method(), self.send()
        address = self.address()
        inputs = self.inputs(address, method, send)
        always = self.always(method, send)
        keys = self.keys()
        take = self.take()
        approval, seconds = self.approval(), self.seconds()
        self.check_about(about)
        self.check_sent_once(inputs, always, keys, send)
        self.check_texts(about)
        if self.mistakes.found:
            return None
        return WebTool(
            name=name, label=label, method=method, address=address, about=about.strip(),
            inputs=inputs, always=always, keys=tuple(keys), take=take, send=send,
            approval=approval, seconds=seconds,
        )

    def check_texts(self, about: str) -> None:
        """Find keys in what people write about a tool."""
        if KEY_STARTS.search(about):
            self.add((), (KEY_IN_TEXT, LOOKS_LIKE_A_KEY[1]))
        self.check_written("label", "inputs", "take")

    def method(self) -> Any:
        given = self.settings.get("method", "GET")
        method = str(given).upper()
        if method not in METHODS:
            self.add(("method",), (f"There is no method '{given}'.", f"Use {joined(METHODS, 'or')}."))
            return None
        return method

    def send(self) -> Any:
        send = self.settings.get("send", "json")
        if send not in ("json", "form"):
            self.add(("send",), ("A message can't be sent this way.", "Use json or form."))
            return "json"
        return send

    def address(self) -> str:
        """Return the address, or nothing if it can't be used."""
        before = len(self.mistakes.found)
        if self.settings.get("address") is None:
            self.add(("address",), REQUIRED)
            return ""
        address = self.text("address", self.settings["address"])
        if problem := _address_problem(address) if address else NO_ADDRESS:
            if len(self.mistakes.found) == before:
                self.add(("address",), problem)
        return address if len(self.mistakes.found) == before else ""

    # ── Inputs ───────────────────────────────────────────────────────────────

    def inputs(self, address: str, method: Any, send: str) -> dict[str, Input]:
        given = self.settings.get("inputs")
        try:
            read = read_results(given, INPUTS)
        except ValidationError as exc:
            for error in exc.errors():
                self.add(("inputs", *map(str, error["loc"])),
                         (error["ctx"]["message"], error["ctx"]["fix"]))
            return {}
        in_address = names_in(address)
        for name in dict.fromkeys(in_address):
            if name not in read:
                self.add(("address",), (
                    f"`{{{name}}}` isn't one of its inputs.", "Add it to inputs, or correct the name."))
        found = {}
        for name, result in read.items():
            own = given[name] if isinstance(given[name], Mapping) else {}
            to, sent_as = self.goes(name, own, name in in_address, address, method)
            found[name] = Input(**result.model_dump(), to=to, sent_as=sent_as)
            self.check_fits(found[name], ("inputs", name), send)
        return found

    def goes(
        self, name: str, own: Mapping[str, Any], in_address: bool, address: str, method: Any
    ) -> tuple[Any, str]:
        """Return where an input goes, and its name there."""
        place = ("inputs", name)
        to, sent_as = own.get("to"), own.get("as")
        if sent_as is not None and (not isinstance(sent_as, str) or not sent_as.strip()):
            self.add((*place, "as"), NOT_TEXT)
            sent_as = None
        if in_address:
            if to not in (None, "address"):
                self.add((*place, "to"), (
                    f"`{{{name}}}` is in the address, so it goes there.",
                    "Remove this, or take it out of the address."))
            if sent_as is not None and sent_as != name:
                self.add((*place, "as"), ("The address says where this goes.", "Remove this."))
            return "address", name
        has_message = method in ("POST", "PUT", "PATCH")
        if to is None:
            to = "body" if has_message else "query"
        elif to not in PLACES:
            self.add((*place, "to"), ("An input can't go there.", f"Use {joined(PLACES, 'or')}."))
            to = "query"
        elif to == "address" and address:
            self.add((*place, "to"), (f"`{{{name}}}` isn't in the address.",
                                      "Add it there, or use query."))
        elif to == "body" and not has_message and method:
            self.add((*place, "to"), _no_message(method))
        if to == "body" and sent_as and "" in sent_as.split("."):
            self.add((*place, "as"), ("This isn't a place in a message.", "Write it like filter.city."))
        return to, sent_as or name

    def check_fits(self, each: Input, place: _At, send: str) -> None:
        if each.to == "address":
            if each.kind == "list":
                self.add(place, ("A list can't go in the address.", "Put it after the ?."))
            elif each.optional:
                self.add(place, ("Something in the address can't be left out.",
                                 "Remove optional, or put it after the ?."))
        elif each.each and (each.to == "query" or send == "form"):
            self.add(place, ("Each item has several parts, which only fit in a message sent as JSON.",
                             "Send it in the body, or make each item text."))

    # ── What is always sent ──────────────────────────────────────────────────

    def always(self, method: Any, send: str) -> Always:
        given = self.settings.get("always") or {}
        if not isinstance(given, Mapping):
            self.add(("always",), ("This can't be read.", "Write query, headers or body below it."))
            return Always()
        self.check_names(given, ("query", "headers", "body"), ("always",))
        query = self.sent(given, "query", "Put it in always.body.")
        headers = self.sent(given, "headers", "Write one text.")
        body = self.sent(
            given, "body", "Remove send: form, or write it without them." if send == "form" else None)
        for name, value in headers.items():
            if _RANDOM.search(as_sent(value)):
                self.add(("always", "headers", name), LOOKS_LIKE_A_KEY)
            self.check_header(("always", "headers", name), name, value)
        if body and method in ("GET", "DELETE"):
            self.add(("always", "body"), _no_message(method))
        return Always(query, {name: as_sent(value) for name, value in headers.items()}, body)

    def sent(self, given: Mapping[str, Any], where: str, flat: str | None) -> dict[str, Any]:
        """Read what goes to one place. ``flat`` says what to do about settings inside settings."""
        values = given.get(where) or {}
        if not isinstance(values, Mapping):
            self.add(("always", where), ("This can't be read.", "Write each name and its value."))
            return {}
        return {
            str(name): value for name, value in values.items()
            if self.can_send(name, value, ("always", where), flat)
        }

    def can_send(self, name: Any, value: Any, inside: _At, flat: str | None) -> bool:
        place = (*inside, str(name))
        if not isinstance(name, str):
            self.add(place, ("This name isn't read as text.", "Put quotes around it."))
        elif isinstance(value, Mapping):
            if flat:
                self.add(place, (
                    "Settings inside settings only fit in a message sent as JSON.", flat))
                return False
            return all([self.can_send(each, inner, place, flat) for each, inner in value.items()])
        elif isinstance(value, list) and flat is None:
            return all([self.can_send(str(at), item, place, flat) for at, item in enumerate(value)])
        elif looks_like_a_key(name, value):
            self.add(place, LOOKS_LIKE_A_KEY)
        elif isinstance(value, list) and inside[-1] != "headers" and all(map(_is_simple, value)):
            return True
        elif value is None and flat is not None:
            self.add(place, ("This has no value.", "Add one, or remove it."))
        elif value is not None and not _is_simple(value):
            self.add(place, NOT_TEXT)
        else:
            return True
        return False

    # ── All of it together ───────────────────────────────────────────────────

    def check_sent_once(
        self, inputs: Mapping[str, Input], always: Always, keys: list[Key], send: str
    ) -> None:
        """Find two things that would be sent under one name."""
        sent: dict[str, dict[_At, str]] = {"query": {}, "body": {}}
        for name in always.query:
            sent["query"][(name,)] = "always.query"
        for path in _paths(always.body):
            sent["body"][path] = "always.body"
        for name, each in inputs.items():
            if each.to == "address":
                continue
            nests = each.to == "body" and send == "json"
            path = tuple(each.sent_as.split(".")) if nests else (each.sent_as,)
            for other, whose in sent[each.to].items():
                shared = min(len(path), len(other))
                if path[:shared] == other[:shared]:
                    self.add(("inputs", name), (
                        f"`{whose}` and `{name}` are both sent as `{'.'.join(path[:shared])}`.",
                        "Rename one with as."))
                    break
            sent[each.to].setdefault(path, name)
        headers = {name.lower() for name in always.headers}
        for at, key in enumerate(keys):
            path, taken = ((key.query or "",), sent["query"]) if key.query else ((), {})
            if path in taken or (key.header and key.header.lower() in headers):
                self.add(("keys", str(at)), (f"`{key.header or key.query}` is sent twice.", "Remove one."))
            if key.query:
                sent["query"][path] = key.variable
            else:
                headers.add(str(key.header).lower())


NO_ADDRESS = ("This isn't a web address.", "Start it with https:// or http://.")
_NO_PLACE = ("This isn't a place in an answer.",
             "Write it like current.temp_c, or . for the whole answer.")


def _no_message(method: str) -> tuple[str, str]:
    return f"A {method} request has no message to put this in.", "Use query."


def split_address(address: str) -> tuple[str, str]:
    """Split an address into the service's part and the rest."""
    found = re.match(r"[A-Za-z]+://[^/?#]*", address)
    return (found.group(), address[found.end():]) if found else ("", address)


def _address_problem(address: str) -> tuple[str, str] | None:
    start, rest = split_address(address)
    service = start.partition("://")[2]
    if not start.lower().startswith(("http://", "https://")) or not service:
        return NO_ADDRESS
    if "@" in service:
        return ("The address has a user name or password in it.",
                "Name the key under keys, and put it in .env.")
    if found := _IN_ADDRESS.search(service):
        return (f"`{found.group()}` is in the service's part of the address.",
                "Write the service's name. Inputs can only come after it.")
    if "?" in rest:
        return ("The address has a ? in it.",
                "Put what comes after it in always.query, or make it an input.")
    if "#" in rest:
        return "The address has a # in it.", "Remove it, and what comes after it."
    if re.search(r"[{}]", _IN_ADDRESS.sub("", address)) or "" in names_in(address):
        return "The address has a { or } on its own.", "Write an input as {name}."
    if KEY_STARTS.search(rest.replace("/", " ")):
        return LOOKS_LIKE_A_KEY
    try:
        if not httpx.URL(start).host:
            return NO_ADDRESS
        httpx.URL(_IN_ADDRESS.sub("x", address))
    except (httpx.InvalidURL, ValueError):
        return NO_ADDRESS
    return None


def is_variable(name: Any) -> bool:
    """Whether this can be a variable's name, and isn't more likely to be a key."""
    if not isinstance(name, str) or not _VARIABLE.fullmatch(name) or KEY_STARTS.search(name):
        return False
    return not (len(name) >= 16 and re.search(r"[a-z]", name) and re.search(r"\d", name))


def readable_name(name: str) -> str:
    """Return a tool's name as people would write it."""
    words = re.sub(r"[-_]+", " ", name).strip()
    return words[:1].upper() + words[1:]


def _is_simple(value: Any) -> bool:
    return isinstance(value, (str, int, float))


def as_sent(value: Any) -> str:
    """Return one value as text at a service."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _texts(value: Any, place: _At) -> list[tuple[_At, Any]]:
    """Return each value inside some settings. Those of a list are all at its own place."""
    if isinstance(value, Mapping):
        return [found for name, each in value.items() for found in _texts(each, (*place, str(name)))]
    if isinstance(value, list):
        return [(place, " ".join(map(str, value)))]
    return [(place, value)]


def _paths(values: Mapping[str, Any], inside: _At = ()) -> list[_At]:
    """Return the place of each value in a message."""
    found: list[_At] = []
    for name, value in values.items():
        if isinstance(value, Mapping) and value:
            found += _paths(value, (*inside, name))
        else:
            found.append((*inside, name))
    return found

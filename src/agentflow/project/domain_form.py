"""Domains, and where messages go first, as people change them in a form."""
from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Mapping
from typing import Any, Literal

from agentflow.project.asking import DIRECT, words_in
from agentflow.router.rules import RuleConditionError

DomainKind = Literal["domain", "router"]
DOMAIN_FIELDS = (
    "name", "description", "members", "context_files", "rules", "fallback", "router_model", "body")
ROUTER_FIELDS = ("rules", "fallback", "ask_a_model", "router_model", "body")
ROUTER_NAME = "router"  # There is only one, whatever its file says
_TWO_NAMES = {  # A setting's other name. Those in files usually have the first
    "contextFiles": "context_files", "routingRules": "routing_rules", "routerModel": "router_model",
    "llmFallback": "llm_fallback", "routeTo": "route_to", "if": "condition"}
_FIELD_OF = {
    "agents": "members", "workflows": "members", "contextFiles": "context_files",
    "routingRules": "rules", "routing_rules": "rules", "routerModel": "router_model",
    "llmFallback": "ask_a_model", "llm_fallback": "ask_a_model",
}


# ── Rules ────────────────────────────────────────────────────────────────────


def read_rules(rules: Any) -> list[dict[str, Any]]:
    """Return rules as the form has them.

    ``written`` is a condition that the form can't show. Such a rule can only be moved or removed.

    Raises:
        ValueError: if they aren't rules.
    """
    rows = []
    for number, rule in enumerate(rules or []):
        condition, to = (_get(rule, name) for name in ("if", "routeTo")) if (
            isinstance(rule, dict)) else (None, None)
        if not isinstance(condition, str) or not isinstance(to, str):
            raise ValueError
        words = words_in(condition)
        rows.append({
            "was": number, "words": words or [], "goes_to": to,
            "written": None if words else condition,
        })
    return rows


def write_rules(rows: list[dict[str, Any]], now: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return rules for a file. Those that stay the same are as they were.

    Args:
        now: The rules in the file, which ``was`` counts.
    """
    written = []
    for row in rows:
        rule = dict(now[row["was"]]) if row["was"] is not None else {"if": "", "routeTo": ""}
        if row["written"] is None and row["words"] != words_in(_get(rule, "if")):
            rule[_called(rule, "if")] = _condition(row["words"])
        rule[_called(rule, "routeTo")] = row["goes_to"]
        written.append(rule)
    return written


def are_rules(rows: Any, now: list[dict[str, Any]]) -> bool:
    """Whether a value has the form of rules, and keeps those that can't be shown as they are."""
    if not isinstance(rows, list):
        return False
    places = [row.get("was") for row in rows if isinstance(row, dict)]
    kept = [place for place in places if place is not None]
    return len(places) == len(rows) and len(set(kept)) == len(kept) and all(
        isinstance(row.get("words"), list) and all(isinstance(word, str) for word in row["words"])
        and isinstance(row.get("goes_to"), str)
        and (row["was"] is None or (type(row["was"]) is int and 0 <= row["was"] < len(now)))
        and row.get("written") == (None if row["was"] is None else now[row["was"]]["written"])
        for row in rows if "was" in row
    ) and all("was" in row for row in rows)


def wrong_rules(
    rows: list[dict[str, Any]], now: list[dict[str, Any]], places: list[str], before: Collection[str],
    where: str, not_allowed: Callable[[Any], str | None],
) -> Iterator[tuple[str, str]]:
    """Yield what is wrong with rules, and where. An old mistake that stays is left alone.

    Args:
        places: The names that a rule can lead to. One that is there twice isn't clear.
        before: Those that it could lead to before.
        where: What they are in, such as "this domain".
    """
    for number, row in enumerate(rows):
        was = now[row["was"]] if row["was"] is not None else None
        if row["written"] is None and (was is None or row["words"] != was["words"]):
            if why := not_allowed(row["words"]) or _wrong_words(row["words"]):
                yield f"{number}.words", why
        to = row["goes_to"]
        if was and to == was["goes_to"] and to not in before:
            continue
        if not to:
            yield f"{number}.goes_to", "Choose where it goes."
        elif why := not_allowed(to):
            yield f"{number}.goes_to", why
        elif places.count(to) > 1:
            yield f"{number}.goes_to", both(to)
        elif to not in places and to != DIRECT:
            yield f"{number}.goes_to", f"'{to}' isn't {where}."


def both(name: str) -> str:
    return f"An agent and a workflow are both called '{name}'. Rename one of them first."


def _wrong_words(words: list[str]) -> str | None:
    if not words or not all(word.strip() for word in words):
        return "Add a word to look for."
    if twice := next((word for number, word in enumerate(words) if word.casefold() in [
            other.casefold() for other in words[:number]]), None):
        return f"“{twice}” is here twice."
    for word in words:
        if len(word.splitlines()) > 1:
            return "Keep each word on one line."
        if "'" in word and '"' in word:
            return f"“{word}” has both kinds of quote mark. Use a part without them."
        if "'" in word and len(words) > 1:
            return f"Give “{word}” a rule of its own."
    try:
        readable = words_in(_condition(words)) == words
    except RuleConditionError:
        readable = False
    return None if readable else "These words can't be used together. Give each a rule of its own."


def _condition(words: list[str]) -> str:
    """Write words as a condition. Double quotes are easier to read in a file."""
    return " or ".join(
        # Only single quotes can hold these
        f"'{word}' in message" if any(part in word for part in ('"', " or ", " and "))
        else f'"{word}" in message' for word in words)


# ── Everything ───────────────────────────────────────────────────────────────


def fields_from(
    kind: DomainKind, settings: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, Any], set[str]]:
    """Return the fields of a file's settings, its other settings, and fields that can't be read."""
    left, values, wrong = dict(settings), {}, set()

    def take(name: str) -> Any:
        return left.pop(_called(left, name), None)

    def put(field: str, value: Any, readable: bool) -> None:
        values[field] = value
        if not readable:
            wrong.add(field)

    if kind == "domain":
        for name in ("name", "description"):
            if name in left:
                value = left.pop(name)
                put(name, value, value is None or isinstance(value, str))
        lists = {"agent": take("agents"), "workflow": take("workflows")}
        readable = all(value is None or _are_names(value) for value in lists.values())
        put("members", [
            {"kind": each, "name": name} for each, names in lists.items() for name in names or []
        ] if readable else [], readable)
        texts = take("contextFiles")
        put("context_files", texts or [], texts is None or _are_names(texts))
    rules = take("routingRules")
    try:
        put("rules", read_rules(rules), True)
    except (ValueError, TypeError):
        put("rules", [], False)
    fallback = take("fallback")
    put("fallback", None if fallback in ("", DIRECT) else fallback,
        fallback is None or isinstance(fallback, str))
    if kind == "router":
        asks = take("llmFallback")
        put("ask_a_model", asks is not False, asks is None or isinstance(asks, bool))
    model = take("routerModel")
    if model is not None:
        put("router_model", model, isinstance(model, str))
    return values, left, wrong


def settings_from(
    changes: Mapping[str, Any], now: Mapping[str, Any]
) -> dict[str, Any]:
    """Return the settings that changed fields lead to. None takes one out.

    Args:
        now: The settings in the file.
    """
    settings: dict[str, Any] = {}
    for field in ("name", "description", "fallback"):
        if field in changes:
            settings[field] = changes[field] or None
    if "members" in changes:
        for setting, kind in (("agents", "agent"), ("workflows", "workflow")):
            names = [each["name"] for each in changes["members"] if each["kind"] == kind]
            if names != (now.get(setting) or []):
                settings[setting] = names or None
    if "context_files" in changes:
        settings[_called(now, "contextFiles")] = changes["context_files"] or None
    if "router_model" in changes:
        settings[_called(now, "routerModel")] = changes["router_model"] or None
    if "ask_a_model" in changes:
        name = _called(now, "llmFallback")
        settings[name] = (True if name in now else None) if changes["ask_a_model"] else False
    if "rules" in changes:
        name = _called(now, "routingRules")
        settings[name] = write_rules(changes["rules"], now.get(name) or []) or None
    return settings


def are_members(value: Any) -> bool:
    return isinstance(value, list) and all(
        isinstance(each, dict) and each.get("kind") in ("agent", "workflow")
        and isinstance(each.get("name"), str) for each in value)


def field_of(setting: str | None) -> str | None:
    """Return where a problem is in the form. Rules are in the form's order, which is the file's."""
    first, *rest = (setting or "").split(".")
    field = _FIELD_OF.get(first, first)
    return ".".join([field, *(rest if field == "rules" else [])]) or None


def is_rules(setting: str) -> bool:
    return setting in ("routingRules", "routing_rules")


def _are_names(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(name, str) for name in value)


def _called(settings: Mapping[str, Any], name: str) -> str:
    """Return the name that a file uses for a setting."""
    other = _TWO_NAMES.get(name, name)
    return other if other in settings and name not in settings else name


def _get(settings: Mapping[str, Any], name: str) -> Any:
    return settings.get(_called(settings, name))

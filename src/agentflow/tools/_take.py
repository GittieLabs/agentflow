"""Taking parts of a service's answer, and writing them as a model reads them."""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from agentflow.results import as_text, with_name
from agentflow.tools.web_service import WHOLE_ANSWER, Taken

_MISSING = object()


class TakeError(ValueError):
    """Something that should be taken isn't in the answer. The message is for people."""


def take(what: str | dict[str, Taken], answer: Any) -> str:
    """Return the parts of an answer as text.

    Raises:
        TakeError: with everything that isn't there.
    """
    if isinstance(what, str):
        value = _find(answer, what)
        if value is _MISSING:
            raise TakeError(f"The answer has no `{what}`.")
        return as_text(_simple(value)) if value != [] else "none"
    wrong: list[str] = []
    texts = []
    for name, taken in what.items():
        value = _find(answer, taken.source)
        if value is _MISSING:
            wrong.append(f"The answer has no `{taken.source}`.")
        elif taken.each is None:
            texts.append(with_name(name, _simple(value)))
        elif not isinstance(value, list):
            wrong.append(f"`{taken.source}` isn't a list.")
        else:
            texts.append(with_name(name, _items(value, taken, wrong)))
    if wrong:
        raise TakeError(" ".join(wrong))
    return "\n\n".join(texts)


def _items(items: list[Any], taken: Taken, wrong: list[str]) -> list[dict[str, str]]:
    rows = []
    for number, item in enumerate(items, 1):
        found = {name: _find(item, place) for name, place in (taken.each or {}).items()}
        missing = [(taken.each or {})[name] for name, value in found.items() if value is _MISSING]
        if missing:  # The others are probably the same
            wrong += [f"Item {number} of `{taken.source}` has no `{place}`." for place in missing]
            break
        rows.append({name: _in_line(value) for name, value in found.items()})
    return rows


def _find(value: Any, place: str) -> Any:
    if place == WHOLE_ANSWER:
        return value
    for part in place.split("."):
        if isinstance(value, Mapping) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdecimal() and part.isascii() and (
            len(part) < 10 and int(part) < len(value)
        ):
            value = value[int(part)]
        else:
            return _MISSING
    return value


def _simple(value: Any) -> Any:
    """Return a value in a form that ``as_text`` writes without losing anything."""
    if value is None:
        return "empty"
    if isinstance(value, Mapping):
        return _json(value)
    if isinstance(value, list):
        return [_in_line(item) for item in value]
    return value


def _in_line(value: Any) -> str:
    if isinstance(value, (list, Mapping)):
        return _json(value) if value != [] else "none"
    return "empty" if value is None else as_text(value)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)

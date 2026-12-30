"""Behavior shared by the two OpenAI adapters."""
from __future__ import annotations

import json
import logging
from typing import Any


def parse_arguments(raw: str | None) -> tuple[dict[str, Any], str | None]:
    """Parse tool-call arguments into (input, error).

    Empty or null arguments are a valid call to a tool that takes none.
    """
    if not raw:
        return {}, None
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        return {}, f"Invalid tool arguments, expected a JSON object: {exc}"
    if value is None:
        return {}, None
    if not isinstance(value, dict):
        return {}, f"Invalid tool arguments, expected a JSON object, got {type(value).__name__}"
    return value, None


def is_unsupported(exc: Any, param: str) -> bool:
    """Whether the API rejected `param` itself, not just an out-of-range value.

    Decided from the API's error rather than a list of model names, which
    would need updating for every release. Some errors leave the code empty and
    only say so in the message.
    """
    if exc.param != param:
        return False
    if exc.code is None:
        return any(s in str(exc) for s in ("Unsupported parameter", "Unsupported value"))
    return exc.code in ("unsupported_parameter", "unsupported_value")


class TemperatureSupport:
    """Remembers when a model has rejected `temperature`.

    Tracked per reasoning effort because some models accept it only at
    "none". Remembering avoids repeating a failed request on every call.
    """

    def __init__(self, model: str, logger: logging.Logger) -> None:
        self._model = model
        self._logger = logger
        self._rejected: set[str] = set()

    def accepts(self, effort: Any) -> bool:
        return str(effort) not in self._rejected

    def drop_if_rejected(self, kwargs: dict[str, Any], exc: Any, effort: Any) -> bool:
        """Remove `temperature` from `kwargs` if `exc` says it is unsupported."""
        if "temperature" not in kwargs or not is_unsupported(exc, "temperature"):
            return False
        dropped = kwargs.pop("temperature")
        self._rejected.add(str(effort))
        self._logger.warning(
            "%s does not support temperature=%s; using the model's default", self._model, dropped
        )
        return True

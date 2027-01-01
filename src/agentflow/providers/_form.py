"""Asking a provider to hold an answer to a form, and going on if it can't.

Not every model, package or server can. Nothing says which beforehand, so the
form is sent, and taken out again if the request is refused. Whoever asks for a
form has to check the answer in any case.
"""
from __future__ import annotations

import inspect
import json
from typing import Any

REFUSED = "refused"  # The model, or a filter, wouldn't answer
WRONG_FORM = "wrong form"  # The provider says that it couldn't keep to the form


def accepts_form(llm: Any) -> bool:
    """Whether a provider's ``chat`` can be given an ``answer_form``.

    One that an application wrote may not know about it. Taking ``**kwargs`` isn't
    enough to tell, as it may pass them on to something that doesn't.
    """
    try:
        return "answer_form" in inspect.signature(llm.chat).parameters
    except (TypeError, ValueError):
        return False


def takes(method: Any, argument: str) -> bool:
    """Whether a package's method has an argument, which older versions may not."""
    try:
        parameters = inspect.signature(method).parameters
    except (TypeError, ValueError):
        return True
    return argument in parameters or any(
        each.kind is inspect.Parameter.VAR_KEYWORD for each in parameters.values()
    )


def json_schema(form: dict[str, Any]) -> dict[str, Any]:
    """Return a form as OpenAI's interfaces want it."""
    return {"name": "answer", "schema": form, "strict": True}


def beside(
    kwargs: dict[str, Any], arguments: dict[str, Any], *, provider: str,
    also: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Return the arguments for a form, with what ``params`` set beside it.

    Args:
        kwargs: The request so far, which isn't changed.
        arguments: Those that hold the form. One that is ``{"format": ...}`` can
            have other settings beside it.
        also: Other arguments that would ask for a form.

    Raises:
        ValueError: if ``params`` ask for a form too.
    """
    together, taken = {}, [name for name in also if name in kwargs]
    for name, value in arguments.items():
        there = kwargs.get(name)
        shared = isinstance(there, dict) and isinstance(value, dict) and list(value) == ["format"]
        if name in kwargs and not (shared and "format" not in there):
            taken.append(name)
        together[name] = {**there, **value} if shared else value
    if taken:
        raise ValueError(
            f"{provider}: params may not override the form of an agent's named results: "
            f"{', '.join(sorted(taken))}. Remove it from params, or remove returns."
        )
    return together


class RefusedForms:
    """The forms that were refused, so that each one is only tried once."""

    def __init__(self) -> None:
        self._refused: set[tuple[bool, str]] = set()

    def has(self, form: dict[str, Any], tools: Any) -> bool:
        return self._key(form, tools) in self._refused

    def add(self, form: dict[str, Any], tools: Any) -> None:
        self._refused.add(self._key(form, tools))

    @staticmethod
    def _key(form: dict[str, Any], tools: Any) -> tuple[bool, str]:
        return bool(tools), json.dumps(form)  # Some models only refuse it together with tools

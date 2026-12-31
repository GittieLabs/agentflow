"""Turning Python functions into tools and workflow handlers.

``@tool`` reads a tool's name, description and inputs from the function itself,
so there is no separate definition to keep in step with the code.
"""
from __future__ import annotations

import inspect
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, get_type_hints

from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model
from pydantic_core import to_jsonable_python

from agentflow._threads import in_thread
from agentflow.types import NodeOutput

TOOL_ATTRIBUTE = "__agentflow_tool__"
HANDLER_ATTRIBUTE = "__agentflow_handler__"


@dataclass(frozen=True)
class ToolInfo:
    """A function described as a tool. ``call`` checks its inputs, then runs it."""

    name: str
    label: str  # What people see
    description: str  # What the model sees
    input_schema: dict[str, Any]
    needs_approval: bool
    call: Callable[..., Awaitable[str]]


@dataclass(frozen=True)
class HandlerInfo:
    """A function described as a workflow handler."""

    name: str
    label: str
    description: str
    call: Callable[[str, dict[str, NodeOutput]], Awaitable[NodeOutput]]


def tool(
    fn: Callable[..., Any] | None = None,
    *,
    label: str | None = None,
    needs_approval: bool = False,
) -> Any:
    """Make a function available to agents as a tool.

    The docstring tells the model what the tool does, and type hints describe
    its inputs. Use ``Annotated[str, "..."]`` to explain an input. The function
    can still be called as usual.

    Args:
        label: The name people see. Defaults to a readable form of the function's name.
        needs_approval: Always ask a person before running this tool in a
            project. Config files can't turn this off.

    Raises:
        TypeError: if the description or an input's type is missing.
    """
    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        description = inspect.getdoc(fn)
        if not description:
            raise TypeError(
                f"Tool {fn.__name__} has no description. Add a docstring saying what it does."
            )
        model, names = _input_model(fn)

        async def call(**inputs: Any) -> str:
            try:
                checked = model(**inputs)
            except ValidationError as exc:
                raise ValueError(_describe(exc)) from None
            values = {name: getattr(checked, field) for field, name in names.items()}
            return _to_text(await _run(fn, **values))

        setattr(fn, TOOL_ATTRIBUTE, ToolInfo(
            name=fn.__name__,
            label=label or _readable(fn.__name__),
            description=description,
            input_schema=_input_schema(model),
            needs_approval=needs_approval,
            call=call,
        ))
        return fn

    return decorate(fn) if fn is not None else decorate


def handler(fn: Callable[..., Any] | None = None, *, label: str | None = None) -> Any:
    """Make a function available to workflow steps as a ``handler``.

    It is given the step's message and the earlier steps' outputs, and returns
    a ``NodeOutput`` or text.
    """
    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        async def call(message: str, prior_outputs: dict[str, NodeOutput]) -> NodeOutput:
            result = await _run(fn, message, prior_outputs)
            if isinstance(result, NodeOutput):
                return result
            text = "" if result is None else _to_text(result)
            return NodeOutput(node_id="", agent_id=fn.__name__, text=text)

        setattr(fn, HANDLER_ATTRIBUTE, HandlerInfo(
            name=fn.__name__,
            label=label or _readable(fn.__name__),
            description=inspect.getdoc(fn) or "",
            call=call,
        ))
        return fn

    return decorate(fn) if fn is not None else decorate


def _readable(name: str) -> str:
    return name.replace("_", " ").strip().capitalize()


def _input_model(fn: Callable[..., Any]) -> tuple[type[BaseModel], dict[str, str]]:
    """Build a model of a function's inputs, and map its fields to their names.

    Fields get neutral names because pydantic reserves some, such as "copy".
    """
    try:
        hints = get_type_hints(fn, include_extras=True)
    except NameError as exc:
        raise TypeError(f"Tool {fn.__name__} uses a type that isn't defined: {exc.name}") from exc

    fields: dict[str, Any] = {}
    names: dict[str, str] = {}
    for index, (name, parameter) in enumerate(inspect.signature(fn).parameters.items()):
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
            raise TypeError(
                f"Tool {fn.__name__} accepts any number of {name}. List each input by name."
            )
        if parameter.kind is parameter.POSITIONAL_ONLY:
            raise TypeError(f"Tool {fn.__name__} can't be given {name} by name. Remove the '/'.")
        if name not in hints:
            raise TypeError(
                f"Tool {fn.__name__} needs a type for {name}, such as '{name}: str'."
            )
        settings: dict[str, Any] = {"alias": name}
        for note in getattr(hints[name], "__metadata__", ()):
            if isinstance(note, str):
                settings["description"] = note
                break
        if parameter.default is not parameter.empty:
            settings["default"] = parameter.default
        field = f"input_{index}"
        names[field] = name
        fields[field] = (hints[name], Field(**settings))
    model = create_model(fn.__name__, __config__=ConfigDict(extra="forbid"), **fields)
    return model, names


def _input_schema(model: type[BaseModel]) -> dict[str, Any]:
    schema = model.model_json_schema()
    schema.pop("title", None)
    schema.setdefault("properties", {})
    for described in schema["properties"].values():
        described.pop("title", None)  # Only repeats the name
    return schema


def _describe(exc: ValidationError) -> str:
    """Say which inputs are wrong, in words a model can act on."""
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors()
    )


async def _run(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    if inspect.iscoroutinefunction(fn):
        return await fn(*args, **kwargs)
    # In a thread, so a slow function doesn't hold up everything else
    result = await in_thread(fn, *args, **kwargs)
    return await result if inspect.isawaitable(result) else result


def _to_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(to_jsonable_python(value), ensure_ascii=False)
    except Exception:  # A custom object's own conversion may raise anything
        return str(value)

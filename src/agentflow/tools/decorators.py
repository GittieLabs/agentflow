"""Turning Python functions into tools and workflow handlers.

``@tool`` reads a tool's name, description and inputs from the function itself,
so there is no separate definition to keep in step with the code.
"""
from __future__ import annotations

import inspect
import json
import types
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from typing import (
    Annotated,
    Any,
    Literal,
    NotRequired,
    Required,
    Union,
    get_args,
    get_origin,
    get_type_hints,
    is_typeddict,
)

from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model
from pydantic_core import to_jsonable_python

from agentflow._threads import in_thread
from agentflow.results import (
    Result,
    ResultError,
    Results,
    check_values,
    joined,
    read_results,
    readable,
)
from agentflow.types import NodeOutput

TOOL_ATTRIBUTE = "__agentflow_tool__"
HANDLER_ATTRIBUTE = "__agentflow_handler__"
_RESULTS_ATTRIBUTE = "__agentflow_results__"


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
    returns: Results | None = None  # What it says that it gives back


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


def handler(
    fn: Callable[..., Any] | None = None,
    *,
    label: str | None = None,
    returns: Mapping[str, Any] | None = None,
) -> Any:
    """Make a function available to workflow steps as a ``handler``.

    It is given the step's message and the earlier steps' outputs, and returns
    a ``NodeOutput`` or text.

    Args:
        label: The name people see. Defaults to a readable form of the function's name.
        returns: What the function gives back, as names and types. It then returns a
            dict with exactly these, or a ``NodeOutput`` with them in its artifacts.
            A type is ``str``, a number, ``bool``, ``Literal["a", "b"]``,
            ``list[str]``, or a list of a ``TypedDict``. Use ``Annotated`` to explain
            one, and ``| None`` for one that can be left out.

    Raises:
        TypeError: if something in ``returns`` can't be used.
    """
    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        results = None if returns is None else _read_types(fn.__name__, returns)

        async def call(message: str, prior_outputs: dict[str, NodeOutput]) -> NodeOutput:
            result = await _run(fn, message, prior_outputs)
            if results:
                return _named(fn.__name__, results, result)
            if isinstance(result, NodeOutput):
                return result
            text = "" if result is None else _to_text(result)
            return NodeOutput(node_id="", agent_id=fn.__name__, text=text)

        setattr(call, _RESULTS_ATTRIBUTE, results)
        setattr(fn, HANDLER_ATTRIBUTE, HandlerInfo(
            name=fn.__name__,
            label=label or _readable(fn.__name__),
            description=inspect.getdoc(fn) or "",
            call=call,
            returns=results,
        ))
        return fn

    return decorate(fn) if fn is not None else decorate


def results_of(fn: Callable[..., Any] | None) -> Results | None:
    """Return what a handler says that it gives back, if it says so.

    Works for a decorated function, and for its ``HandlerInfo.call``.
    """
    return getattr(getattr(fn, HANDLER_ATTRIBUTE, None), "returns", None) or getattr(
        fn, _RESULTS_ATTRIBUTE, None
    )


def _named(name: str, results: Results, given: Any) -> NodeOutput:
    """Return what a handler gave back as its named results, or raise ResultError."""
    output = given if isinstance(given, NodeOutput) else None
    values = given
    if output is not None:
        values = {each: output.artifacts[each] for each in results if each in output.artifacts}
    if not isinstance(values, Mapping):
        needed = [each for each, result in results.items() if not result.optional] or results
        raise ResultError(f"{name} has to give back a dict with {joined(needed)}.")
    try:
        values = check_values(results, values, exact=True)
    except ResultError as exc:
        raise ResultError(f"{name}: {exc}") from None
    if output is not None:
        return replace(output, artifacts={**output.artifacts, **values}, returns=tuple(results))
    return NodeOutput(
        node_id="", agent_id=name, text=readable(results, values), artifacts=values,
        returns=tuple(results),
    )


class _CannotBeUsed(Exception):
    """A type that isn't one of the kinds of results."""


def _read_types(name: str, returns: Any) -> Results:
    if not isinstance(returns, Mapping) or not returns:
        raise TypeError(f"Handler {name}: returns needs at least one name and type.")
    try:
        return read_results({each: _kind_of(given, str(each)) for each, given in returns.items()})
    except _CannotBeUsed as exc:
        place, given = exc.args
        shown = given.__name__ if isinstance(given, type) and not get_args(given) else repr(given)
        raise TypeError(
            f"Handler {name}: `{place}` can't be {shown}. Use text, a number, a bool, Literal, "
            "or a list."
        ) from None
    except ValidationError as exc:
        problem = exc.errors()[0]
        raise TypeError(f"Handler {name}: `{problem['loc'][0]}`: {problem['msg']}") from None


def _kind_of(given: Any, place: str, *, in_an_item: bool = False) -> Any:
    """Return a type as the ``returns`` setting has it."""
    if isinstance(given, Result):  # Read before
        return given
    setting: dict[str, Any] = {}
    kind = given
    while True:
        origin, arguments = get_origin(kind), get_args(kind)
        if origin is Annotated:
            notes = [note for note in arguments[1:] if isinstance(note, str)]
            if notes:
                setting.setdefault("about", notes[0])
            kind = arguments[0]
        elif origin is Required:
            kind = arguments[0]
        elif origin is NotRequired:
            setting["optional"], kind = True, arguments[0]
        elif origin in (Union, types.UnionType) and len(arguments) == 2 and type(None) in arguments:
            setting["optional"] = True
            [kind] = [each for each in arguments if each is not type(None)]
        else:
            break
    if kind in (str, int, float, bool):
        setting["kind"] = {str: "text", bool: "yes or no"}.get(kind, "number")
    elif origin is Literal and all(isinstance(each, str) for each in arguments):
        setting["kind"], setting["choices"] = "choice", list(arguments)
    elif origin is list and not in_an_item and (arguments[0] is str or is_typeddict(arguments[0])):
        setting["kind"] = "list"
        if arguments[0] is not str:
            parts = get_type_hints(arguments[0], include_extras=True)
            setting["each"] = {
                name: _kind_of(part, f"{place}.{name}", in_an_item=True)
                for name, part in parts.items()
            }
    else:
        raise _CannotBeUsed(place, given)
    return setting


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

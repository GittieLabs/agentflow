"""Turning functions into tools and handlers."""
from __future__ import annotations

import contextvars
import json
import threading
from datetime import date
from typing import Annotated, Literal, NotRequired, Optional, TypedDict

import pytest
from pydantic import BaseModel, Field

from agentflow import AgentConfig, ResultError, handler, tool
from agentflow.project.python_files import ProjectSetup, PythonFiles, load_python
from agentflow.tools.decorators import results_of
from agentflow.types import NodeOutput


@tool(label="Search documents")
async def search_documents(
    query: Annotated[str, "What to look for"],
    limit: Annotated[int, "Most results to return"] = 20,
) -> str:
    """Search the document library.

    Uses the nightly index.
    """
    return f"{query} {limit}"


class Place(BaseModel):
    city: str


def info(fn):
    return fn.__agentflow_tool__


def test_tool_is_described_by_its_function():
    described = info(search_documents)
    assert described.name == "search_documents"
    assert described.label == "Search documents"
    assert described.description == "Search the document library.\n\nUses the nightly index."
    assert described.needs_approval is False
    schema = described.input_schema
    assert schema["type"] == "object"
    assert schema["required"] == ["query"]
    assert schema["properties"]["query"]["description"] == "What to look for"
    assert schema["properties"]["limit"]["type"] == "integer"
    assert schema["properties"]["limit"]["default"] == 20
    json.dumps(schema)


def test_label_defaults_to_a_readable_name():
    @tool
    def send_email(to: str) -> str:
        """Send it."""

    @tool(needs_approval=True)
    def delete_all() -> str:
        """Delete it."""

    assert info(send_email).label == "Send email"
    assert info(delete_all).needs_approval is True
    assert info(delete_all).input_schema["properties"] == {}


def test_pydantic_field_settings_on_an_input_are_kept():
    @tool
    def rate(stars: Annotated[int, Field(ge=1, le=5, description="How good")]) -> str:
        """Rate."""

    assert info(rate).input_schema["properties"]["stars"] == {
        "type": "integer", "minimum": 1, "maximum": 5, "description": "How good",
    }


async def test_decorated_function_still_works_directly():
    assert await search_documents("x") == "x 20"


async def test_defaults_are_filled_in():
    assert await info(search_documents).call(query="x") == "x 20"


@pytest.mark.parametrize("inputs, named", [
    ({"query": "x", "limit": "many"}, "limit"),
    ({}, "query"),
    ({"query": "x", "colour": "red"}, "colour"),
])
async def test_wrong_inputs_are_named_and_the_tool_does_not_run(inputs, named):
    ran = []

    @tool
    async def lookup(query: str, limit: int = 1) -> str:
        """Look."""
        ran.append(1)

    with pytest.raises(ValueError, match=named) as caught:
        await info(lookup).call(**inputs)
    assert "pydantic.dev" not in str(caught.value)
    assert ran == []


async def test_inputs_named_like_pydantic_or_python_internals_work():
    @tool
    def odd(schema: str, copy: int, self_: str = "", model_config: str = "") -> dict:
        """Odd names."""
        return {"schema": schema, "copy": copy, "model_config": model_config}

    result = await info(odd).call(schema="s", copy=1, model_config="m")
    assert json.loads(result) == {"schema": "s", "copy": 1, "model_config": "m"}
    assert set(info(odd).input_schema["properties"]) == {"schema", "copy", "self_", "model_config"}


async def test_values_are_converted_to_the_declared_types():
    received = []

    @tool
    def visit(place: Place, day: date, kind: Literal["work", "fun"], note: Optional[str] = None):
        """Visit."""
        received.append((place, day, kind, note))

    await info(visit).call(place={"city": "Austin"}, day="2026-01-02", kind="fun")
    assert received == [(Place(city="Austin"), date(2026, 1, 2), "fun", None)]


async def test_ordinary_functions_run_in_a_thread_with_the_callers_context():
    user = contextvars.ContextVar("user", default="nobody")
    seen = []

    @tool
    def whoami() -> str:
        """Who."""
        seen.append(threading.current_thread())
        return user.get()

    user.set("sam")
    assert await info(whoami).call() == "sam"
    assert seen[0] is not threading.current_thread()


@pytest.mark.parametrize("value, text", [
    ("plain", "plain"),
    ({"a": [1, "é"]}, '{"a": [1, "é"]}'),
    (3, "3"),
    (None, "null"),
])
async def test_results_become_text(value, text):
    @tool
    async def give():
        """Give."""
        return value

    assert await info(give).call() == text


async def test_results_json_cannot_hold_still_become_text():
    loop = []
    loop.append(loop)

    @tool
    async def give(which: str):
        """Give."""
        return {"model": Place(city="Austin"), "loop": loop, "day": {"on": date(2026, 1, 2)}}[which]

    call = info(give).call
    assert json.loads(await call(which="model")) == {"city": "Austin"}
    assert json.loads(await call(which="day")) == {"on": "2026-01-02"}
    assert await call(which="loop") == "[[...]]"


def test_unclear_tools_are_refused_when_defined():
    def star(*names: str):
        """Doc."""

    def extra(**names: str):
        """Doc."""

    def untyped(name):
        """Doc."""

    def undocumented(name: str):
        pass

    for fn, reason in [
        (star, "names"), (extra, "names"), (untyped, "name"), (undocumented, "description"),
    ]:
        with pytest.raises(TypeError, match=f"{fn.__name__}.*{reason}"):
            tool(fn)


async def test_handler_may_return_text():
    @handler
    async def save_report(message, prior_outputs):
        """Save the report."""
        return f"saved {message} after {sorted(prior_outputs)}"

    described = save_report.__agentflow_handler__
    assert (described.name, described.label, described.description) == (
        "save_report", "Save report", "Save the report.",
    )
    output = await described.call("x", {"a": NodeOutput("a", "a", "")})
    assert output == NodeOutput(node_id="", agent_id="save_report", text="saved x after ['a']")


async def test_handler_may_return_an_output_and_needs_no_docstring():
    expected = NodeOutput(node_id="", agent_id="", text="t", artifacts={"items": [1]})

    @handler(label="Make a list")
    def items(message, prior_outputs):
        return expected

    described = items.__agentflow_handler__
    assert (described.label, described.description) == ("Make a list", "")
    assert await described.call("", {}) is expected


async def test_ordinary_function_left_running_does_not_hold_up_exit():
    """Python waits for ``asyncio.to_thread`` at exit, however long it takes."""
    import subprocess
    import sys
    import time

    script = '''
import asyncio, time
from agentflow import tool

@tool
def slow() -> str:
    """Slow."""
    time.sleep(30)

async def main():
    task = asyncio.create_task(slow.__agentflow_tool__.call())
    await asyncio.sleep(0.2)
    task.cancel()

asyncio.run(main())
'''
    started = time.monotonic()
    done = subprocess.run([sys.executable, "-c", script], timeout=20, capture_output=True)
    assert (done.returncode, done.stderr) == (0, b"")
    assert time.monotonic() - started < 15


async def test_ordinary_function_that_raises_stop_iteration_does_not_hang():
    import asyncio

    @tool
    def odd() -> str:
        """Odd."""
        raise StopIteration

    with pytest.raises(RuntimeError):
        await asyncio.wait_for(odd.__agentflow_tool__.call(), 2)


async def test_handler_that_returns_nothing_has_no_text():
    @handler
    def save(message, prior_outputs):
        pass

    assert (await save.__agentflow_handler__.call("m", {})).text == ""


# ── What a handler gives back ────────────────────────────────────────────────


class Section(TypedDict):
    heading: Annotated[str, "A few words"]
    words: int
    note: NotRequired[str]


def promises(returns, give=None, name="read_plan"):
    def fn(message, prior_outputs):
        return give
    fn.__name__ = name
    return getattr(handler(fn, returns=returns), "__agentflow_handler__")


@pytest.mark.parametrize("given, setting", [
    (str, "text"), (int, "number"), (float, "number"), (bool, "yes or no"), (list[str], "list"),
    (Literal["a", "b"], {"kind": "choice", "choices": ["a", "b"]}),
    (Annotated[str, "Its name"], {"kind": "text", "about": "Its name"}),
    (str | None, {"kind": "text", "optional": True}),
    (Optional[Literal["a", "b"]], {"kind": "choice", "choices": ["a", "b"], "optional": True}),
    (Annotated[int | None, "How many"], {"kind": "number", "about": "How many", "optional": True}),
    (Annotated[int, "How many"] | None, {"kind": "number", "about": "How many", "optional": True}),
    (list[Section], {"kind": "list", "each": {
        "heading": {"kind": "text", "about": "A few words"}, "words": "number",
        "note": {"kind": "text", "optional": True}}}),
])
def test_what_a_handler_says_that_it_gives_back(given, setting):
    described = promises({"x": given})
    assert described.returns == AgentConfig(name="a", returns={"x": setting}).returns
    assert results_of(described.call) == described.returns


class Nested(TypedDict):
    names: list[str]


@pytest.mark.parametrize("given, shown", [
    (dict, "dict"), (list[int], "list[int]"), (list, "list"), (dict[str, int], "dict[str, int]"),
    (Literal[1, 2], "typing.Literal[1, 2]"), (int | str, "int | str"), ("text", "'text'"),
    (None, "None"), (Section, "Section"),
])
def test_types_that_cannot_be_used(given, shown):
    with pytest.raises(TypeError) as caught:
        promises({"x": given})
    assert str(caught.value) == (
        f"Handler read_plan: `x` can't be {shown}. Use text, a number, a bool, Literal, or a list.")


@pytest.mark.parametrize("returns, message", [
    ({"x": list[Nested]}, "Handler read_plan: `x.names` can't be list[str]. Use text, a number"),
    ({"my x": str}, "Handler read_plan: `my x`: This name can't be used. Use up to 60 letters"),
    ({"x": Literal["a"]}, "Handler read_plan: `x`: A choice needs at least two choices. Add them."),
    ({"results": str}, "Handler read_plan: `results`: 'results' is the list that a repeated step"),
    ({}, "Handler read_plan: returns needs at least one name and type."),
    ([str], "Handler read_plan: returns needs at least one name and type."),
])
def test_other_mistakes_in_what_it_gives_back(returns, message):
    with pytest.raises(TypeError) as caught:
        promises(returns)
    assert str(caught.value).startswith(message)


async def test_a_handler_gives_back_named_results():
    returns = {"title": str, "score": int, "note": str | None}
    output = await promises(returns, {"title": "Tea", "score": 3}).call("", {})
    assert output.artifacts == {"title": "Tea", "score": 3, "note": None}
    assert output.text == "title: Tea\n\nscore: 3" and output.returns == ("title", "score", "note")
    assert output.agent_id == "read_plan"

    given = NodeOutput("n", "a", "My text", artifacts={"title": "Tea", "score": 3, "rows": [1]})
    output = await promises(returns, given).call("", {})
    assert output.text == "My text" and output.returns == ("title", "score", "note")
    assert output.artifacts == {"title": "Tea", "score": 3, "note": None, "rows": [1]}
    assert given.returns is None  # Left as it was


@pytest.mark.parametrize("give, message", [
    ("Tea", "read_plan has to give back a dict with title and score."),
    (None, "read_plan has to give back a dict with title and score."),
    ({"title": "Tea"}, "read_plan: `score` is missing."),
    ({"title": "Tea", "score": "3"}, "read_plan: `score` was '3'. It has to be a number."),
    ({"title": "Tea", "score": 3, "x": 1}, "read_plan: `x` isn't one of its results."),
    (NodeOutput("", "", "t", artifacts={"title": "Tea"}), "read_plan: `score` is missing."),
])
async def test_a_handler_that_breaks_its_promise(give, message):
    with pytest.raises(ResultError) as caught:
        await promises({"title": str, "score": int}, give).call("", {})
    assert str(caught.value) == message


def test_a_handler_that_promises_nothing():
    described = promises(None)
    assert described.returns is None and results_of(described.call) is None
    assert results_of(lambda message, outputs: None) is None


def test_what_it_gives_back_is_kept_when_it_is_added_by_a_project(tmp_path):
    setup = ProjectSetup(PythonFiles())
    setup.add_handler("mine", handler(lambda m, o: {"x": "a"}, returns={"x": str}))
    assert results_of(setup.handlers["mine"]) == AgentConfig(name="a", returns={"x": "text"}).returns


def test_a_project_shows_what_is_wrong_with_it(tmp_path):
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "plan.py").write_text(
        "from agentflow import handler\n\n@handler(returns={'x': dict})\ndef plan(m, o): ...\n")
    [problem] = load_python(tmp_path).problems
    assert "`x` can't be dict." in problem.message and problem.file == "tools/plan.py"

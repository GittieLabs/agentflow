"""An agent with named results: checking its answer, and asking once more."""
from __future__ import annotations

import json

import pytest

from agentflow import (
    AgentConfig,
    AgentExecutor,
    EventBus,
    MockLLMProvider,
    ResultError,
    ToolRegistry,
    messages_from_json,
    messages_to_json,
)
from agentflow.agent import runtime
from agentflow.events import LLM_CALL_COMPLETED, LOOP_LIMIT_REACHED
from agentflow.results import form_of, readable, words_for
from agentflow.types import AgentResponse, Role, ToolCall
from tests.pretend_clients import BadRequest, answers, pretend
from tests.test_results import GOOD, PLAN

RIGHT = json.dumps(GOOD)
NOT_THAT = "`verdict` was 'maybe'. It has to be publish or rewrite."
MAYBE = json.dumps({**GOOD, "verdict": "maybe"})
AGAIN = (
    "That answer can't be used. {} Answer again, with only the JSON object that was described. "
    "Do not call any tools."
)
AT_A_LIMIT = (
    "You have reached the limit for this run. Do not call any more tools. Answer now in the form "
    "that was described, using the results so far."
)
CUT_OFF = 'The answer was cut off. Raise "Longest reply", which is max_tokens in the file.'


def says(text, **fields):
    return AgentResponse(text=text, usage={"input_tokens": 10, "output_tokens": 5}, **fields)


def calls(text=""):
    return says(text, tool_calls=[ToolCall("c1", "look", {})], stop_reason="tool_use")


def agent(llm, returns=PLAN, bus=None, **config):
    ran = []
    tools = ToolRegistry()

    async def look():
        ran.append(1)
        return "found"

    tools.add_tool("look", look)
    made = AgentExecutor(
        AgentConfig(name="plan", returns=returns, **config), "Plan it.", llm, tools, event_bus=bus)
    made.ran = ran
    return made


def listening(event):
    """Return an event bus, and a list of what is said about one kind of event."""
    bus, seen = EventBus(), []

    class Handler:
        async def on_event(self, event_type, data):
            seen.append(data)

    bus.on(event, Handler())
    return bus, seen


async def test_named_results():
    llm = MockLLMProvider([says(RIGHT)])
    output = await agent(llm).run("Tea")
    assert output.artifacts == GOOD and output.returns == tuple(PLAN)
    assert output.text == readable(PLAN, GOOD)
    assert output.messages[-1].content == RIGHT  # As the model wrote it
    assert llm.calls[0]["system"] == f"Plan it.\n\n{words_for(PLAN)}"
    assert llm.calls[0]["answer_form"] == form_of(PLAN)


async def test_one_more_try():
    llm = MockLLMProvider([says(MAYBE), says(RIGHT)])
    bus, seen = listening(LLM_CALL_COMPLETED)
    output = await agent(llm, bus=bus).run("Tea")
    assert output.artifacts == GOOD
    sent = llm.calls[1]["messages"]
    assert [message.role for message in sent] == [Role.USER, Role.ASSISTANT, Role.USER]
    assert [message.content for message in sent[1:]] == [MAYBE, AGAIN.format(NOT_THAT)]
    assert output.metadata["rounds"] == 2 and [data["round"] for data in seen] == [0, 1]
    assert output.metadata["total_usage"]["input_tokens"] == 20
    assert output.metadata["stop_reason"] == "end_turn"


async def test_wrong_twice():
    llm = MockLLMProvider([says(MAYBE), says(MAYBE), says(RIGHT)])
    with pytest.raises(ResultError) as caught:
        await agent(llm).run("Tea")
    assert str(caught.value) == NOT_THAT and len(llm.calls) == 2


@pytest.mark.parametrize("response, message", [
    (says(RIGHT[:-20], stop_reason="max_tokens"), CUT_OFF),
    (says(RIGHT, stop_reason="max_tokens"), CUT_OFF),
    (says("No.", metadata={"ended": "refused"}), "The model refused to answer."),
])
async def test_asking_again_would_not_help(response, message):
    llm = MockLLMProvider([response, says(RIGHT)])
    with pytest.raises(ResultError) as caught:
        await agent(llm).run("Tea")
    assert str(caught.value) == message and len(llm.calls) == 1


@pytest.mark.parametrize("response", [
    says(""), says("  "), says(RIGHT, metadata={"ended": "wrong form"}),
])
async def test_an_answer_that_says_nothing_is_asked_for_again_unchanged(response):
    llm = MockLLMProvider([response, says(RIGHT)])
    output = await agent(llm).run("Tea")
    assert output.artifacts == GOOD
    assert llm.calls[0]["messages"] == llm.calls[1]["messages"]


async def test_after_using_a_tool():
    llm = MockLLMProvider([calls(), says(MAYBE), says(RIGHT)])
    made = agent(llm)
    output = await made.run("Tea")
    assert output.artifacts == GOOD and made.ran == [1]
    for name in ("system", "tools", "answer_form"):
        assert llm.calls[0][name] == llm.calls[1][name] == llm.calls[2][name]


async def test_a_tool_in_the_second_try_does_not_run():
    llm = MockLLMProvider([says(MAYBE), calls(RIGHT), says(RIGHT)])
    made = agent(llm)
    with pytest.raises(ResultError):
        await made.run("Tea")
    assert made.ran == [] and len(llm.calls) == 2


@pytest.mark.parametrize("limit", [
    {"max_tool_rounds": 1}, {"max_total_tokens": 1}, {"max_seconds": 5},
])
async def test_at_a_limit(limit, monkeypatch):
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(runtime, "_now", lambda: next(clock))
    bus, seen = listening(LOOP_LIMIT_REACHED)
    llm = MockLLMProvider([calls(), says(MAYBE), says(RIGHT)])
    output = await agent(llm, bus=bus, **limit).run("Tea")
    [reached], [name] = seen, limit
    assert output.artifacts == GOOD
    assert output.metadata["stop_reason"] == reached["limit"] == name
    assert llm.calls[1]["messages"][-1].content == AT_A_LIMIT
    assert llm.calls[2]["messages"][-1].content == AGAIN.format(NOT_THAT)
    assert [message.role for message in output.messages] == [
        Role.USER, Role.ASSISTANT, Role.TOOL_RESULT, Role.ASSISTANT]  # Without the requests

    llm = MockLLMProvider([calls(), says("No idea."), says("None.")])
    with pytest.raises(ResultError, match="in the form it was asked for"):
        await agent(llm, **limit).run("Tea")
    assert len(llm.calls) == 3


async def test_an_error_at_a_limit_is_reported():
    class Breaks(MockLLMProvider):
        async def chat(self, *args, answer_form=None, **options):
            if len(self.calls) == 1:
                raise RuntimeError("Overloaded")
            return await super().chat(*args, answer_form=answer_form, **options)

    with pytest.raises(RuntimeError, match="Overloaded"):
        await agent(Breaks([calls()]), max_tool_rounds=1).run("Tea")


async def test_a_provider_that_does_not_know_about_forms():
    class Own:
        async def chat(self, messages, system="", tools=None, max_tokens=1, temperature=1, params=None):
            self.system = system
            return says(RIGHT)

    llm = Own()
    assert (await agent(llm).run("Tea")).artifacts == GOOD
    assert words_for(PLAN) in llm.system


async def test_continuing_after_a_second_try():
    llm = MockLLMProvider([says(MAYBE), says(RIGHT), says(RIGHT)])
    made = agent(llm)
    history = messages_from_json(messages_to_json((await made.run("Tea")).messages))
    assert len(history) == 4
    assert (await made.run("More", history=history)).artifacts == GOOD
    assert [message.content for message in llm.calls[2]["messages"]] == [
        "Tea", MAYBE, AGAIN.format(NOT_THAT), RIGHT, "More"]


async def test_claude_gets_its_thinking_back_in_the_second_try():
    """The second request belongs to the same turn, so its reasoning has to stay."""
    thinking = {"type": "thinking", "thinking": "Hm", "signature": "s"}

    def reply(request):
        found = answers("anthropic", MAYBE if len(sent) == 1 else RIGHT)
        from types import SimpleNamespace
        found.content.insert(0, SimpleNamespace(
            type="thinking", thinking="Hm", model_dump=lambda **_: thinking))
        return found

    provider, sent = pretend("anthropic", reply)
    try:
        await agent(provider).run("Tea")
    finally:
        provider.put_back()
    assert thinking in sent[1]["messages"][1]["content"]


async def test_a_provider_that_refuses_the_form():
    def reply(request):
        if "output_config" in request:
            raise BadRequest("Not supported")
        return answers("anthropic", RIGHT)

    provider, sent = pretend("anthropic", reply)
    try:
        assert (await agent(provider).run("Tea")).artifacts == GOOD
    finally:
        provider.put_back()
    assert len(sent) == 2


@pytest.mark.parametrize("response", [
    says("No.", metadata={"ended": "refused"}), says(RIGHT[:-20], stop_reason="max_tokens"),
    says(RIGHT), says(""),
])
async def test_other_agents_work_as_before(response):
    llm = MockLLMProvider([response])
    output = await agent(llm, returns=None).run("Tea")
    assert output.text == response.text and output.artifacts == {} and output.returns is None
    assert output.metadata["stop_reason"] == response.stop_reason
    assert llm.calls[0]["system"] == "Plan it." and llm.calls[0]["answer_form"] is None


async def test_one_text_is_the_output():
    returns = AgentConfig(name="a", returns={"article": "text"}).returns
    output = await agent(MockLLMProvider([says('{"article": "# Tea"}')]), returns=returns).run("Tea")
    assert output.text == "# Tea"

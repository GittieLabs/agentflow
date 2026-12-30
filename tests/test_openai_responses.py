"""OpenAI Responses API provider."""
from __future__ import annotations

import json
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from agentflow.providers.openai_responses import OpenAIResponsesProvider
from agentflow.types import Message, Role, ToolCall, ToolResult

HI = [Message(role=Role.USER, content="Hi")]


class Item(NS):
    """Like the SDK, stores the API's `async` field under a Python-safe name."""

    def model_dump(self, mode="python", exclude_none=False, by_alias=False):
        return {
            k.rstrip("_") if by_alias else k: v
            for k, v in vars(self).items() if not (exclude_none and v is None)
        }


class FakeBadRequest(Exception):
    def __init__(self, message, param=None, code=None):
        super().__init__(message)
        self.message, self.param, self.code = message, param, code


def text_item(text):
    return Item(type="message", role="assistant", content=[NS(type="output_text", text=text)])


def call_item(arguments='{"q": "x"}', status="completed"):
    return Item(type="function_call", id="fc_1", call_id="c1", name="lookup",
                arguments=arguments, status=status, async_=False)


REASONING = Item(type="reasoning", id="rs_1", summary=[], encrypted_content="enc", status=None)


def response(*items, status="completed", reason=None, error=None):
    details = NS(reason=reason) if reason else None
    return NS(output=list(items), status=status, incomplete_details=details, error=error,
              usage=NS(input_tokens=3, output_tokens=4))


@pytest.fixture
def api():
    state = NS(requests=[], reply=response(text_item("ok")), rule=lambda kwargs: None)

    async def create(**kwargs):
        state.requests.append(kwargs)
        error = state.rule(kwargs)
        if error:
            raise error
        return state.reply

    with patch("agentflow.providers.openai_responses.openai") as sdk:
        sdk.BadRequestError = FakeBadRequest
        sdk.AsyncOpenAI.return_value = NS(responses=NS(create=create))
        state.provider = OpenAIResponsesProvider(api_key="k", model="m")
        yield state


# ── Requests ─────────────────────────────────────────────────────────────────


async def test_request_fields(api):
    tool = {"name": "lookup", "description": "Look up", "input_schema": {"type": "object"}}
    await api.provider.chat(HI, system="Be brief", tools=[tool], max_tokens=50, temperature=0.2)
    assert api.requests[0] == {
        "model": "m",
        "input": [{"role": "user", "content": "Hi"}],
        "instructions": "Be brief",
        "max_output_tokens": 50,
        "temperature": 0.2,
        "tools": [{
            "type": "function", "name": "lookup", "description": "Look up",
            "parameters": {"type": "object"}, "strict": False,
        }],
        "store": False,
        "include": ["reasoning.encrypted_content"],
    }


async def test_caller_can_override_storage(api):
    await api.provider.chat(HI, params={"store": True, "include": []})
    assert api.requests[0]["store"] is True
    assert api.requests[0]["include"] == []


async def test_caller_cannot_override_the_model(api):
    with pytest.raises(ValueError, match="model"):
        await api.provider.chat(HI, params={"model": "other"})


def _loop_messages(replay):
    call = ToolCall(id="c1", name="lookup", input={"q": "x"})
    metadata = {"replay": replay} if replay else {}
    return [
        *HI,
        Message(role=Role.ASSISTANT, content="Checking", tool_calls=[call], metadata=metadata),
        Message(role=Role.TOOL_RESULT, content="",
                tool_results=[ToolResult(tool_call_id="c1", content="found", name="lookup")]),
    ]


async def test_saved_output_is_sent_back_in_order(api):
    api.reply = response(REASONING, call_item())
    replay = json.loads(json.dumps((await api.provider.chat(HI)).replay))
    await api.provider.chat(_loop_messages(replay))
    assert api.requests[1]["input"][1:] == [
        {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "enc"},
        {"type": "function_call", "id": "fc_1", "call_id": "c1", "name": "lookup",
         "arguments": '{"q": "x"}', "status": "completed", "async": False},
        {"type": "function_call_output", "call_id": "c1", "output": "found"},
    ]


@pytest.mark.parametrize("replay", [None, {"provider": "openai_responses", "model": "other", "content": ["no"]}])
async def test_turns_from_elsewhere_are_rebuilt(api, replay):
    await api.provider.chat(_loop_messages(replay))
    assert api.requests[0]["input"][1:] == [
        {"role": "assistant", "content": "Checking"},
        {"type": "function_call", "call_id": "c1", "name": "lookup", "arguments": '{"q": "x"}'},
        {"type": "function_call_output", "call_id": "c1", "output": "found"},
    ]


# ── Responses ────────────────────────────────────────────────────────────────


async def test_text_and_usage(api):
    api.reply = response(REASONING, text_item("one "), text_item("two"))
    result = await api.provider.chat(HI)
    assert result.text == "one two"
    assert result.stop_reason == "end_turn"
    assert result.usage == {"input_tokens": 3, "output_tokens": 4}


async def test_refusal_text_is_used_when_there_is_nothing_else(api):
    api.reply = response(Item(type="message", content=[NS(type="refusal", refusal="I can't")]))
    assert (await api.provider.chat(HI)).text == "I can't"


async def test_function_call(api):
    api.reply = response(call_item())
    result = await api.provider.chat(HI)
    assert result.tool_calls == [ToolCall(id="c1", name="lookup", input={"q": "x"})]
    assert result.stop_reason == "tool_use"


@pytest.mark.parametrize("item", [call_item('{"q": "unfin'), call_item(status="incomplete")])
async def test_unusable_call_is_flagged(api, item):
    api.reply = response(item)
    assert (await api.provider.chat(HI)).tool_calls[0].error


@pytest.mark.parametrize(
    ("reason", "expected"),
    [("max_output_tokens", "max_tokens"), ("content_filter", "end_turn"), (None, "max_tokens")],
)
async def test_incomplete_response_never_asks_for_tools(api, reason, expected):
    api.reply = response(call_item(), status="incomplete", reason=reason)
    assert (await api.provider.chat(HI)).stop_reason == expected


async def test_failed_response_raises(api):
    api.reply = response(status="failed", error=NS(code="server_error", message="It broke"))
    with pytest.raises(RuntimeError, match="It broke"):
        await api.provider.chat(HI)


async def test_unsupported_temperature_is_dropped_per_effort(api):
    def rule(kwargs):
        if "temperature" in kwargs and kwargs.get("reasoning", {}).get("effort") != "none":
            return FakeBadRequest("no", param="temperature", code="unsupported_parameter")

    api.rule = rule
    await api.provider.chat(HI)
    await api.provider.chat(HI)
    assert len(api.requests) == 3
    await api.provider.chat(HI, params={"reasoning": {"effort": "none"}})
    assert "temperature" in api.requests[-1]


async def test_other_errors_are_raised(api):
    api.rule = lambda kwargs: FakeBadRequest("bad", param="input", code="invalid")
    with pytest.raises(FakeBadRequest):
        await api.provider.chat(HI)
    assert len(api.requests) == 1


@pytest.mark.parametrize("code", [None, "unsupported_parameter"])
async def test_temperature_is_dropped_whether_or_not_the_error_has_a_code(api, code):
    message = (
        "Error code: 400 - {'error': {'message': \"Unsupported parameter: 'temperature' is not "
        "supported with this model.\", 'param': 'temperature', 'code': None}}"
    )
    api.rule = lambda kw: (
        FakeBadRequest(message, param="temperature", code=code) if "temperature" in kw else None
    )
    assert (await api.provider.chat(HI)).text == "ok"


async def test_out_of_range_temperature_without_a_code_is_raised(api):
    api.rule = lambda kw: FakeBadRequest("Invalid 'temperature': too high", param="temperature")
    with pytest.raises(FakeBadRequest):
        await api.provider.chat(HI)


async def test_models_that_cannot_encrypt_reasoning_work(api):
    def rule(kwargs):
        if "temperature" in kwargs:
            return FakeBadRequest("no", param="temperature", code="unsupported_parameter")
        if "reasoning.encrypted_content" in kwargs.get("include", []):
            return FakeBadRequest("Encrypted content is not supported with this model.", param="include")

    api.rule = rule
    await api.provider.chat(HI, params={"include": ["other"]})
    assert api.requests[-1]["include"] == ["other"]
    await api.provider.chat(HI)
    assert len(api.requests) == 4  # Both remembered
    assert "include" not in api.requests[-1]


async def test_asking_for_other_output_keeps_encrypted_reasoning(api):
    await api.provider.chat(HI, params={"include": ["message.output_text.logprobs"]})
    assert set(api.requests[0]["include"]) == {
        "message.output_text.logprobs", "reasoning.encrypted_content",
    }

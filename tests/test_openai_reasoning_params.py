"""OpenAI reasoning models reject `max_tokens`, and often `temperature`."""
from __future__ import annotations

from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from agentflow.providers.openai_compat import OpenAICompatProvider
from agentflow.types import Message, Role

HI = [Message(role=Role.USER, content="Hi")]


class FakeBadRequest(Exception):
    """The fields openai.BadRequestError exposes for a 400 response."""

    def __init__(self, message, param=None, code=None):
        super().__init__(message)
        self.message, self.param, self.code = message, param, code


MAX_TOKENS_ERROR = FakeBadRequest(
    "Unsupported parameter: 'max_tokens' is not supported with this model. "
    "Use 'max_completion_tokens' instead.",
    param="max_tokens",
    code="unsupported_parameter",
)
TEMPERATURE_ERROR = FakeBadRequest(
    "Unsupported value: 'temperature' does not support 0.7 with this model. "
    "Only the default (1) value is supported.",
    param="temperature",
    code="unsupported_value",
)


@pytest.fixture
def server():
    """A provider whose fake API applies `rule(kwargs)` and records every request."""
    state = NS(requests=[], rule=lambda kwargs: None)

    async def create(**kwargs):
        state.requests.append(kwargs)
        error = state.rule(kwargs)
        if error:
            raise error
        message = NS(content="ok", tool_calls=None)
        return NS(choices=[NS(finish_reason="stop", message=message)], usage=None)

    with patch("agentflow.providers.openai_compat.openai") as sdk:
        sdk.BadRequestError = FakeBadRequest
        sdk.AsyncOpenAI.return_value = NS(chat=NS(completions=NS(create=create)))
        state.provider = OpenAICompatProvider(api_key="k", model="m")
        yield state


def reasoning_model(kwargs):
    if "max_tokens" in kwargs:
        return MAX_TOKENS_ERROR
    if "temperature" in kwargs and kwargs.get("reasoning_effort") != "none":
        return TEMPERATURE_ERROR
    return None


async def test_reasoning_model_works_with_default_settings(server):
    server.rule = reasoning_model
    result = await server.provider.chat(HI, max_tokens=500)
    assert result.text == "ok"
    assert server.requests[-1]["max_completion_tokens"] == 500
    assert "max_tokens" not in server.requests[-1]
    assert "temperature" not in server.requests[-1]


async def test_later_calls_do_not_repeat_the_rejected_request(server):
    server.rule = reasoning_model
    await server.provider.chat(HI)
    count = len(server.requests)
    await server.provider.chat(HI, max_tokens=99)
    assert len(server.requests) == count + 1
    assert server.requests[-1]["max_completion_tokens"] == 99


async def test_temperature_is_kept_for_an_effort_that_accepts_it(server):
    server.rule = reasoning_model
    await server.provider.chat(HI)
    await server.provider.chat(HI, temperature=0.2, params={"reasoning_effort": "none"})
    assert server.requests[-1]["temperature"] == 0.2


async def test_other_servers_get_the_same_request_as_before(server):
    await server.provider.chat(HI, max_tokens=500, temperature=0.3)
    assert len(server.requests) == 1
    assert server.requests[0]["max_tokens"] == 500
    assert server.requests[0]["temperature"] == 0.3
    assert "max_completion_tokens" not in server.requests[0]


async def test_caller_can_set_max_completion_tokens_directly(server):
    await server.provider.chat(HI, params={"max_completion_tokens": 9000})
    assert server.requests[0]["max_completion_tokens"] == 9000
    assert "max_tokens" not in server.requests[0]


@pytest.mark.parametrize(
    "error",
    [
        FakeBadRequest("max_tokens is too large: 999999", param="max_tokens", code="invalid_value"),
        FakeBadRequest("Invalid 'temperature'", param="temperature", code="decimal_above_max_value"),
        FakeBadRequest("Unsupported value: 'top_p'", param="top_p", code="unsupported_value"),
        FakeBadRequest("context length exceeded"),
    ],
)
async def test_other_bad_requests_are_raised_without_a_retry(server, error):
    server.rule = lambda kwargs: error
    with pytest.raises(FakeBadRequest) as caught:
        await server.provider.chat(HI)
    assert caught.value is error
    assert len(server.requests) == 1


async def test_a_server_that_keeps_rejecting_does_not_loop(server):
    server.rule = lambda kwargs: MAX_TOKENS_ERROR
    with pytest.raises(FakeBadRequest):
        await server.provider.chat(HI)
    assert len(server.requests) == 2

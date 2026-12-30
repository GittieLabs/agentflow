"""ComplexityClassifier works with any provider."""
from __future__ import annotations

import logging
import sys
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from agentflow.orchestration import ComplexityClassifier
from agentflow.providers.mock import MockLLMProvider
from agentflow.types import AgentResponse

MULTI_STEP = "Research AI agents and then write a LinkedIn post"


@pytest.mark.parametrize(("reply", "expected"), [("COMPLEX", "COMPLEX"), (" complex.\n", "COMPLEX"), ("SIMPLE", "SIMPLE")])
async def test_uses_the_supplied_provider_without_anthropic(reply, expected):
    llm = MockLLMProvider([AgentResponse(text=reply)])
    with patch.dict(sys.modules, {"anthropic": None}):
        assert await ComplexityClassifier(llm=llm).classify(MULTI_STEP) == expected
    assert llm.calls[0]["messages"][0].content == MULTI_STEP


async def test_short_single_step_message_makes_no_model_call():
    llm = MockLLMProvider([AgentResponse(text="COMPLEX")])
    assert await ComplexityClassifier(llm=llm).classify("What time is it?") == "SIMPLE"
    assert llm.calls == []


async def test_api_key_works_when_the_sdk_has_no_temperature_argument():
    seen = {}

    class Messages:
        async def create(self, *, model, max_tokens, messages, system):
            seen["model"] = model
            return NS(
                content=[NS(type="text", text="COMPLEX")],
                stop_reason="end_turn",
                usage=NS(input_tokens=1, output_tokens=1),
            )

    with patch("agentflow.providers.anthropic.anthropic") as sdk:
        sdk.BadRequestError = type("BadRequestError", (Exception,), {})
        sdk.AsyncAnthropic.return_value = NS(messages=Messages())
        assert await ComplexityClassifier("key", "some-model").classify(MULTI_STEP) == "COMPLEX"
        sdk.AsyncAnthropic.assert_called_once_with(api_key="key")
    assert seen["model"] == "some-model"


@pytest.mark.parametrize("reply", ["", "I am not sure"])
async def test_unusable_reply_is_simple_with_a_warning(reply, caplog):
    llm = MockLLMProvider([AgentResponse(text=reply)])
    with caplog.at_level(logging.WARNING, logger="agentflow.orchestration"):
        assert await ComplexityClassifier(llm=llm).classify(MULTI_STEP) == "SIMPLE"
    assert caplog.records


async def test_provider_failure_is_simple_with_a_warning(caplog):
    class Broken:
        async def chat(self, **kwargs):
            raise RuntimeError("down")

    with caplog.at_level(logging.WARNING, logger="agentflow.orchestration"):
        assert await ComplexityClassifier(llm=Broken()).classify(MULTI_STEP) == "SIMPLE"
    assert caplog.records


async def test_api_key_without_anthropic_installed_is_simple(caplog):
    with patch("agentflow.providers.anthropic.anthropic", None):
        assert await ComplexityClassifier(api_key="k").classify(MULTI_STEP) == "SIMPLE"
    assert "llm=" in caplog.text


def test_llm_and_api_key_together_are_refused():
    with pytest.raises(ValueError, match="llm"):
        ComplexityClassifier(api_key="k", llm=MockLLMProvider())

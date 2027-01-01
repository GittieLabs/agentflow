"""Asking each provider for an answer in a set form, and going on when it can't."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from agentflow import AgentConfig, MockLLMProvider
from agentflow.providers._form import accepts_form
from agentflow.results import form_of
from agentflow.types import AgentResponse
from tests.pretend_clients import (
    ADAPTERS,
    ASKED,
    PARAMS,
    TOOLS,
    BadRequest,
    Refused,
    answers,
    pretend,
    requests_made,
)

FORM = form_of(AgentConfig(name="a", returns={"title": "text"}).returns)
OTHER = form_of(AgentConfig(name="a", returns={"name": "text"}).returns)
WHERE = {
    "anthropic": {"output_config": {"format": {"type": "json_schema", "schema": FORM}}},
    "openai_responses": {"text": {"format": {
        "type": "json_schema", "name": "answer", "schema": FORM, "strict": True}}},
    "openai_compat": {"response_format": {"type": "json_schema", "json_schema": {
        "name": "answer", "schema": FORM, "strict": True}}},
    "google_genai": {"response_mime_type": "application/json", "response_json_schema": FORM},
}
everyone = pytest.mark.parametrize("name", list(ADAPTERS))


@pytest.fixture
def client():
    made = []

    def make(*args, **options):
        provider, sent = pretend(*args, **options)
        made.append(provider)
        return provider, sent

    yield make
    for provider in reversed(made):
        provider.put_back()


def settings(name, request):
    return request["config"] if name == "google_genai" else request


def has_form(name, request):
    return "title" in json.dumps({key: settings(name, request).get(key) for key in WHERE[name]})


def error(name, message="No.", status=400, param=None):
    made = (BadRequest if status == 400 and name != "google_genai" else Refused)(message, status, param)
    if name == "google_genai":
        made.code = status
    return made


async def test_other_agents_make_the_same_requests_as_before():
    before = json.loads((Path(__file__).parent / "data/requests-0.21.0.json").read_text())
    assert await requests_made() == before


@everyone
@pytest.mark.parametrize("tools", [None, TOOLS])
async def test_the_form_is_sent(name, tools, client):
    provider, sent = client(name)
    await provider.chat(ASKED, tools=tools, answer_form=FORM)
    [request] = sent
    for key, value in WHERE[name].items():
        assert settings(name, request)[key] == value
    assert bool(settings(name, request).get("tools")) is bool(tools)


@everyone
async def test_it_is_sent_beside_other_settings(name, client):
    provider, sent = client(name)
    await provider.chat(ASKED, params=PARAMS[name], answer_form=FORM)
    request = settings(name, sent[0])
    for key, value in PARAMS[name].items():
        assert request[key] == ({**value, **WHERE[name].get(key, {})} if isinstance(value, dict) else value)
    assert has_form(name, sent[0])
    assert PARAMS["anthropic"] == {"output_config": {"effort": "high"}}  # Left as it was


@pytest.mark.parametrize("name, params", [
    ("anthropic", {"output_config": {"format": {}}}), ("openai_responses", {"text": {"format": {}}}),
    ("openai_compat", {"response_format": {}}), ("google_genai", {"response_mime_type": "text/plain"}),
    ("google_genai", {"response_schema": {}}), ("google_genai", {"response_json_schema": {}}),
])
async def test_a_form_in_params_is_refused(name, params, client):
    provider, sent = client(name)
    with pytest.raises(ValueError, match="params may not override"):
        await provider.chat(ASKED, params=params, answer_form=FORM)
    assert sent == []
    await provider.chat(ASKED, params=params)  # As before, without named results


@everyone
async def test_going_on_when_the_form_is_refused(name, client):
    def reply(request):
        if has_form(name, request):
            raise error(name, "Function calling with a response mime type is unsupported")

    provider, sent = client(name, reply)
    for expected in (2, 1):  # Then it is remembered
        sent.clear()
        response = await provider.chat(ASKED, tools=TOOLS, answer_form=FORM)
        assert response.text == "Hello" and len(sent) == expected
        assert not has_form(name, sent[-1])
    for options in ({"answer_form": FORM}, {"answer_form": OTHER, "tools": TOOLS}):
        sent.clear()
        await provider.chat(ASKED, **options)
        assert has_form(name, sent[0]) or "name" in json.dumps(sent[0])


@pytest.mark.parametrize("name", ["openai_compat", "openai_responses"])
async def test_going_on_when_a_compatible_server_says_422(name, client):
    """Many local servers answer 422 to a setting that they can't take."""
    def reply(request):
        if has_form(name, request):
            raise error(name, "response_format: extra fields not permitted", 422)

    provider, sent = client(name, reply)
    for expected in (2, 1):  # Then it is remembered
        sent.clear()
        response = await provider.chat(ASKED, answer_form=FORM)
        assert response.text == "Hello" and len(sent) == expected

    provider, sent = client(name, lambda request: (_ for _ in ()).throw(error(name, "No.", 422)))
    with pytest.raises(Refused):
        await provider.chat(ASKED)
    assert len(sent) == 1


@everyone
async def test_another_mistake_in_the_request_is_reported(name, client):
    def reply(request):
        raise error(name, f"Too long {len(sent)}")

    provider, sent = client(name, reply)
    for _ in range(2):  # Nothing is remembered
        sent.clear()
        with pytest.raises(Exception, match="Too long 2"):
            await provider.chat(ASKED, answer_form=FORM)
        assert [has_form(name, request) for request in sent] == [True, False]


@everyone
@pytest.mark.parametrize("status", [401, 429, 500])
async def test_other_errors_are_not_sent_again(name, status, client):
    def reply(request):
        raise error(name, "No.", status)

    provider, sent = client(name, reply)
    with pytest.raises(Refused):
        await provider.chat(ASKED, answer_form=FORM)
    assert len(sent) == 1


@pytest.mark.parametrize("name", ["anthropic", "openai_compat", "openai_responses"])
async def test_temperature_is_dropped_first(name, client):
    def reply(request):
        if "temperature" in request:
            raise BadRequest("Unsupported parameter: temperature is deprecated", param="temperature")

    provider, sent = client(name, reply)
    await provider.chat(ASKED, answer_form=FORM)
    assert [has_form(name, request) for request in sent] == [True, True]
    assert "temperature" not in sent[-1]


@everyone
async def test_packages_that_do_not_know_about_forms(name, client):
    provider, sent = client(name, old=True)
    response = await provider.chat(ASKED, answer_form=FORM)
    assert response.text == "Hello" and not has_form(name, sent[0])


@pytest.mark.parametrize("base_url, with_tools", [
    ("http://localhost:11434/v1", False), ("https://api.openai.com.example.org/v1", False),
    ("https://api.openai.com/v1", True), ("https://eu.api.openai.com/v1", True), (None, True),
])
async def test_compatible_servers_keep_their_tools(base_url, with_tools, client, monkeypatch):
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    provider, sent = client("openai_compat", base_url=base_url)
    await provider.chat(ASKED, tools=TOOLS, answer_form=FORM)
    await provider.chat(ASKED, answer_form=FORM)
    assert [has_form("openai_compat", request) for request in sent] == [with_tools, True]


async def test_a_server_chosen_in_the_environment(client, monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:11434/v1")
    provider, sent = client("openai_compat")
    await provider.chat(ASKED, tools=TOOLS, answer_form=FORM)
    assert not has_form("openai_compat", sent[0])


@pytest.mark.parametrize("name, word, ended", [
    ("anthropic", "refusal", "refused"), ("anthropic", "schema_enforcement_failed", "wrong form"),
    ("anthropic", "stop_sequence", None),
    ("openai_compat", "refusal", "refused"), ("openai_compat", "content_filter", "refused"),
    ("openai_responses", "refusal", "refused"), ("openai_responses", "content_filter", "refused"),
    *[("google_genai", word, "refused") for word in (
        "SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII")],
    *[(name, None, None) for name in ADAPTERS],
])
async def test_why_an_answer_ended(name, word, ended, client):
    provider, _ = client(name, lambda request: answers(name, "No.", ended=word))
    response = await provider.chat(ASKED)
    assert response.metadata.get("ended") == ended
    assert response.stop_reason == "end_turn"  # As it was


async def test_a_question_that_gemini_blocks(client):
    provider, _ = client("google_genai", lambda request: answers("google_genai", blocked=True))
    assert (await provider.chat(ASKED)).metadata["ended"] == "refused"


async def test_which_providers_accept_a_form(client):
    class Old:
        async def chat(self, messages, system="", tools=None, max_tokens=1, temperature=0, params=None):
            return AgentResponse(text="")

    class Forwards:
        async def chat(self, messages, **options):
            return AgentResponse(text="")

    assert not accepts_form(Old()) and not accepts_form(Forwards())
    assert accepts_form(MockLLMProvider())
    for name in ADAPTERS:
        assert accepts_form(client(name)[0])
    llm = MockLLMProvider([AgentResponse(text="")])
    await llm.chat(ASKED, answer_form=FORM)
    assert llm.calls[0]["answer_form"] == FORM


def test_the_guide_takes_everything_that_an_agent_passes():
    guide = Path(__file__).parent.parent / "docs" / "guides" / "custom-provider.md"
    signatures = re.findall(r"async def chat\((.*?)\) ->", guide.read_text(), re.S)
    passed = ("messages", "system", "tools", "max_tokens", "temperature", "params")
    assert len(signatures) == 4
    for signature in signatures:
        assert [name for name in passed if name not in signature] == []

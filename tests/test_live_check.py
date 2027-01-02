"""The checks that people run with their own keys, here with a stand-in for the model."""
import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

from agentflow.types import AgentResponse, ToolCall

PATH = Path(__file__).parent.parent / "examples" / "live_check.py"
spec = importlib.util.spec_from_file_location("live_check", PATH)
live_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live_check)

LAMP = {"title": "Blue lamp", "verdict": "sell", "in-stock": True, "price": 24, "warranty": None,
        "colours": [{"name": "blue", "count": 3}, {"name": "white", "count": 5}]}


class Model:
    """Reads the shelf if it has tools, then answers. The first answers can be wrong."""

    def __init__(self, *first, code=None, **changes):
        self.first, self.code, self.changes = list(first), code, changes

    async def chat(self, messages, system="", tools=None, max_tokens=0, temperature=0,
                   params=None, answer_form=None):
        results = [r.content for m in messages for r in m.tool_results]
        used = {"input_tokens": 1}
        if tools and not results:
            return AgentResponse(text="", stop_reason="tool_use", tool_calls=[ToolCall("1", "find_shelf", {"item": "blue lamp"})], usage=used)
        if tools and len(results) == 1:
            shelf = results[0].split()[-1]
            return AgentResponse(text="", stop_reason="tool_use", tool_calls=[ToolCall("2", "read_shelf", {"shelf_id": shelf})], usage=used)
        if self.first:
            return AgentResponse(text=self.first.pop(0), usage=used)
        found = {"shelf": results[0].split()[-1], "code": self.code or results[1].split()[-1]} if tools else LAMP
        return AgentResponse(text=json.dumps({**found, **self.changes}), usage=used)


def checks(model):
    return live_check.Checks(model, {}, 0.7)


async def test_named_results():
    assert await checks(Model()).named_results() == "1 try, and the provider didn't refuse the form"
    assert (await checks(Model("Sure!")).named_results()).startswith("2 tries")


async def test_named_results_after_a_tool():
    assert (await checks(Model()).named_results_after_a_tool()).startswith("1 try")
    assert (await checks(Model("Sure!")).named_results_after_a_tool()).startswith("2 tries")


@pytest.mark.parametrize("changes", [{"warranty": "Two years"}, {"price": 42}, {"in-stock": False}])
async def test_a_wrong_value_is_a_failure(changes):
    with pytest.raises(AssertionError):
        await checks(Model(**changes)).named_results()


async def test_a_made_up_code_is_a_failure():
    with pytest.raises(AssertionError, match="code"):
        await checks(Model(code="12345678")).named_results_after_a_tool()


async def test_it_says_when_the_provider_refused_the_form():
    from agentflow.providers._form import RefusedForms

    model = Model()
    model._refused_forms = RefusedForms()
    model._refused_forms.add({}, None)
    assert "went on without it" in await checks(model).named_results()


def test_the_text_says_how_many_calls_it_makes():
    assert re.search(r"about 30 short\s+model calls", live_check.__doc__)


async def test_it_says_when_the_form_was_not_sent():
    model = Model()
    model._is_openai = False  # A server that only copies OpenAI's interface
    assert "wasn't sent the form" in await checks(model).named_results_after_a_tool()
    assert "didn't refuse the form" in await checks(model).named_results()


class Caller:
    """Calls the one tool it is given, then repeats what it read, or says something else."""

    def __init__(self, says=None, uses_it=True):
        self.says, self.uses_it = says, uses_it

    async def chat(self, messages, system="", tools=None, **options):
        results = [r.content for m in messages for r in m.tool_results]
        if self.uses_it and not results:
            [tool] = tools
            return AgentResponse(text="", stop_reason="tool_use", tool_calls=[
                ToolCall("1", tool["name"], {"item": "blue lamp"})])
        return AgentResponse(text=self.says or " ".join(results))


async def test_using_a_web_service():
    assert "the model never saw it" in await checks(Caller()).web_service()


async def test_a_made_up_answer_of_a_web_service_is_a_failure():
    with pytest.raises(AssertionError, match="code"):
        await checks(Caller(says="It is 12345678.")).web_service()


async def test_a_model_that_did_not_call_the_service_proves_nothing():
    with pytest.raises(live_check.Skip):
        await checks(Caller(uses_it=False, says="No idea")).web_service()


async def test_a_key_that_the_model_was_given_is_a_failure(monkeypatch):
    monkeypatch.setattr("agentflow.tools._safe.Hider.text", lambda self, text: text)
    with pytest.raises(AssertionError, match="KEY"):
        await checks(Caller()).web_service()


async def test_using_an_mcp_server():
    pytest.importorskip("mcp.server", exc_type=ImportError)
    assert "the model never saw it" in await checks(Caller()).mcp_server()


async def test_a_made_up_answer_of_an_mcp_server_is_a_failure():
    pytest.importorskip("mcp.server", exc_type=ImportError)
    with pytest.raises(AssertionError, match="code"):
        await checks(Caller(says="It is 12345678.")).mcp_server()


async def test_without_the_package_it_says_what_to_install(monkeypatch):
    monkeypatch.setitem(sys.modules, "mcp.server", None)
    with pytest.raises(live_check.NotInstalled, match="pip install"):
        await checks(Caller()).mcp_server()


async def test_a_missing_package_is_not_a_failure(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "mcp.server", None)
    monkeypatch.setitem(live_check.PROVIDERS, "pretend", (lambda **options: Caller(), "KEY", "pretend"))
    args = argparse.Namespace(provider="pretend", model=None, base_url=None, params={}, temperature=0.7)
    await live_check.run(args, "a-pretend-key")
    assert re.search(r"SKIPPED +mcp server", capsys.readouterr().out)


class Support:
    """Sorts a message, and answers it. It can sort it wrongly."""

    def __init__(self, team="billing"):
        self.team = team

    async def chat(self, messages, system="", answer_form=None, **options):
        text = json.dumps({"team": self.team}) if "Sort" in system else "We will pay it back."
        return AgentResponse(text=text, usage={"input_tokens": 1})


async def test_choosing_a_path():
    made = checks(Support())
    assert await made.choose_a_path() == "took billing, and the step for technical didn't run"
    assert made.total_tokens == 3


async def test_a_wrong_path_is_a_failure():
    with pytest.raises(AssertionError, match="technical"):
        await checks(Support("technical")).choose_a_path()


class Sorter:
    """Chooses where a message goes by its words. It can always give the same answer, or no reason."""

    def __init__(self, always=None, because="It fits."):
        self.always, self.because = always, because

    async def chat(self, messages, system="", answer_form=None, **options):
        places, asked = answer_form["properties"]["goes_to"]["enum"], messages[0].content
        words = {"charged": ("support", "refund"), "cost": ("sales", "quote")}
        found = [place for word, names in words.items() if word in asked for place in names if place in places]
        answer = {"because": self.because, "goes_to": self.always if self.always in places else (found or [places[-1]])[0]}
        return AgentResponse(text=json.dumps(answer), usage={"input_tokens": 1})


async def test_asking_the_project():
    made = checks(Sorter())
    assert await made.ask_the_project() == "three messages went where they should, with reasons"
    assert made.total_tokens == 5


@pytest.mark.parametrize("model, said", [(Sorter(always="sales"), "sales"), (Sorter(because=None), "reason")])
async def test_going_to_the_wrong_place_is_a_failure(model, said):
    with pytest.raises(AssertionError, match=said):
        await checks(model).ask_the_project()

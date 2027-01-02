"""Reading a project's domains, and what is wrong with them."""
from __future__ import annotations

import pytest

from agentflow.project import Project, models
from agentflow.project.asking import Place
from agentflow.project.checks import inspect_project
from agentflow.project.python_files import load_python
from agentflow.project.settings import load_settings
from tests.asking_example import EXAMPLE, ROUTER, SALES, STYLE, SUPPORT, agent, workflow, write

KEY = {"GEMINI_API_KEY": "secret-gemini-key", "ANTHROPIC_API_KEY": "secret-claude-key"}
AGENTS = "context/agents/"


@pytest.fixture(autouse=True)
def outside(monkeypatch):
    monkeypatch.setattr(models, "is_installed", lambda provider_type: True)
    for name, value in KEY.items():
        monkeypatch.setenv(name, value)


@pytest.fixture
def look(tmp_path):
    def run(changes=None, env=KEY, running=True, variables=None):
        write(tmp_path, changes)
        settings, problems = load_settings(tmp_path)
        return inspect_project(
            tmp_path, settings, load_python(tmp_path), env, running=running, extra_tools=None,
            extra_handlers=None, variables=variables, settings_problems=problems)

    return run


def support(old, new):
    assert old in EXAMPLE[SUPPORT]
    return {SUPPORT: EXAMPLE[SUPPORT].replace(old, new)}


def test_the_example_has_no_problems(look):
    found = look()
    assert found.problems == [] and list(found.domains) == ["sales", "support"]


RULE = "fallback: answer\nroutingRules:\n  - {if: %s, routeTo: %s}\n"


@pytest.mark.parametrize("changes, severity, setting, message", [
    (support("[refund, answer]", "[refnud, answer]"), "warning", "agents",
     "There is no agent called 'refnud', so it can't be chosen."),
    (support("[repair]", "[repairs]"), "warning", "workflows",
     "There is no workflow called 'repairs', so it can't be chosen."),
    (support("agents: [refund, answer]\nworkflows: [repair]\n", ""), "error", "agents", "This domain has nothing in it."),
    ({AGENTS + "refund.prompt.md": agent("refund")}, "warning", "agents",
     "'refund' has no description, so a model only has its name to go by."),
    (support("fallback: answer", "fallback: nobody"), "warning", "fallback",
     "There is no agent or workflow called 'nobody'."),
    (support("description: Payments, repairs and questions\n", ""), "warning", "description",
     "This domain has no description, so a model only has its name to go by."),
    ({ROUTER: "---\nfallback: direct\n---\n"}, "warning", "fallback",
     "'direct' is for Python applications. Here it means that nobody answers."),
    ({ROUTER: "---\nname: router\n---\n"}, "warning", "fallback", "Nothing says who answers if nothing fits."),
    (support("agents:", "Agents:\n  - x\nagents:"), "warning", "Agents", "'Agents' isn't a setting, so it would be ignored."),
    (support("fallback: answer\n", "fallback: answer\nllmModel: x\n"), "warning", "llmModel", "'llmModel' isn't a setting"),
    (support("fallback: answer\n", RULE % ('"channel == \'voice\'"', "refund")), "warning", "routingRules.0",
     "This rule uses 'channel', which only an application knows, so it is skipped."),
    (support("fallback: answer\n", RULE % ("message has refund", "refund")), "warning", "routingRules.0",
     "This rule can't be read, so it is skipped."),
    (support("fallback: answer\n", RULE % ('"\'x\' in message"', "nowhere")), "warning", "routingRules.0",
     "This rule leads to 'nowhere', which isn't here, so it is skipped."),
    (support("[shared/how-we-speak.context.md]", "[shared/how.context.md]"), "warning", "contextFiles",
     "There is no context file called 'shared/how.context.md'."),
    (support("agents: [refund, answer]", "agents: refund"), "error", "agents", ""),
    (support("name: support", "name: [support"), "error", None, ""),
    ({"context/domains/two.domain.md": EXAMPLE[SUPPORT]}, "error", "name",
     "The domain 'support' is also defined in context/domains/support.domain.md."),
])
def test_one_mistake(look, changes, severity, setting, message):
    found = look(changes)
    [problem] = found.problems
    assert (problem.severity, problem.setting) == (severity, setting)
    assert problem.message.startswith(message) and problem.fix
    assert problem in found.problems_for_asking()
    assert found.problems_for("agent", "quote") == found.problems_for("workflow", "repair") == []


def test_without_a_router_nobody_answers_what_fits_nothing(look):
    [problem] = look({ROUTER: None}).problems
    assert (problem.severity, problem.file) == ("warning", None)
    assert problem.message == "Nothing says who answers if nothing fits."


def test_neither_of_two_domains_with_one_name_is_used(look):
    found = look({"context/domains/two.domain.md": EXAMPLE[SUPPORT]})
    assert list(found.domains) == ["sales"] and len(found.domain_files["support"]) == 2


# ── What there is to choose from ─────────────────────────────────────────────


def test_the_levels(look):
    found = look()
    top = found.top_level()
    answer = Place("agent", "answer", "Answers anything else")
    assert top.places == [
        Place("domain", "sales", "Prices and orders"),
        Place("domain", "support", "Payments, repairs and questions")]
    assert (top.otherwise, top.model, top.rules) == (answer, ("google", "gemini-x"), [])
    inner = found.level_in("support")
    assert [place.name for place in inner.places] == ["refund", "answer", "repair"]
    assert inner.otherwise == answer and "late delivery" in inner.instructions
    assert found.level_in("sales").otherwise == answer  # The first level's


@pytest.mark.parametrize("fallback", ["direct", "nobody"])
def test_a_domain_without_its_own_uses_the_first_levels(look, fallback):
    changes = support("fallback: answer", f"fallback: {fallback}")
    changes[ROUTER] = "---\nfallback: repair\n---\n"
    found = look(changes)
    assert found.level_in("support").otherwise == Place("workflow", "repair", "Mends what is broken")
    assert [problem.message for problem in found.problems] == (
        [] if fallback == "direct" else ["There is no agent or workflow called 'nobody'."])


def test_rules_that_can_be_used(look):
    found = look({
        ROUTER: "---\nfallback: answer\nroutingRules:\n  - {if: \"'hi' in message\", routeTo: direct}\n"
                "  - {if: \"channel == 'x'\", routeTo: sales}\n  - {if: \"'price' in message\", routeTo: sales}\n---\n",
        **support("fallback: answer\n", RULE % ('"\'broken\' in message or \'late\' in message"', "repair"))})
    assert [(condition, place and place.name) for condition, place in found.top_level().rules] == [
        ("'hi' in message", None), ("'price' in message", "sales")]
    assert [place.name for _, place in found.level_in("support").rules] == ["repair"]


def test_an_agent_and_a_workflow_with_one_name(look):
    found = look({
        "context/workflows/refund.workflow.md": workflow("refund", "Refunds many", "refund"),
        **support("workflows: [repair]", "workflows: [refund]"),
        ROUTER: "---\nfallback: refund\n---\n"})
    assert [place.kind for place in found.level_in("support").places] == ["agent", "agent", "workflow"]
    assert found.top_level().otherwise is None
    [problem] = found.problems
    assert problem.message == "'refund' is both an agent and a workflow, so this isn't used."


def test_which_model_chooses(look):
    found = look({ROUTER: "---\nfallback: answer\nrouterModel: small\n---\n",
                  **support("fallback: answer\n", "fallback: answer\nrouterModel: tiny\nrouterTemperature: 0.5\n")})
    assert found.top_level().model == ("google", "small")
    assert (found.level_in("support").model, found.level_in("support").temperature) == (("google", "tiny"), 0.5)
    assert found.level_in("sales").model == ("google", "gemini-x")
    assert look({ROUTER: "---\nfallback: answer\nllmFallback: false\n---\n"}).top_level().model is None


def test_no_model_was_chosen(look):
    own = {name: text.replace("---\nname", "---\nprovider: google\nmodel: g\nname", 1)
           for name, text in EXAMPLE.items() if name.startswith(AGENTS)}
    found = look({"agentflow.yaml": "name: Shop\n", **own})
    assert {problem.message for problem in found.problems} == {"Nothing says which model chooses."}
    assert {problem.severity for problem in found.problems} == {"error"}
    assert found.problems_for("agent", "quote") == []
    # One that isn't asked isn't needed
    found = look({"agentflow.yaml": "name: Shop\n", **own, SALES: None, SUPPORT: None, ROUTER: EXAMPLE[ROUTER]})


def test_the_key_of_the_model_that_chooses(look):
    own = {name: text.replace("---\nname", "---\nprovider: anthropic\nmodel: c\nname", 1)
           for name, text in EXAMPLE.items() if name.startswith(AGENTS)}
    found = look(own, env={"ANTHROPIC_API_KEY": "secret-claude-key"})
    [problem] = found.problems_for_asking()
    assert problem.setting == "GEMINI_API_KEY" and problem.severity == "error"
    assert found.problems_for("agent", "quote") == []


def test_values_that_shared_text_of_a_domain_needs(look):
    found = look({STYLE: "Speak {{language}}."})
    _, config, prompt = found.agents["refund"]
    assert found.names_used(config, prompt) == set()
    assert found.names_used(config, prompt, "support") == {"language"}
    assert found.names_used(config, prompt, "sales") == set()


def test_files_that_choosing_uses(look):
    found = look()
    assert [(each.kind, each.name) for each in found.files_for_asking("support")] == [
        ("router", "router"), ("domain", "support"), ("text", "shared/how-we-speak.context.md")]
    assert [each.kind for each in found.files_for_asking(None)] == ["router"]


# ── Projects without domains ─────────────────────────────────────────────────


@pytest.mark.parametrize("router", ["---\nrules: 7\n---\n", "---\nbad: [\n---\n", "---\nfallback: nobody\n---\n"])
def test_a_router_alone_belongs_to_an_application(look, router):
    found = look({SALES: None, SUPPORT: None, ROUTER: router})
    [problem] = found.problems
    assert problem.message == "This file isn't used when running a project."
    assert found.top_level() is None


# ── Showing them ─────────────────────────────────────────────────────────────


def test_describing_domains(tmp_path):
    described = Project(write(tmp_path)).describe()
    sales, support = described.domains
    assert (support.name, support.description, support.address, support.file) == (
        "support", "Payments, repairs and questions", "support", SUPPORT)
    assert support.members == [
        {"kind": "agent", "name": "refund"}, {"kind": "agent", "name": "answer"},
        {"kind": "workflow", "name": "repair"}]
    assert support.otherwise == {"kind": "agent", "name": "answer"} and sales.otherwise is None
    assert described.asking.problems == [] and described.asking.has_router
    assert described.asking.otherwise == {"kind": "agent", "name": "answer"}


def test_describing_mistakes(tmp_path):
    write(tmp_path, {"context/domains/two.domain.md": EXAMPLE[SUPPORT], SALES: "---\nname: [\n---\n"})
    described = Project(tmp_path).describe()
    assert [(each.name, each.address, each.same_name) for each in described.domains] == [
        ("sales", "sales", []), ("support", SUPPORT, ["context/domains/two.domain.md"]),
        ("support", "context/domains/two.domain.md", [SUPPORT])]
    assert all(each.problems for each in (described.domains[0], described.domains[2]))
    assert any(problem.severity == "error" for problem in described.asking.problems)


def test_a_project_without_domains_is_described_as_before(tmp_path):
    described = Project(write(tmp_path, {SALES: None, SUPPORT: None})).describe()
    assert described.domains == [] and described.asking is None

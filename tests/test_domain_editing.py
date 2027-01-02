"""Making and changing domains, and where messages go."""
from __future__ import annotations

import random

import pytest

from agentflow import Project
from agentflow.project import models
from agentflow.project.domain_form import read_rules, write_rules
from agentflow.project.editing import Changed, Edit, NotThere, Start
from agentflow.project.saving import NotSaved
from agentflow.router.rules import RuleEvaluator
from tests.asking_example import EXAMPLE, ROUTER, SALES, SUPPORT, agent, workflow, write

SECRET = "sk-very-secret-value"
COMMENTED = """---
# Ours
name: support   # never rename
description: Payments, repairs and questions  # shown to the model
agents:
  # Money
  - refund   # asks first
  - answer
workflows:
  - repair   # slow
contextFiles:
  - shared/how-we-speak.context.md  # tone
routingRules:
  # Money again
  - if: "'refund' in message"   # often
    routeTo: refund
  # Things
  - if: "'broken' in message or 'late' in message"
    routeTo: repair   # slow too
  - {if: "channel == 'voice'", routeTo: answer}  # the phone application
fallback: answer  # everything else
routerTemperature: 0.5
---
Be quick.
"""
ROUTED = """---
routingRules:
  - if: "'price' in message"  # sales people
    routeTo: sales
fallback: answer  # always
---
"""


@pytest.fixture(autouse=True)
def outside(monkeypatch):
    monkeypatch.setattr(models, "is_installed", lambda kind: True)
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)


@pytest.fixture
def make(tmp_path):
    return lambda changes=None: Project(write(tmp_path, changes)).editor


def edit(editor, kind, name, /, **changes):
    start = Start("file", name)
    return Edit(kind, start, editor.open(kind, start).hash, changes)


def preview(editor, kind, name, /, **changes):
    return editor.preview(edit(editor, kind, name, **changes))


def lines(found, file=None):
    """The lines that go and come, in one file or the only one."""
    [change] = [each for each in found.files if file in (None, each.file)]
    return [(how, line) for how, line in change.lines if how in ("removed", "added")]


def errors(found):
    return [(p.setting, p.message) for p in found.problems if p.severity == "error"]


def row(words, goes_to, was=None, written=None):
    return {"was": was, "words": words, "goes_to": goes_to, "written": written}


def members(*names, workflows=()):
    return [*({"kind": "agent", "name": n} for n in names), *({"kind": "workflow", "name": n} for n in workflows)]


# ── Rules ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("condition, words", [
    ("'refund' in message", ["refund"]),
    ("\"refund\" in message or 'money back' in message", ["refund", "money back"]),
    ("'a' in message and 'b' in message", None),
    ("channel == 'voice'", None),
    ("'x' in subject", None),
    ("\"can't\" in message", ["can't"]),
])
def test_which_rules_the_form_can_show(condition, words):
    [shown] = read_rules([{"if": condition, "routeTo": "x"}])
    assert (shown["words"], shown["written"]) == ((words, None) if words else ([], condition))


def test_words_come_back_as_they_were_typed():
    dice = random.Random(26)
    parts = ["or", "and", " or ", " and ", "(", "]", "é", "Ω", "in message", "a", "b", ",", '"', "#", ":", " "]
    for _ in range(2000):
        words = list(dict.fromkeys(
            word for word in ("".join(dice.choices(parts, k=dice.randint(1, 4))).strip()
                              for _ in range(dice.randint(1, 4))) if word))
        if not words:
            continue
        rules = write_rules([row(words, "x")], [])
        assert read_rules(rules)[0]["words"] == words
        assert RuleEvaluator().eval_expr(rules[0]["if"], {"message": f"so {words[-1]} it is"})


# ── Opening ──────────────────────────────────────────────────────────────────


def test_what_the_form_shows(make):
    found = make({SUPPORT: COMMENTED}).open("domain", Start("file", "support"))
    assert found.values == {
        "name": "support", "description": "Payments, repairs and questions",
        "members": members("refund", "answer", workflows=["repair"]),
        "context_files": ["shared/how-we-speak.context.md"],
        "rules": [row(["refund"], "refund", 0), row(["broken", "late"], "repair", 1),
                  row([], "answer", 2, "channel == 'voice'")],
        "fallback": "answer", "body": "Be quick.",
    }
    assert found.others == {"routerTemperature": 0.5} and found.locked == {}
    assert [(use.kind, use.name) for use in found.used_by] == []


def test_the_router(make):
    found = make({ROUTER: ROUTED}).open("router", Start("file", "router"))
    assert (found.name, found.file) == ("router", ROUTER)
    assert found.values == {
        "rules": [row(["price"], "sales", 0)], "fallback": "answer", "ask_a_model": True, "body": ""}


def test_without_a_router(make):
    with pytest.raises(NotThere):
        make({ROUTER: None}).open("router", Start("file", "router"))


def test_direct_is_nobody_in_particular(make):
    found = make({ROUTER: "---\nfallback: direct\n---\n"}).open("router", Start("file", "router"))
    assert found.values["fallback"] is None


def test_used_by(make):
    editor = make({ROUTER: ROUTED, SUPPORT: COMMENTED})

    def users(kind, name):
        return [(use.kind, use.name) for use in editor.open(kind, Start("file", name)).used_by]

    assert users("agent", "answer") == [("workflow", "repair"), ("domain", "support"), ("router", "router")]
    assert users("workflow", "repair") == [("domain", "support")]
    assert users("text", "shared/how-we-speak.context.md") == [("agent", "plan"), ("domain", "support")]
    assert users("domain", "sales") == [("router", "router")]


def test_what_there_is_to_choose_from(make):
    found = make().choices()
    assert (found.domains, found.workflows) == (["sales", "support"], ["big-order", "repair"])


# ── Changing, with comments ──────────────────────────────────────────────────


@pytest.mark.parametrize("changes, expected", [
    ({"members": members("refund", "answer", "quote", workflows=["repair"])}, [("added", "  - quote")]),
    ({"members": members("refund", workflows=["repair"]), "rules": [
        row(["refund"], "refund", 0), row(["broken", "late"], "repair", 1)]}, [
        ("removed", "  - answer"),
        ("removed", "  - {if: \"channel == 'voice'\", routeTo: answer}  # the phone application")]),
    ({"members": members("refund", "answer", workflows=["repair", "big-order"])}, [("added", "  - big-order")]),
    ({"description": "Help"}, [
        ("removed", "description: Payments, repairs and questions  # shown to the model"),
        ("added", "description: Help  # shown to the model")]),
    ({"fallback": "refund"}, [
        ("removed", "fallback: answer  # everything else"), ("added", "fallback: refund  # everything else")]),
    ({"fallback": None}, [("removed", "fallback: answer  # everything else")]),
    ({"router_model": "small"}, [("added", "routerModel: small")]),
])
def test_only_what_was_changed_changes(make, changes, expected):
    found = preview(make({SUPPORT: COMMENTED}), "domain", "support", **changes)
    assert not found.blocked and lines(found) == expected


def test_members_change_places(make):
    found = preview(make({SUPPORT: COMMENTED}), "domain", "support",
                    members=members("answer", "refund", workflows=["repair"]))
    assert sorted(lines(found)) == [("added", "  - answer"), ("removed", "  - answer")]


def test_changing_rules_keeps_the_comments(make, tmp_path):
    editor = make({SUPPORT: COMMENTED})
    now = editor.open("domain", Start("file", "support")).values["rules"]

    def after(rules):
        return lines(preview(editor, "domain", "support", rules=rules))

    assert after([*now, row(["thanks"], "answer")]) == [
        ("added", "  - if: '\"thanks\" in message'"), ("added", "    routeTo: answer")]
    assert after([{**now[0], "words": ["refund", "money"]}, *now[1:]]) == [
        ("removed", "  - if: \"'refund' in message\"   # often"),
        ("added", "  - if: '\"refund\" in message or \"money\" in message'   # often")]
    assert after([now[0], {**now[1], "goes_to": "answer"}, now[2]]) == [
        ("removed", "    routeTo: repair   # slow too"), ("added", "    routeTo: answer   # slow too")]
    moved = after([now[1], now[0], now[2]])
    assert sorted(line for how, line in moved if how == "added") == sorted(
        line for how, line in moved if how == "removed")
    gone = after([now[1], now[2]])
    assert all(how == "removed" for how, _ in gone) and len(gone) in (2, 3)


def test_settings_keep_the_names_they_have(make):
    text = COMMENTED.replace("contextFiles", "context_files").replace("routingRules", "routing_rules")
    editor = make({SUPPORT: text, "context/shared/more.context.md": "More."})
    now = editor.open("domain", Start("file", "support")).values
    found = preview(editor, "domain", "support", rules=now["rules"][1:],
                    context_files=["shared/how-we-speak.context.md", "shared/more.context.md"])
    assert not any("contextFiles" in line or "routingRules" in line for _, line in lines(found))
    assert ("added", "  - shared/more.context.md") in lines(found)


def test_an_agent_and_a_workflow_with_one_name(make):
    editor = make({"context/workflows/refund.workflow.md": workflow("refund", "Many", "refund")})
    found = preview(editor, "domain", "support", members=members("refund", "answer", workflows=["repair", "refund"]))
    assert not found.blocked
    found = preview(editor, "domain", "support", fallback="refund")
    assert not found.blocked  # Only the agent is in the domain
    found = preview(editor, "router", "router", fallback="refund")
    assert errors(found) == [
        ("fallback", "An agent and a workflow are both called 'refund'. Rename one of them first.")]


# ── Mistakes ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("changes, setting, message", [
    ({"rules": [row([], "answer")]}, "rules.0.words", "Add a word to look for."),
    ({"rules": [row(["a", " "], "answer")]}, "rules.0.words", "Add a word to look for."),
    ({"rules": [row(["a", "A"], "answer")]}, "rules.0.words", "“A” is here twice."),
    ({"rules": [row(["can't", "late"], "answer")]}, "rules.0.words", "Give “can't” a rule of its own."),
    ({"rules": [row(["say \"can't\""], "answer")]}, "rules.0.words",
     "“say \"can't\"” has both kinds of quote mark. Use a part without them."),
    ({"rules": [row(["a\nb"], "answer")]}, "rules.0.words", "Keep each word on one line."),
    ({"rules": [row(["a"], "")]}, "rules.0.goes_to", "Choose where it goes."),
    ({"rules": [row(["a"], "quote")]}, "rules.0.goes_to", "'quote' isn't in this domain."),
    ({"rules": [row([SECRET], "answer")]}, "rules.0.words",
     "This contains one of the project's API keys. Remove it."),
    ({"rules": "x"}, "rules", "This change couldn't be read."),
    ({"rules": [row(["a"], "answer", 5)]}, "rules", "This change couldn't be read."),
    ({"fallback": "nobody"}, "fallback", "There is no agent or workflow called 'nobody'."),
    ({"members": [*members("refund", "answer", "nobody", workflows=["repair"])]}, "members",
     "There is no agent called 'nobody'."),
    ({"members": members("refund", "refund")}, "members", "This is chosen twice."),
    ({"members": [{"kind": "tool", "name": "x"}]}, "members", "This change couldn't be read."),
    ({"context_files": ["shared/x.context.md"]}, "context_files",
     "There is no shared text called 'shared/x.context.md'."),
    ({"name": "sales"}, "name", "Another domain has this name."),
    ({"description": f"x {SECRET}"}, "description", "This contains one of the project's API keys. Remove it."),
])
def test_what_is_refused(make, changes, setting, message):
    found = preview(make(), "domain", "support", **changes)
    assert found.blocked and errors(found) == [(setting, message)]


def test_removing_a_member_that_a_rule_leads_to(make):
    found = preview(make({SUPPORT: COMMENTED}), "domain", "support", members=members("answer", workflows=["repair"]))
    assert errors(found) == [("rules.0.goes_to", "'refund' isn't in this domain.")]


def test_an_empty_domain(make):
    found = preview(make(), "domain", "sales", members=[])
    assert found.blocked and errors(found) == [("members", "This domain has nothing in it.")]


def test_problems_are_at_their_fields(make):
    text = COMMENTED.replace("- answer\n", "- answer\n  - gone\n")
    found = make({SUPPORT: text}).open("domain", Start("file", "support"))
    assert sorted(problem.setting for problem in found.problems) == ["members", "rules.2"]


def test_an_old_mistake_does_not_stop_another_change(make):
    text = COMMENTED.replace("- answer\n", "- answer\n  - gone\n").replace(
        "routeTo: refund", "routeTo: gone").replace("fallback: answer", "fallback: gone")
    editor = make({SUPPORT: text})
    assert not preview(editor, "domain", "support", description="New").blocked
    now = editor.open("domain", Start("file", "support")).values
    assert not preview(editor, "domain", "support", rules=[*now["rules"], row(["x"], "answer")]).blocked
    assert not preview(editor, "domain", "support", members=[*now["members"], *members("quote")]).blocked


def test_no_model_does_not_stop_making_a_domain(make):
    editor = make({"agentflow.yaml": "name: Shop\n", SALES: None, SUPPORT: None})
    found = editor.preview(Edit("domain", Start("new"), None, {"name": "x", "members": members("quote", "answer")}))
    assert not found.blocked and "Nothing says which model chooses." in str(found.problems)
    assert not found.asks


def test_someone_elses_change(make, tmp_path):
    editor = make()
    mine = edit(editor, "domain", "support", description="Mine")
    (tmp_path / SUPPORT).write_text(EXAMPLE[SUPPORT] + "More.")
    with pytest.raises(Changed):
        editor.save(mine)


# ── Making them ──────────────────────────────────────────────────────────────


def test_making_the_first_domain_and_the_router(make, tmp_path):
    editor = make({SALES: None, SUPPORT: None, ROUTER: None})
    first = Edit("domain", Start("new"), None, {
        "name": "Support", "description": "Payments", "members": members("refund", "answer", workflows=["repair"]),
        "rules": [row(["can't"], "repair")], "body": "Be quick."})
    found = editor.preview(first)
    assert (found.name, found.blocked, found.asks) == ("Support", False, True)
    assert editor.save(first) == "Support"
    assert (tmp_path / "context/domains/support.domain.md").read_text() == """---
name: Support
description: Payments
agents: [refund, answer]
workflows: [repair]
routingRules:
  - if: '"can''t" in message'
    routeTo: repair
---

Be quick.
"""
    assert editor.save(Edit("router", Start("new"), None, {"fallback": "answer", "ask_a_model": False})) == "router"
    assert editor.open("router", Start("file", "router")).values == {
        "rules": [], "fallback": "answer", "ask_a_model": False, "body": ""}
    with pytest.raises(Changed):  # Someone else made one meanwhile
        editor.preview(Edit("router", Start("new"), None, {"fallback": "answer"}))


def test_asking_can_be_tried_with_an_edit(make):
    editor = make()
    assert preview(editor, "domain", "support", description="x").asks
    assert preview(editor, "router", "router", body="x").asks
    assert not preview(editor, "agent", "answer", body="x").asks


async def test_where_it_goes_with_an_edit(make, monkeypatch):
    editor = make()
    rule = edit(editor, "router", "router", rules=[row(["money"], "sales")])
    sales = edit(editor, "domain", "sales", rules=[row(["money"], "quote")])
    async with editor._project as project:
        from agentflow.project import project as project_module
        from tests.pretend import FakeModel

        monkeypatch.setattr(project_module, "create_provider",
                            lambda *args: FakeModel(lambda *sent: '{"goes_to": "big-order"}'))
        where = await project.where("money", edit=rule)
        assert [(step["name"], step["how"]) for step in where.steps] == [("sales", "rule"), ("big-order", "model")]
        assert sales and where.problem is None


# ── Renaming ─────────────────────────────────────────────────────────────────


def test_renaming_an_agent_changes_what_names_it(make):
    found = preview(make({SUPPORT: COMMENTED, ROUTER: ROUTED}), "agent", "answer", name="helper")
    assert not found.blocked
    assert lines(found, SUPPORT) == [
        ("removed", "  - answer"), ("added", "  - helper"),
        ("removed", "  - {if: \"channel == 'voice'\", routeTo: answer}  # the phone application"),
        ("removed", "fallback: answer  # everything else"),
        ("added", "  - {if: \"channel == 'voice'\", routeTo: helper}  # the phone application"),
        ("added", "fallback: helper  # everything else")]
    assert lines(found, ROUTER) == [
        ("removed", "fallback: answer  # always"), ("added", "fallback: helper  # always")]


def test_renaming_the_others(make):
    editor = make({SUPPORT: COMMENTED, ROUTER: ROUTED})
    found = preview(editor, "workflow", "repair", name="mend")
    assert [line for how, line in lines(found, SUPPORT) if how == "added"] == [
        "  - mend   # slow", "    routeTo: mend   # slow too"]
    found = preview(editor, "text", "shared/how-we-speak.context.md", name="tone")
    assert ("added", "  - shared/tone.context.md  # tone") in lines(found, SUPPORT)
    found = preview(editor, "domain", "sales", name="shop")
    assert lines(found, ROUTER) == [("removed", "    routeTo: sales"), ("added", "    routeTo: shop")]
    assert not found.blocked


def test_an_application_with_a_router_and_no_domains(make):
    router = "---\nroutingRules:\n  - {if: \"channel == 'x'\", routeTo: repair}\n---\n"
    editor = make({SALES: None, SUPPORT: None, ROUTER: router})
    found = preview(editor, "workflow", "repair", name="mend")
    assert not found.blocked and len(lines(found, ROUTER)) == 2


def test_the_other_kind_keeps_its_name(make):
    both = {"context/workflows/refund.workflow.md": workflow("refund", "Many", "answer")}
    editor = make({**both, SUPPORT: COMMENTED.replace("- repair   # slow\n", "- repair   # slow\n  - refund\n").replace(
        "- if: \"'refund' in message\"   # often\n    routeTo: refund\n", "- {if: \"'z' in message\", routeTo: answer}\n")})
    found = preview(editor, "workflow", "refund", name="refunds")
    assert not found.blocked and lines(found, SUPPORT) == [("removed", "  - refund"), ("added", "  - refunds")]


def test_a_name_that_could_mean_either(make):
    both = {"context/workflows/refund.workflow.md": workflow("refund", "Many", "answer")}
    editor = make({**both, ROUTER: "---\nfallback: refund\n---\n"})
    found = preview(editor, "agent", "refund", name="refunds")
    assert errors(found) == [("name", f"{ROUTER} mentions this name, and has to be edited by hand.")]


def test_a_setting_of_an_application_that_names_it(make):
    editor = make({SUPPORT: EXAMPLE[SUPPORT].replace("fallback:", "escalate_to: refund\nfallback:")})
    assert preview(editor, "agent", "refund", name="refunds").blocked


def test_one_domain_of_two_with_an_agent_changed_meanwhile(make, tmp_path):
    shared = EXAMPLE[SALES].replace("[quote]", "[quote, answer]")
    editor = make({SALES: shared})
    found = preview(editor, "agent", "answer", name="helper")
    assert {change.file for change in found.files} >= {SALES, SUPPORT, ROUTER}
    found = preview(editor, "domain", "sales", members=members("quote", workflows=["big-order"]))
    assert [change.file for change in found.files] == [SALES]


# ── Deleting and going back ──────────────────────────────────────────────────


@pytest.mark.parametrize("kind, name, file", [
    ("agent", "refund", SUPPORT), ("workflow", "repair", SUPPORT), ("domain", "sales", ROUTER),
])
def test_what_is_used_is_not_deleted(make, kind, name, file):
    editor = make({ROUTER: ROUTED})
    with pytest.raises(NotSaved, match=file):
        editor.delete(kind, name, editor.open(kind, Start("file", name)).hash)


def test_deleting_a_domain_leaves_what_was_in_it(make, tmp_path):
    editor = make()
    editor.delete("domain", "support", editor.open("domain", Start("file", "support")).hash)
    assert not (tmp_path / SUPPORT).exists() and (tmp_path / "context/agents/refund.prompt.md").exists()
    [kept] = editor.deleted()
    assert (kept.kind, kept.name) == ("domain", "support")
    assert editor.save(Edit("domain", Start("version", version=kept.id), None)) == "support"
    assert (tmp_path / SUPPORT).read_text() == EXAMPLE[SUPPORT]


def test_versions_of_the_router(make, tmp_path):
    editor = make()
    editor.save(edit(editor, "router", "router", fallback="repair"))
    [kept] = editor.versions("router", "router")
    assert (kept.kind, kept.name) == ("router", "router")
    now = editor.open("router", Start("file", "router")).hash
    editor.save(Edit("router", Start("version", version=kept.id), now))
    assert (tmp_path / ROUTER).read_text() == EXAMPLE[ROUTER]


def test_copying_a_domain(make):
    editor = make({SUPPORT: COMMENTED})
    found = editor.preview(Edit("domain", Start("copy", "support"), None, {"name": "help"}))
    assert (found.name, found.blocked) == ("help", False)
    assert found.files[0].file == "context/domains/help.domain.md"


def test_an_agent_file_called_router(make):
    """Only the one in the context folder says where messages go."""
    editor = make({"context/agents/router.prompt.md": agent("router", "Routes", "", "Route.")})
    editor.save(edit(editor, "agent", "router", body="Route it."))
    assert editor.versions("agent", "router")[0].kind == "agent"


def test_the_shared_text_of_a_domain_cannot_be_deleted(make):
    editor = make({"context/agents/plan.prompt.md": agent("plan", "Plans")})
    name = "shared/how-we-speak.context.md"
    with pytest.raises(NotSaved, match=SUPPORT):
        editor.delete("text", name, editor.open("text", Start("file", name)).hash)


# ── What can't be changed by itself ──────────────────────────────────────────


def warnings(found):
    return [(each.file, each.message) for each in found.problems if each.severity == "warning" and "mention" in each.message]


def test_instructions_that_still_have_an_old_name(make):
    router = "---\nfallback: answer\n---\nSend anything about sales to sales.\n"
    editor = make({ROUTER: router})
    assert warnings(preview(editor, "workflow", "repair", name="mend")) == [
        (SUPPORT, "support's instructions mention repair. If that means this one, change it by hand.")]
    assert warnings(preview(editor, "domain", "sales", name="shop")) == [
        (ROUTER, "The instructions in Where messages go mention sales. If that means this one, change it by hand.")]
    assert warnings(preview(editor, "agent", "refund", name="refunds")) == []
    assert warnings(preview(editor, "workflow", "repair", description="Mends")) == []


@pytest.mark.parametrize("wrong", ["agents: 5", "agents: refund", "agents: {refund: 1}"])
def test_a_wrong_setting_in_a_domain_does_not_stop_other_edits(make, wrong):
    editor = make({SALES: f"---\nname: sales\ndescription: x\n{wrong}\n---\n"})
    for kind, name in (("agent", "quote"), ("agent", "refund"), ("workflow", "repair"), ("domain", "support"), ("domain", "sales")):
        assert editor.open(kind, Start("file", name)).name == name

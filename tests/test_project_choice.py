"""A project with a choice: what is shown of it, and what a run keeps."""
from __future__ import annotations

import json

import pytest

from agentflow import cli, events
from agentflow.project import models
from tests.pretend import SECRET, plainly, workflow
from tests.test_project_run import make, outside, run  # noqa: F401

SORTER = {"context/agents/sorter.prompt.md": "---\nname: sorter\nreturns:\n  team: {kind: choice, choices: [billing, technical]}\n"
                                             "  note: {kind: text, optional: true}\n---\nSORTER"}
WHICH = ("id: which, choose: first, paths: [{when: [{value: sort.artifacts.team, is: billing}], to: refund}, "
         "{name: Hard, when: [{value: sort.artifacts.note, contains: '-'}], to: [look_up, tell]}], otherwise: ")
STEPS = ("id: refund, agent: writer, inputs: {message: __initial__.text}, next: reply",
         "id: look_up, agent: checker, inputs: {message: sort.text}, next: reply",
         "id: tell, agent: sender, inputs: {message: sort.text}",
         "id: reply, agent: checker, inputs: {asked: __initial__.text, refund: refund.text, more: look_up.text}")


def support(otherwise="reply", *more):
    return {**SORTER, **workflow("support", "id: sort, agent: sorter, next: which", WHICH + otherwise, *STEPS, *more)}


def sorts(**answer):
    def reply(system, message, rounds):
        return json.dumps({"note": None, **answer}) if system.startswith("SORTER") else plainly(system, message, rounds)
    return reply


async def test_a_run_keeps_the_path_it_took(make):  # noqa: F811
    project = make(support(), sorts(team="billing"))
    record = await run(project, "support")
    assert record.status == "completed"
    saved = project.runs.get(record.id)
    assert {name: step["status"] for name, step in saved.steps.items()} == {
        "sort": "completed", "which": "completed", "refund": "completed", "look_up": "not_chosen",
        "tell": "not_chosen", "reply": "completed"}
    assert saved.steps["which"]["chose"] == {"paths": ["billing"], "to": ["refund"], "why": "team was billing"}
    assert saved.steps["which"]["output"] == "Took billing" and "chose" not in saved.steps["sort"]
    assert saved.answer == "checker([asked]\nhi\n\n[refund]\nwriter(hi))"
    shown = project.runs.view(saved)["steps"]
    assert shown["which"]["chose"]["to"] == ["refund"] and shown["tell"]["status"] == "not_chosen"


async def test_only_last_steps_that_ran_are_in_the_answer(make):  # noqa: F811
    record = await run(make(support(), sorts(team="technical", note="a-b")), "support")
    assert record.answer.startswith("## tell\n\nsender(") and "\n\n## reply\n\nchecker(" in record.answer


@pytest.mark.parametrize("nodes, answer", [
    (["id: a, agent: writer, next: c", "id: c, choose: first, paths: [{when: [{value: a.text, is: x}], to: z}], otherwise: []"],
     "writer(hi)"),
    (["id: a, agent: writer, next: c", "id: b, agent: checker, next: c",
      "id: c, choose: first, paths: [{when: [{value: a.text, is: x}], to: z}], otherwise: d",
      "id: d, choose: first, paths: [{when: [{value: a.text, is: x}], to: z}], otherwise: []"],
     "## a\n\nwriter(hi)\n\n## b\n\nchecker(hi)"),
    (["id: a, agent: writer, next: [c, b]", "id: b, agent: checker, inputs: {message: a.text}",
      "id: c, choose: first, paths: [{when: [{value: a.text, is: x}], to: z}], otherwise: []"], "checker(writer(hi))"),
    (["id: c, choose: first, paths: [{when: [{value: __initial__.text, is: x}], to: z}], otherwise: []"], ""),
])
async def test_the_answer_when_a_choice_ends_the_run(make, nodes, answer):  # noqa: F811
    files = workflow("ends", *nodes, "id: z, agent: writer, inputs: {message: __initial__.text}")
    record = await run(make(files), "ends")
    assert (record.status, record.answer) == ("completed", answer)


async def test_a_choice_that_cannot_be_made_is_the_failed_step(make):  # noqa: F811
    def reply(system, message, rounds):
        return "no answer" if system.startswith("SORTER") else plainly(system, message, rounds)

    record = await run(make(support(), reply), "support")
    assert record.status == "failed"
    assert record.error == "The step 'which' failed: 'sort' failed, so this choice can't be made."
    assert record.steps["which"]["status"] == "failed" and "chose" not in record.steps["which"]


@pytest.mark.parametrize("before", ["", "x" * 60])
async def test_keys_are_hidden_in_why_a_path_was_taken(make, tmp_path, before):  # noqa: F811
    project = make(support(), sorts(team="technical", note=f"{before}-{SECRET}"))
    seen = []

    async def watch(event):
        seen.append(event)

    record = await run(project, "support", on_event=watch)
    [chosen] = [event for event in seen if event.type == events.PATH_CHOSEN]
    assert chosen.data["why"] == f"note was {before}-[hidden]"
    for path in (tmp_path / ".agentflow/runs" / record.id).glob("*.json*"):
        text = path.read_text()
        assert not any(SECRET[:length] in text for length in range(8, len(SECRET))), path  # Nor part of it


def test_what_is_shown_of_a_choice(make):  # noqa: F811
    project = make(support())
    [target] = [each for each in project.describe().workflows if each.name == "support"]
    graph = {step["id"]: step for step in target.graph}
    lines = [{"to": "refund", "label": "billing"}, {"to": "look_up", "label": "Hard"}, {"to": "tell", "label": "Hard"},
             {"to": "reply", "label": "otherwise"}]
    assert graph["which"]["choice"] == {"take": "first", "lines": lines}
    assert (graph["which"]["when"], graph["which"]["inputs"]) == ("ready", [])
    assert graph["which"]["next"] == ["refund", "look_up", "tell", "reply"]
    assert graph["sort"]["choice"] is None
    assert graph["refund"]["inputs"] == [{"name": "message", "step": "__initial__", "artifact": None}]
    steps = {step.id: step for step in project.details("workflow", "support").steps}
    assert steps["which"].choice == {
        "take": "first", "lines": lines, "otherwise": ["reply"], "paths": [
            {"label": "billing", "to": ["refund"], "rules": ["team is billing"]},
            {"label": "Hard", "to": ["look_up", "tell"], "rules": ["note contains “-”"]}]}
    assert (steps["which"].inputs, steps["which"].results, steps["sort"].choice) == ([], None, None)


def test_a_choice_as_the_first_step_receives_nothing(make):  # noqa: F811
    files = workflow("first", "id: c, choose: every, paths: [{when: [{value: __initial__.text, is: x}], to: z}], otherwise: []",
                     "id: z, agent: writer, inputs: {message: __initial__.text}")
    assert make(files).details("workflow", "first").steps[0].inputs == []


@pytest.mark.parametrize("answer, line", [
    ({"team": "billing"}, "which: took billing, as team was billing"),
    ({"team": "technical"}, "which: took otherwise, as no path fits: team was technical, note was left out"),
])
def test_what_the_terminal_says(tmp_path, make, capsys, monkeypatch, answer, line):  # noqa: F811
    make(support(), sorts(**answer))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["run", "support", "hi"]) == 0
    said = capsys.readouterr().err.splitlines()
    assert [each for each in said if each.startswith("which")] == [line]
    assert not [each for each in said if each.startswith("tell")]

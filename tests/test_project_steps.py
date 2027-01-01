"""What the page shows of a workflow's steps, and turning its changes into settings."""
from __future__ import annotations

import pytest

from agentflow.project.settings_text import CantEdit
from agentflow.project.steps import Source, StepProblem, apply_steps, steps_of

NODES = [
    {"id": "draft", "agent": "writer", "next": "split"},
    {"id": "split", "handler": "split", "inputs": {"message": "draft.text"}, "next": ["check", "last"],
     "on_error": "abort", "house_rule": 1},
    {"id": "check", "agent": "checker", "foreach": "split.artifacts.items", "mode": "async",
     "inputs": {"now": "__loop__.text", "so far": "__loop_accumulator__.text", "say": "Be kind.",
                "odd": "draft.artifacts.a.b"}},
    {"id": "last", "agent": "writer", "inputs": {"message": "split.artifacts.items", "unused": "x"}},
]
RUN = {"name": "message", "value": "", "step": "__initial__"}


def text(value, name="message"):
    return {"name": name, "value": value, "step": None}


def output(step, name="message"):
    return {"name": name, "value": f"{step}.text", "step": step}


def apply(nodes=NODES, *, refuse=lambda value: None, **changes):
    return apply_steps(nodes, changes, refuse)


def changed(step, nodes=NODES, **fields):
    """Change one step, and return its settings."""
    place = next(number for number, node in enumerate(nodes) if node["id"] == step)
    return next(new for was, new in apply(nodes, changed={step: fields}) if was == place)


def added(**fields):
    return apply(added=[{"after": "last", "id": "new", "agent": "writer", **fields}])[-1][1]


def mistakes(**changes):
    with pytest.raises(StepProblem) as raised:
        apply(**changes)
    return raised.value.problems


# ── Showing ──────────────────────────────────────────────────────────────────


def test_what_each_step_receives():
    draft, split, check, last = steps_of(NODES)
    assert draft.inputs == [Source("message", "", "__initial__")]
    assert split.inputs == [Source("message", "draft.text", "draft")]
    assert check.inputs == [
        Source("now", "__loop__.text", "__loop__"),
        Source("so far", "__loop_accumulator__.text", "__loop_accumulator__"),
        Source("say", "Be kind."), Source("odd", "draft.artifacts.a.b", "draft", "a"),
    ]
    assert last.inputs == [Source("message", "split.artifacts.items", "split", "items")]
    assert check.repeats == Source("", "split.artifacts.items", "split", "items")


def test_the_other_settings():
    draft, split, check, last = steps_of(NODES)
    assert (draft.next, split.next, last.next) == (["split"], ["check", "last"], [])
    assert (split.stops_run, draft.stops_run) == (True, False)
    assert (split.others, check.others) == ({"house_rule": 1}, {})
    assert (draft.when, check.when) == ("turn", "ready")
    assert last.others == {"inputs that aren't used": {"unused": "x"}}
    assert steps_of([{**NODES[0], "onError": "abort"}])[0].stops_run


@pytest.mark.parametrize("wrong", [
    {"inputs": 5}, {"inputs": {"message": 5}}, {"next": 3}, {"next": [1, None]}, {"mode": []},
    {"agent": ["a"]}, {"foreach": {"a": 1}}, {"on_error": 2}, {"agent": None}, {"inputs": {1: "a.text"}},
])
def test_wrong_values_do_not_stop_the_others(wrong):
    nodes = [{**NODES[0], **wrong}, *NODES[1:]]
    assert [step.id for step in steps_of(nodes)] == ["draft", "split", "check", "last"]
    assert apply(nodes, changed={"check": {"when": "group"}})[2][1]["mode"] == "parallel"
    assert apply(nodes, changed={"check": {"when": "group"}})[0] == (0, nodes[0])


@pytest.mark.parametrize("nodes", [5, "a", [5], [NODES[0], None], {"id": "a"}, [NODES[0], NODES[0]]])
def test_steps_that_cannot_be_shown(nodes):
    with pytest.raises(CantEdit):
        steps_of(nodes)
    with pytest.raises(CantEdit):
        apply(nodes, changed={})


def test_two_steps_with_one_name_are_explained():
    with pytest.raises(CantEdit, match="Two steps are called 'draft'"):
        steps_of([NODES[0], NODES[0]])


def test_no_steps_yet():
    assert steps_of(None) == steps_of([]) == []
    assert apply(None, added=[{"after": None, "id": "a", "agent": "b"}])[0][0] is None


# ── Changing ─────────────────────────────────────────────────────────────────


def test_nothing_changed_writes_nothing():
    everything = {
        step.id: {
            "id": step.id, "agent": step.agent, "handler": step.handler, "next": step.next,
            "inputs": [{"name": s.name, "value": s.value, "step": s.step} for s in step.inputs],
            "repeats": step.repeats and {"name": "", "value": step.repeats.value, "step": "split"},
            "when": step.when, "stops_run": step.stops_run,
        } for step in steps_of(NODES)
    }
    assert apply(changed=everything) == apply() == list(enumerate(NODES))


def test_one_source_and_several():
    assert changed("check", inputs=[output("split")])["inputs"] == {"message": "split.text"}
    both = changed("last", inputs=[output("split", "first"), text("Be kind.", "then")])["inputs"]
    assert list(both.items()) == [("first", "split.text"), ("then", "Be kind.")]
    # The run's message needs no setting when it is all there is
    assert "inputs" not in added(inputs=[RUN])
    assert added(inputs=[{**RUN, "name": "asked", "value": "__initial__.text"}, text("x", "b")])[
        "inputs"] == {"asked": "__initial__.text", "b": "x"}
    assert "inputs" not in changed("split", inputs=[])
    assert changed("last", inputs=[output("draft")])["inputs"] == {
        "message": "draft.text", "unused": "x"}


@pytest.mark.parametrize("inputs, field, says", [
    ([output("draft", "a"), text("x", "a")], "inputs.a", "twice"),
    ([output("draft"), text("x", "a")], "inputs.message", "message"),
    ([output("draft", " "), text("x", "a")], "inputs", "name"),
    ([text("example.com")], "inputs.message", "example"),
    ([text("  ")], "inputs.message", "Write"),
    ([{"name": "message", "value": "draft", "step": "draft"}], "inputs.message", "Choose"),
    ([{"name": "message", "value": "draft.artifacts.", "step": "draft"}], "inputs.message", "name of the list"),
    ([{"name": "message", "value": "draft.artifacts.a.b", "step": "draft"}], "inputs.message", "name of the list"),
    ("draft.text", "inputs", "read"), ([5], "inputs", "read"), ([{"name": 1}], "inputs", "read"),
])
def test_sources_that_are_refused(inputs, field, says):
    [(step, setting, message)] = mistakes(changed={"split": {"inputs": inputs}})
    assert (step, setting) == ("split", field) and says in message


def test_text_that_looks_like_a_reference_says_what_to_do():
    [(_, _, message)] = mistakes(changed={"split": {"inputs": [text("example.com")]}})
    assert message == (
        "A run would look for a step called 'example'. Put it in a sentence, such as: "
        "Use example.com"
    )


def test_an_odd_source_can_follow_a_renamed_step():
    inputs = [{"name": "odd", "value": "first.artifacts.a.b", "step": "first"}]
    assert changed("check", inputs=inputs)["inputs"] == {"odd": "first.artifacts.a.b"}


def test_repeating():
    items = {"name": "", "value": "draft.artifacts.parts", "step": "draft"}
    assert changed("last", repeats=items)["foreach"] == "draft.artifacts.parts"
    assert "foreach" not in changed("check", repeats=None)
    for value in ("draft.text", "draft.artifacts.", "parts", "draft.artifacts.a.b"):
        [(_, field, message)] = mistakes(changed={"last": {"repeats": {**items, "value": value}}})
        assert field == "foreach" and "name of the list" in message


@pytest.mark.parametrize(("mode", "when"), [
    (None, "turn"), ("sync", "turn"), ("async", "ready"), ("parallel", "group"),
])
def test_when_a_step_runs(mode, when):
    node = {"id": "a", "agent": "w", **({"mode": mode} if mode else {})}
    assert steps_of([node])[0].when == when
    for choice, written in [("turn", None), ("ready", "async"), ("group", "parallel")]:
        [(_, now)] = apply([node], changed={"a": {"when": choice}})
        assert now.get("mode") == (mode if choice == when else written)


def test_a_mode_that_is_not_known_stays_until_another_is_chosen():
    node = {"id": "a", "agent": "w", "mode": "fast"}
    [step] = steps_of([node])
    assert (step.when, step.others) == ("turn", {"mode": "fast"})
    assert apply([node], changed={"a": {"when": "turn", "agent": "x"}})[0][1]["mode"] == "fast"
    assert apply([node], changed={"a": {"when": "ready"}})[0][1]["mode"] == "async"


def test_switches():
    assert "on_error" not in changed("split", stops_run=False)
    assert changed("draft", stops_run=True)["on_error"] == "abort"
    other = [{"id": "a", "agent": "b", "onError": "continue"}]
    assert changed("a", other, stops_run=True) == {"id": "a", "agent": "b", "onError": "abort"}


def test_what_comes_next_keeps_the_way_it_is_written():
    assert changed("draft", next=["last"])["next"] == "last"
    assert changed("draft", next=["split", "last"])["next"] == ["split", "last"]
    assert changed("split", next=["last"])["next"] == ["last"]
    assert "next" not in changed("split", next=[])
    assert (added(next=["draft"])["next"], added(next=["a", "b"])["next"]) == ("draft", ["a", "b"])


def test_an_agent_or_a_function():
    assert changed("draft", agent=None, handler="split") == {
        "id": "draft", "handler": "split", "next": "split"}
    assert changed("draft", handler="split")["handler"] == "split"
    for fields in ({"agent": None}, {"agent": ""}):
        assert mistakes(changed={"draft": fields})[0][:2] == ("draft", "agent")


def test_a_new_step_stops_the_run_if_it_fails():
    assert added()["on_error"] == "abort"
    assert "on_error" not in added(stops_run=False)
    assert list(added(inputs=[output("draft")], next=["a"])) == [
        "id", "agent", "inputs", "next", "on_error"]


def test_where_new_steps_go():
    def names(**changes):
        return [step["id"] for _, step in apply(**changes)]

    new = [{"after": after, "id": name, "agent": "writer"}
           for after, name in ((None, "first"), ("Split", "second"), ("second", "third"))]
    assert names(changed={"split": {"id": "Split"}}, removed=["check"], added=new) == [
        "first", "draft", "Split", "second", "third", "last"]
    assert names(added=[{"after": "gone", "id": "x", "agent": "writer"}])[-1] == "x"


@pytest.mark.parametrize("name", ["", " ", "a b", "a.b", "-a", "a/b", "x" * 61, None, 5])
def test_step_names(name):
    for changes in ({"changed": {"draft": {"id": name}}},
                    {"added": [{"after": None, "id": name, "agent": "writer"}]}):
        assert mistakes(**changes)[0][1] == "id"


def test_names_that_are_there_already_are_allowed():
    nodes = [{"id": "my step", "agent": "a"}, {"id": "b", "agent": "a"}]
    assert changed("my step", nodes, id="my step", when="ready")["mode"] == "async"
    for changes in ({"changed": {"draft": {"id": "last"}}},
                    {"added": [{"after": None, "id": "draft", "agent": "writer"}]}):
        assert "Another step" in mistakes(**changes)[0][2]
    swapped = apply(changed={"draft": {"id": "last"}, "last": {"id": "draft"}})
    assert [step["id"] for _, step in swapped] == ["last", "split", "check", "draft"]
    assert mistakes(changed={"draft": {"id": "other", "next": "split"}})[0][:2] == ("other", "next")


def test_steps_that_are_not_there_any_more():
    assert mistakes(changed={"gone": {"next": []}}) == [
        ("gone", "", "The step 'gone' isn't in this workflow any more.")]
    assert apply(removed=["gone"]) == list(enumerate(NODES))


def test_changes_go_onto_a_newer_file():
    """A developer changed one step and added another while someone edited a third."""
    newer = [{**NODES[0], "agent": "better"}, {"id": "theirs", "agent": "checker"}, *NODES[1:]]
    steps = apply(newer, changed={"last": {"when": "group"}},
                  added=[{"after": "split", "id": "mine", "agent": "writer"}])
    assert [(place, step["id"]) for place, step in steps] == [
        (0, "draft"), (1, "theirs"), (2, "split"), (None, "mine"), (3, "check"), (4, "last")]
    assert steps[0][1] is newer[0] or steps[0][1] == newer[0]


def test_text_that_is_not_allowed():
    def refuse(value):
        return "No keys." if "sk-" in value else None

    found = mistakes(refuse=refuse, changed={"split": {"inputs": [text("My sk-1 key")]}},
                     added=[{"after": None, "id": "new", "agent": "sk-2"}])
    assert sorted(found) == [("new", "agent", "No keys."), ("split", "inputs.message", "No keys.")]


@pytest.mark.parametrize("changes", [
    {"changed": []}, {"changed": {"draft": 5}}, {"added": {}}, {"added": [5]}, {"removed": "draft"},
    {"removed": [1]}, {"other": 1}, {"changed": {"draft": {"mode": "async"}}},
    {"changed": {"draft": {"when": "later"}}}, {"changed": {"draft": {"when": ["turn"]}}}, {"changed": {"draft": {"parallel": True}}}, {"changed": {"draft": {"next": ["a", "a"]}}},
    {"changed": {"draft": {"agent": 5}}}, {"changed": {"draft": {"repeats": "x"}}},
    {"added": [{"after": 5, "id": "x", "agent": "a"}]},
])
def test_changes_that_make_no_sense(changes):
    assert mistakes(**changes)


def test_inputs_that_are_not_used_follow_the_step_they_name():
    nodes = [
        {"id": "draft", "agent": "w", "next": "b"},
        {"id": "b", "agent": "w", "inputs": {
            "message": "other", "extra": "draft.text", "say": "draft. Then", "more": "b.x"}},
    ]
    renamed = apply_steps(nodes, {"changed": {"draft": {"id": "outline"}, "b": {"id": "c"}}})
    assert renamed[1][1]["inputs"] == {
        "message": "other", "extra": "outline.text", "say": "draft. Then", "more": "c.x"}
    removed = apply_steps(nodes, {"removed": ["draft"]})
    assert removed[0][1]["inputs"] == {"message": "other", "say": "draft. Then", "more": "b.x"}
    assert nodes[1]["inputs"]["extra"] == "draft.text"  # What it was given is left alone

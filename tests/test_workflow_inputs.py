"""Telling a step input's plain text from a reference to another step."""
from __future__ import annotations

import pytest

from agentflow.config.schemas import WorkflowConfig
from agentflow.types import NodeOutput
from agentflow.workflow import NodeRunner, WorkflowExecutor

TEXTS = [
    "Compare these. Then summarize.",
    "Summarize. Be brief.",
    "Summarize.",
    "Keep it under 2.5 pages",
    "Compare these.\nThen summarize.\n",
    "Use sources, e.g. reports",
    "draft. Then stop",  # Starts with a step's name
]


def output(name, text, **artifacts):
    return NodeOutput(node_id=name, agent_id="", text=text, artifacts=artifacts)


OUTPUTS = {
    "draft": output("draft", "A draft", items=[1, 2], **{"my key": "found"}),
    "my step": output("my step", "Spaced"),
    "__loop__": output("__loop__", "One item"),
    "__initial__": output("__initial__", "Hello"),
}


@pytest.mark.parametrize("text", TEXTS)
@pytest.mark.parametrize("resolve", [NodeRunner.resolve_ref, NodeRunner.resolve_ref_raw])
def test_plain_text_is_unchanged(resolve, text):
    assert resolve(text, OUTPUTS) == text


@pytest.mark.parametrize("reference, text, raw", [
    ("draft.text", "A draft", "A draft"),
    ("draft.text\n", "A draft", "A draft"),
    ("draft.output", "A draft", "A draft"),
    ("draft.artifacts.items", "[1, 2]", [1, 2]),
    ("draft.artifacts.my key", "found", "found"),
    ("draft.artifacts.gone", "", None),
    ("my step.text", "Spaced", "Spaced"),
    ("__loop__.text", "One item", "One item"),
    ("__initial__.text", "Hello", "Hello"),
])
def test_references_are_replaced(reference, text, raw):
    assert NodeRunner.resolve_ref(reference, OUTPUTS) == text
    assert NodeRunner.resolve_ref_raw(reference, OUTPUTS) == raw


@pytest.mark.parametrize("reference", [
    "later.text", "later.text\n", "later.artifacts.items", "later.artifacts.my key",
    "later step.text", "__loop__.text", "__initial__.text",
])
def test_references_to_a_step_that_has_not_run_are_empty(reference):
    assert NodeRunner.resolve_ref(reference, {}) == ""
    assert NodeRunner.resolve_ref_raw(reference, {}) is None


async def test_a_step_receives_its_instruction_beside_another_steps_output():
    async def echo(message, prior):
        return output("", message)

    config = WorkflowConfig(name="w", nodes=[
        {"id": "draft", "handler": "echo", "next": "check"},
        {"id": "check", "handler": "echo",
         "inputs": {"task": "Compare these. Then summarize.", "draft": "draft.text"}},
    ])
    outputs = await WorkflowExecutor(config, None, handlers={"echo": echo}).run("hi")
    assert outputs["check"].text == "[task]\nCompare these. Then summarize.\n\n[draft]\nhi"

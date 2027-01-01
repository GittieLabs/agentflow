"""The engine does what the page says about which steps hold others up.

web/src/flow.test.ts tests the page's side with the same cases.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from agentflow.config.schemas import WorkflowConfig
from agentflow.project.describe import WHEN
from agentflow.types import NodeOutput
from agentflow.workflow import WorkflowExecutor

CASES = json.loads((Path(__file__).parent / "data/timing.json").read_text())
MODES = {when: mode for mode, when in WHEN.items()}


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["about"])
async def test_the_engine_does_what_the_page_says(case):
    """quick leads to after, and slow is beside both. Is after held up until slow has ended?"""
    began = asyncio.Event()
    held_up = []

    async def quick(message, prior):
        return NodeOutput(node_id="", agent_id="", text="")

    async def slow(message, prior):
        try:
            await asyncio.wait_for(began.wait(), 0.3)
        except TimeoutError:
            held_up.append("slow")
        return await quick(message, prior)

    async def after(message, prior):
        began.set()
        return await quick(message, prior)

    nodes = [
        {"id": name, "handler": name, "mode": MODES[case["when"][name]], "next": following}
        for name, following in [("quick", "after"), ("slow", "join"), ("after", "join")]
    ]
    await WorkflowExecutor(
        WorkflowConfig(name="w", nodes=[*nodes, {"id": "join", "handler": "quick"}]), None,
        handlers={"quick": quick, "slow": slow, "after": after},
    ).run("hi")
    assert held_up == case["held_up"]


async def test_two_steps_in_turn_never_overlap():
    running, most = 0, 0

    async def work(message, prior):
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.01)
        running -= 1
        return NodeOutput(node_id="", agent_id="", text="")

    nodes = [{"id": name, "handler": "work"} for name in "abc"]
    await WorkflowExecutor(WorkflowConfig(name="w", nodes=nodes), None, handlers={"work": work}).run("")
    assert most == 1

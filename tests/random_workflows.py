"""Random workflows, a run that writes down what happened, and a plain model of the rules.

``python -m tests.random_workflows`` with the source of a release prints what its engine does
with workflows that have no choice, for data/runs_0_24.json.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import random
from typing import Any

from agentflow.config.schemas import WorkflowConfig
from agentflow.events import ERROR, NODE_COMPLETED, NODE_STARTED, WORKFLOW_COMPLETED, EventBus
from agentflow.types import NodeOutput
from agentflow.workflow import WorkflowExecutor, WorkflowNodeError

REQUEST = "the request"
ANSWERS = ("a", "b", "c")


def workflow(seed: int, *, choices: bool) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Return some steps, and what each one that isn't a choice does: fail, or give an answer."""
    rnd = random.Random(seed)
    names = [f"s{number}" for number in range(rnd.randint(3, 10))]
    nodes: list[dict[str, Any]] = []
    does: dict[str, str] = {}
    before: dict[str, set[str]] = {name: set() for name in names}
    for number, name in enumerate(names):
        later = names[number + 1:]

        def some() -> list[str]:
            return rnd.sample(later, min(len(later), rnd.randint(0, 2)))

        sources = sorted(before[name] & set(does))
        if choices and sources and rnd.random() < 0.45:
            by = rnd.choice(sources)
            node: dict[str, Any] = {
                "id": name, "choose": rnd.choice(["first", "every"]), "otherwise": some(), "paths": [
                    {"when": [{"value": f"{by}.text", "is": [answer]}], "to": some()}
                    for answer in rnd.sample(ANSWERS, 2)],
            }
            following = [*node["paths"][0]["to"], *node["paths"][1]["to"], *node["otherwise"]]
        else:
            node = {"id": name, "handler": name, "next": some(),
                    "mode": rnd.choice(["sync", "parallel", "async"])}
            takes = rnd.sample(sources, rnd.randint(0, min(3, len(sources))))
            if takes and rnd.random() < 0.3:
                node["foreach"] = f"{takes.pop()}.artifacts.items"
            if len(takes) == 1 and rnd.random() < 0.6:
                node["inputs"] = {"message": f"{takes[0]}.text"}
            elif takes:
                node["inputs"] = {f"from {each}": f"{each}.text" for each in takes}
            does[name] = "fail" if rnd.random() < 0.12 else rnd.choice(ANSWERS)
            following = node["next"]
        nodes.append(node)
        for each in following:
            before[each] |= {name, *before[name]}
    return nodes, does


async def run(
    nodes: list[dict[str, Any]], does: dict[str, str], *more_events: str
) -> dict[str, Any]:
    """Run them, and return what happened."""
    happened: dict[str, Any] = {"calls": [], "events": [], "stopped": None}

    class Seen:
        async def on_event(self, event_type: str, data: dict[str, Any]) -> None:
            happened["events"].append([event_type, data.get("node"), {
                name: data[name] for name in ("input", "total", "error", "nodes_completed")
                if name in data}])

    def handler(name: str, number: int) -> Any:
        async def call(message: str, prior: dict[str, NodeOutput]) -> NodeOutput:
            happened["calls"].append([name, message, sorted(each for each in prior)])
            for _ in range(number % 4):
                await asyncio.sleep(0)
            if does[name] == "fail":
                raise ValueError("no")
            return NodeOutput("", "", does[name], artifacts={"items": [name, "other"]})
        return call

    bus = EventBus()
    for event in (NODE_STARTED, NODE_COMPLETED, ERROR, WORKFLOW_COMPLETED, *more_events):
        bus.on(event, Seen())
    engine = WorkflowExecutor(
        WorkflowConfig(name="w", nodes=nodes), None, bus,
        {name: handler(name, number) for number, name in enumerate(does)})
    try:
        outputs = await asyncio.wait_for(engine.run(REQUEST), 5)
    except WorkflowNodeError as exc:
        happened["stopped"], outputs = exc.node_id, {}
    happened["outputs"] = {name: outputs[name].text for name in sorted(outputs)}
    left = asyncio.all_tasks() - {asyncio.current_task()}
    assert not left, "A step was left running"
    return happened


def digest(nodes: list[dict[str, Any]], happened: dict[str, Any]) -> str:
    """Return a short form of what happened."""
    if any(node.get("mode") == "async" for node in nodes):  # Those that end together have no order
        for name in ("calls", "events"):
            happened[name] = sorted(happened[name], key=lambda each: str(each[name == "events"]))
    return hashlib.sha256(json.dumps(happened, sort_keys=True).encode()).hexdigest()[:16]


def expected(nodes: list[dict[str, Any]], does: dict[str, str]) -> tuple[dict[str, str], set[str]]:
    """Say what should become of each step, and which choices can't be made. Steps are in order.

    Each is "skipped", "failed" or what it answers, or for a choice where it goes.
    """
    became: dict[str, Any] = {}
    stops: set[str] = set()
    before: dict[str, list[dict[str, Any]]] = {node["id"]: [] for node in nodes}
    for node in nodes:
        places = node["next"] if "next" in node else [
            *node["otherwise"], *(to for path in node["paths"] for to in path["to"])]
        for to in set(places):
            before[to].append(node)
    for node in nodes:
        name = node["id"]

        def leads_here(other: dict[str, Any]) -> bool:
            what = became[other["id"]]
            return what != "skipped" and ("next" in other or name in what)

        if before[name] and not any(map(leads_here, before[name])):
            became[name] = "skipped"
        elif "choose" in node:
            by = node["paths"][0]["when"][0]["value"].split(".")[0]
            if became[by] == "failed" or by in stops:
                stops.add(name)
                became[name] = []
                continue
            found = [path["to"] for path in node["paths"] if path["when"][0]["is"] == [became[by]]]
            became[name] = [to for path in found[:1] for to in path] if found else node["otherwise"]
        else:
            takes = [value.split(".")[0] for value in node.get("inputs", {}).values()]
            missing = [each for each in takes if became[each] == "skipped"]
            lists = node.get("foreach", "").split(".")[0]
            nothing = bool(missing) and len(missing) == len(takes)
            # A failed step has no list, so there is nothing to repeat for, and nothing that fails
            repeats = lists and became[lists] not in ("skipped", "failed") and "foreach" not in next(
                each for each in nodes if each["id"] == lists)
            runs = not lists or repeats
            became[name] = "failed" if nothing or (lists and became[lists] == "skipped") or (
                runs and does[name] == "fail") else does[name] if not lists else "\n\n---\n\n".join(
                [does[name]] * 2) if repeats else ""
    return became, stops


if __name__ == "__main__":
    digests = []
    for seed in range(200):
        steps, what = workflow(seed, choices=False)
        digests.append(digest(steps, asyncio.run(run(steps, what))))
    print(json.dumps(digests, indent=0))

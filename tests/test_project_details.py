"""Showing how an agent or workflow is set up."""
from __future__ import annotations

import json

import pytest

from agentflow import Project
from agentflow.project import models, project as project_module
from tests.pretend import FILES, REPORT, SECRET, FakeModel, plainly, workflow


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "is_installed", lambda provider_type: True)
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)

    def build(files=None):
        for name, text in {**FILES, **REPORT, **(files or {})}.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        fake = FakeModel(plainly)
        monkeypatch.setattr(project_module, "create_provider", lambda *args: fake)
        project = Project(tmp_path)
        project.fake = fake
        return project

    return build


def test_an_agent(make):
    project = make({
        "context/agents/writer.prompt.md":
            "---\nname: writer\ndescription: Writes\ntools: [search, send]\nmax_tokens: 900\n"
            "params: {effort: high}\ncontext_files: [shared/style.context.md]\n---\nWrite {{topic}}.",
    })
    agent = project.details("agent", "writer")
    assert (agent.name, agent.description, agent.file) == (
        "writer", "Writes", "context/agents/writer.prompt.md")
    assert agent.instructions == "Write {{topic}}."
    assert (agent.provider, agent.model, agent.model_from) == ("google", "gemini-x", "agentflow.yaml")
    assert [(t.name, t.label, t.description, t.needs_approval, t.found) for t in agent.tools] == [
        ("search", "Search", "Search.", False, True), ("send", "Send", "Send.", True, True)]
    [style] = agent.context
    assert (style.name, style.file, style.text, style.when) == (
        "shared/style.context.md", "context/shared/style.context.md", "STYLE {{topic}} {{date}}", None)
    assert agent.settings["max_tokens"] == 900
    assert agent.settings["params"] == {"effort": "high"}
    assert "max_tokens" in agent.chosen and "max_tool_rounds" not in agent.chosen
    assert "max_tool_rounds" in agent.settings
    assert not {"name", "model", "tools", "context_files"} & set(agent.settings)


def test_an_agents_own_model_and_approvals(make):
    agent = make({
        "context/agents/writer.prompt.md": "---\nname: writer\nmodel: gemini-y\ntools: [search]\n"
                                           "requireApproval: [search]\n---\nWrite",
    }).details("agent", "writer")
    assert (agent.model, agent.model_from) == ("gemini-y", "context/agents/writer.prompt.md")
    assert agent.tools[0].needs_approval


def test_an_agent_without_a_model_or_with_missing_parts(make):
    agent = make({
        "agentflow.yaml": "name: Helper\n",
        "context/agents/writer.prompt.md": "---\nname: writer\ntools: [serch]\n"
                                           "context_files: [shared/gone.context.md]\n---\nWrite",
    }).details("agent", "writer")
    assert (agent.provider, agent.model, agent.model_from) == (None, None, None)
    assert [(tool.name, tool.found) for tool in agent.tools] == [("serch", False)]
    assert [(part.name, part.text) for part in agent.context] == [("shared/gone.context.md", None)]


def test_shared_text_in_the_order_a_run_uses_it_with_its_conditions(make):
    agent = make({
        "context/agents/writer.prompt.md": "---\nname: writer\ncontext_files: "
            "[shared/all.context.md, shared/style.context.md, house.context.md]\n---\nWrite",
        "context/agents/house.context.md": "HOUSE",
        "context/shared/all.context.md": "---\ntype: profile\nincludes: [shared/when.context.md, "
            "shared/style.context.md]\n---\nINTRO",
        "context/shared/when.context.md": "---\ntype: profile\nconditionalIncludes:\n"
            "  - {if: \"'blog' in message\", include: [shared/blog.context.md, shared/loop.context.md]}\n---\n",
        "context/shared/loop.context.md": "---\ntype: profile\nincludes: [shared/all.context.md]\n"
            "conditionalIncludes:\n  - {if: \"tone == 'formal'\", include: shared/formal.context.md}\n---\n",
    }).details("agent", "writer")
    assert [(part.name, part.when) for part in agent.context] == [
        ("shared/all.context.md", None),
        ("shared/blog.context.md", "'blog' in message"),
        ("shared/formal.context.md", "('blog' in message) and (tone == 'formal')"),
        ("shared/style.context.md", None),
        ("house.context.md", None),
    ]
    assert agent.context[-1].file == "context/agents/house.context.md"


@pytest.mark.parametrize(("message", "count"), [("a blog", 4), ("tea", 3)])
async def test_shared_text_is_what_a_run_sends(make, message, count):
    async with make({
        "context/agents/writer.prompt.md": "---\nname: writer\ncontext_files: [shared/all.context.md, "
            "shared/style.context.md]\n---\nWRITER",
        "context/shared/all.context.md": "---\ntype: profile\nincludes: [shared/formal.context.md, "
            "shared/when.context.md]\n---\nINTRO",
        "context/shared/style.context.md": "STYLE",
    }) as project:
        run = await project.start("writer", message, kind="agent", variables={"tone": "plain"})
        await run.wait()
        sent = project.fake.calls[0]["system"]
        used = [part.text for part in project.details("agent", "writer").context
                if part.when is None or ("blog" in part.when and "blog" in message)]
        assert len(used) == count
        places = [sent.index(text) for text in used]
        assert places == sorted(places)
        assert ("BLOG RULES" in sent) == ("blog" in message)


def test_a_file_included_always_and_on_a_condition_is_always_used(make):
    agent = make({
        "context/agents/writer.prompt.md": "---\nname: writer\ncontext_files: "
            "[shared/when.context.md, shared/blog.context.md]\n---\nWrite",
    }).details("agent", "writer")
    assert ("shared/blog.context.md", None) in [(part.name, part.when) for part in agent.context]


def test_a_workflow(make):
    project = make(workflow(
        "all", "id: list, handler: split, next: [write, say]",
        "id: write, agent: writer, foreach: list.artifacts.items, next: end, onError: abort, "
        "inputs: {message: __loop__.text, ignored: list.text}",
        "id: say, agent: checker, next: end, inputs: {task: Be brief., list: list.text}, mode: parallel",
        "id: end, agent: checker",
    ))
    found = project.details("workflow", "all")
    assert (found.name, found.file) == ("all", "context/workflows/all.workflow.md")
    first, write, say, end = found.steps
    assert (first.id, first.handler, first.agent, first.label) == ("list", "split", None, "Split")
    source = lambda step: [(s.name, s.value, s.step, s.artifact) for s in step.inputs]  # noqa: E731
    assert source(first) == [("message", "", "__initial__", None)]
    assert write.repeats and (write.repeats.step, write.repeats.artifact) == ("list", "items")
    assert source(write) == [("message", "__loop__.text", "__loop__", None)]  # Others aren't used
    assert source(say) == [("task", "Be brief.", None, None), ("list", "list.text", "list", None)]
    assert source(end) == []
    assert (write.next, write.stops_run, say.stops_run) == (["end"], True, False)
    assert (say.mode, first.mode) == ("parallel", "sync")


def test_something_that_is_not_there(make):
    project = make()
    for kind, name in [("agent", "report"), ("workflow", "writer"), ("agent", "")]:
        with pytest.raises(KeyError):
            project.details(kind, name)


def test_secrets_are_hidden_and_everything_can_be_sent(make):
    agent = make({
        "context/agents/writer.prompt.md": f"---\nname: writer\nparams:\n  since: 2026-01-01\n"
            f"  key: {SECRET}\n  nested: [{{a: .nan, 1: one}}]\n---\nUse {SECRET}.",
        "context/shared/style.context.md": SECRET,
    }).details("agent", "writer")
    assert SECRET not in repr(agent)
    assert json.loads(json.dumps(agent.settings, allow_nan=False))["params"]["since"] == "2026-01-01"


async def test_tools_added_by_setup(make):
    project = make({
        "context/agents/writer.prompt.md": "---\nname: writer\ntools: [extra]\n---\nWrite",
        "project.py": '''
from contextlib import asynccontextmanager
from agentflow import ToolRegistry

@asynccontextmanager
async def setup(project):
    registry = ToolRegistry()
    registry.add_tool("extra", lambda: "", "Does more.", {"type": "object", "properties": {}})
    project.add_tools(registry)
    yield
''',
    })
    async with project:
        [tool] = project.details("agent", "writer").tools
        assert (tool.found, tool.description) == (True, "Does more.")


def test_what_agents_and_steps_give_back(make):
    project = make({
        "context/agents/writer.prompt.md":
            "---\nname: writer\nreturns: {title: text, parts: {kind: list, each: {h: text}}}\n---\nW",
        "tools/more.py": "from agentflow import handler\n\n@handler(returns={'n': int})\n"
                         "def count(message, prior_outputs): ...\n",
        **workflow("made", "id: a, agent: writer, next: b",
                   "id: b, agent: writer, foreach: a.artifacts.parts, inputs: {message: __loop__.text}",
                   "id: c, handler: count", "id: d, handler: split", "id: e, agent: checker"),
    })
    part = {"name": "h", "kind": "text", "about": "", "choices": [], "optional": False}
    title = {**part, "name": "title", "each": None}
    rows = [title, {**title, "name": "parts", "kind": "list", "each": [part]}]
    agent = project.details("agent", "writer")
    assert agent.results == rows and "returns" not in agent.settings and "returns" not in agent.chosen
    assert project.details("agent", "checker").results == []
    assert {step.id: step.results for step in project.details("workflow", "made").steps} == {
        "a": rows, "b": [{**title, "name": "results", "kind": "list"}],
        "c": [{**title, "name": "n", "kind": "number"}], "d": None, "e": [],
    }


def test_a_secret_in_what_an_agent_gives_back(make):
    project = make({"context/agents/writer.prompt.md":
                    f"---\nname: writer\nreturns: {{t: {{kind: text, about: {SECRET}}}}}\n---\nW"})
    assert project.details("agent", "writer").results[0]["about"] == "[hidden]"

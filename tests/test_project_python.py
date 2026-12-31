"""Loading a project's tools and setup."""
from __future__ import annotations

import pytest

from agentflow.project.problems import ProjectError
from agentflow.project.python_files import ProjectSetup, load_python
from agentflow.tools.registry import ToolRegistry

TOOL = '''
from agentflow import tool

@tool
def {name}() -> str:
    """Doc."""
    return "{result}"
'''


@pytest.fixture
def project(tmp_path):
    def write(files, folder="p"):
        for name, text in files.items():
            path = tmp_path / folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return tmp_path / folder

    return write


def test_tools_and_handlers_are_found(project):
    found = load_python(project({
        "tools/search.py": TOOL.format(name="search", result="s"),
        "tools/files.py": '''
from agentflow import handler, tool

@handler
def save(message, prior_outputs):
    return "saved"

@tool
def read() -> str:
    """Doc."""

def not_a_tool():
    pass
''',
    }))
    assert found.problems == []
    assert sorted(found.tools) == ["read", "search"]
    assert list(found.handlers) == ["save"]
    assert found.setup is None


async def test_shared_files_are_not_loaded_as_tools_but_can_be_imported(project):
    found = load_python(project({
        "tools/_client.py": TOOL.format(name="hidden", result="h") + "\nANSWER = '42'\n",
        "tools/ask.py": '''
from agentflow import tool
from tools._client import ANSWER, hidden

@tool
def ask() -> str:
    """Doc."""
    return ANSWER
''',
    }))
    assert found.problems == []
    assert list(found.tools) == ["ask"]
    assert await found.tools["ask"].call() == "42"


def test_imported_tool_is_counted_once(project):
    found = load_python(project({
        "tools/a.py": TOOL.format(name="shared", result="x"),
        "tools/b.py": "from tools.a import shared\n",
    }))
    assert found.problems == [] and list(found.tools) == ["shared"]


def test_two_tools_with_one_name(project):
    found = load_python(project({
        "tools/a.py": TOOL.format(name="same", result="a"),
        "tools/b.py": TOOL.format(name="same", result="b"),
    }))
    [problem] = found.problems
    assert problem.severity == "error"
    assert "tools/a.py" in str(problem) and "tools/b.py" in str(problem)


@pytest.mark.parametrize("text, message, fix", [
    ("def broken(:\n", "line 1", None),
    ("import nonexistent_package_xyz\n", "nonexistent_package_xyz", "requirements.txt"),
    ("import tools._gone\n", "tools._gone", "tools/"),
    ("\n\n1 / 0\n", "line 3", None),
    ("from agentflow import tool\n@tool\ndef f(x) -> str:\n    'Doc.'\n", "needs a type for x", None),
    ("raise SystemExit(3)\n", "line 1", None),
])
def test_one_broken_file_does_not_hide_the_others(project, text, message, fix):
    found = load_python(project({
        "tools/bad.py": text, "tools/good.py": TOOL.format(name="good", result="g"),
    }))
    [problem] = found.problems
    assert (problem.severity, problem.file) == ("error", "tools/bad.py")
    assert message in problem.message
    assert fix is None or fix in problem.fix
    assert "Traceback" not in str(problem)
    assert list(found.tools) == ["good"]


async def test_projects_do_not_share_tools(project):
    one = load_python(project({"tools/t.py": TOOL.format(name="which", result="one")}, "one"))
    two = load_python(project({"tools/t.py": TOOL.format(name="which", result="two")}, "two"))
    assert await one.tools["which"].call() == "one"
    assert await two.tools["which"].call() == "two"


def test_loading_again_picks_up_edits(project):
    folder = project({"tools/t.py": TOOL.format(name="before", result="x")})
    load_python(folder)
    project({"tools/t.py": TOOL.format(name="after_edit", result="x")})
    assert list(load_python(folder).tools) == ["after_edit"]


def test_python_is_optional(project):
    found = load_python(project({"agentflow.yaml": "name: x"}))
    assert (found.tools, found.handlers, found.setup, found.problems) == ({}, {}, None, [])


def test_setup_is_found(project):
    found = load_python(project({"project.py": '''
from contextlib import asynccontextmanager

@asynccontextmanager
async def setup(project):
    yield
'''}))
    assert found.problems == [] and callable(found.setup)


@pytest.mark.parametrize("text", ["", "setup = 3\n", "async def setup(project):\n    pass\n"])
def test_project_file_without_a_usable_setup(project, text):
    [problem] = load_python(project({"project.py": text})).problems
    assert (problem.severity, problem.file) == ("error", "project.py")
    assert "asynccontextmanager" in problem.fix


# ── What setup can add ───────────────────────────────────────────────────────


def dispatcher(*names):
    async def run():
        return "ok"

    tools = ToolRegistry()
    for name in names:
        tools.add_tool(name, run)
    return tools


async def handle(message, prior_outputs):
    return "ok"


async def test_setup_adds_tools_and_handlers(project):
    setup = ProjectSetup(load_python(project({"tools/t.py": TOOL.format(name="mine", result="m")})))
    setup.add_tools(dispatcher("theirs"))
    setup.add_handler("save", handle)
    assert {tool["name"] for tool in setup.registry.list_tools()} == {"mine", "theirs"}
    assert await setup.registry.dispatch("theirs", {}) == "ok"
    assert await setup.registry.dispatch("mine", {}) == "m"
    assert (await setup.handlers["save"]("m", {})).text == "ok"


async def test_setup_accepts_ordinary_handlers(project):
    setup = ProjectSetup(load_python(project({"agentflow.yaml": ""})))
    setup.add_handler("save", lambda message, prior_outputs: f"saved {message}")
    output = await setup.handlers["save"]("m", {})
    assert (output.text, output.agent_id) == ("saved m", "save")


def test_setup_cannot_replace_a_tool_or_handler(project):
    setup = ProjectSetup(load_python(project({"tools/t.py": TOOL.format(name="mine", result="m")})))
    with pytest.raises(ProjectError, match="mine"):
        setup.add_tools(dispatcher("other", "mine"))
    assert len(setup.registry.list_tools()) == 1
    setup.add_handler("save", handle)
    with pytest.raises(ProjectError, match="save"):
        setup.add_handler("save", handle)


def test_another_package_called_tools_does_not_get_in_the_way(project, tmp_path, monkeypatch):
    other = tmp_path / "installed"
    (other / "tools").mkdir(parents=True)
    (other / "tools" / "__init__.py").write_text("")
    monkeypatch.syspath_prepend(str(other))
    found = load_python(project({
        "tools/_shared.py": "X = 1\n",
        "tools/t.py": "from tools._shared import X\n" + TOOL.format(name="mine", result="m"),
    }))
    assert found.problems == [] and list(found.tools) == ["mine"]

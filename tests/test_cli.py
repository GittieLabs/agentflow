"""The ``agentflow`` command."""
from __future__ import annotations

import os
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import agentflow
from agentflow import cli
from agentflow.project import models, project as project_module
from agentflow.types import AgentResponse, ToolCall

FILES = {
    "agentflow.yaml": "name: Helper\nprovider: google\nmodel: gemini-x\n",
    ".env": "GEMINI_API_KEY=from-env-file\nTOOL_KEY=tool-value\n",
    "tools/work.py": '''
import os
import time
from agentflow import handler, tool

print("printed while loading")

@tool
def look(what: str) -> str:
    """Look."""
    print("printed by a tool")
    return os.environ["TOOL_KEY"]

@tool(label="Send email", needs_approval=True)
def send(to: str) -> str:
    """Send."""
    return f"sent to {to}"

@tool
def slow() -> str:
    """Slow."""
    time.sleep(30)

@handler
def broken(message, prior_outputs):
    raise RuntimeError("it broke")
''',
    "context/agents/writer.prompt.md": "---\nname: writer\ntools: [look]\n---\nWRITER {{topic}}",
    "context/agents/sender.prompt.md": "---\nname: sender\ntools: [send]\n---\nSENDER",
    "context/agents/slow.prompt.md": "---\nname: slow\ntools: [slow]\n---\nSLOW",
    "context/workflows/report.workflow.md":
        "---\nname: report\nnodes:\n  - {id: draft, agent: writer}\n---\n",
    "context/workflows/bad.workflow.md":
        "---\nname: bad\nnodes:\n  - {id: a, handler: broken, next: b}\n"
        "  - {id: b, agent: writer, inputs: {message: a.text}}\n---\n",
    "context/workflows/stop.workflow.md":
        "---\nname: stop\nnodes:\n  - {id: a, handler: broken, on_error: abort}\n---\n",
}


class FakeModel:
    async def chat(self, messages, system="", **options):
        first = not any(m.role.value == "assistant" for m in messages)
        calls = {
            "WRITER": [ToolCall("c1", "look", {"what": "here"})],
            "SENDER": [ToolCall("c1", "send", {"to": "one\x1b[2K\u202eevil"}),
                       ToolCall("c2", "send", {"to": "two"})],
            "SLOW": [ToolCall("c1", "slow", {})],
        }[system.split()[0]]
        if first:
            return AgentResponse(text="", tool_calls=calls, stop_reason="tool_use")
        results = [r.content for r in messages[-1].tool_results]
        return AgentResponse(text=f"{system}: {messages[0].content}: {results}", stop_reason="end_turn")


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "is_installed", lambda provider_type: True)
    monkeypatch.setattr(project_module, "create_provider", lambda *args: FakeModel())
    monkeypatch.setattr(os, "environ", os.environ.copy())
    os.environ.pop("GEMINI_API_KEY", None)
    write(tmp_path, FILES)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def write(folder: Path, files):
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


# ── check ────────────────────────────────────────────────────────────────────


def test_check_with_only_warnings(folder, capsys):
    assert cli.main(["check"]) == 0
    out = capsys.readouterr().out
    assert "warning  context/agents/writer.prompt.md" in out
    assert "{{topic}}" in out and "--var topic=" in out
    assert out.endswith("1 warning\n")


def test_check_with_errors(folder, capsys):
    write(folder, {"context/agents/x.prompt.md": "---\nname: x\nmaxTokens: 1\n---\nHi"})
    assert cli.main(["check"]) == 1
    out = capsys.readouterr().out
    assert "error    context/agents/x.prompt.md  (maxTokens)" in out
    assert "Did you mean 'max_tokens'?" in out
    assert out.endswith("1 error, 1 warning\n")


def test_check_with_no_problems(folder, capsys):
    write(folder, {"context/agents/writer.prompt.md": "---\nname: writer\n---\nHi"})
    assert cli.main(["check"]) == 0
    assert capsys.readouterr().out == "No problems found\n"


def test_check_another_folder_and_its_setup(folder, capsys, monkeypatch, tmp_path_factory):
    write(folder, {
        "context/agents/writer.prompt.md": "---\nname: writer\ntools: [gone]\n---\nHi",
        "project.py": "from contextlib import asynccontextmanager\n@asynccontextmanager\n"
                      "async def setup(project):\n    yield\n",
    })
    monkeypatch.chdir(tmp_path_factory.mktemp("elsewhere"))
    assert cli.main(["check", "--project", str(folder)]) == 0
    assert cli.main(["check", "--project", str(folder), "--setup"]) == 1
    assert cli.main(["check"]) == 1
    assert "no agentflow.yaml" in capsys.readouterr().out


# ── run ──────────────────────────────────────────────────────────────────────


def test_only_the_answer_is_on_standard_output(folder, capsys):
    assert cli.main(["run", "report", "hello", "--var", "topic=a=b"]) == 0
    out, err = capsys.readouterr()
    assert out == "WRITER a=b: hello: ['tool-value']\n"
    assert "draft" in err and "Look" in err and "Completed" in err
    assert "printed while loading" in err and "printed by a tool" in err
    assert "{{topic}}" not in err


def test_named_results_are_printed_to_be_read(folder, capsys, monkeypatch):
    class Model:
        async def chat(self, messages, system="", **options):
            return AgentResponse(text='{"title": "Tea", "parts": ["a", "b"]}', stop_reason="end_turn")

    monkeypatch.setattr(project_module, "create_provider", lambda *args: Model())
    write(folder, {"context/agents/writer.prompt.md":
                   "---\nname: writer\nreturns: {title: text, parts: list}\n---\nWRITER"})
    assert cli.main(["run", "--agent", "writer", "hello"]) == 0
    assert capsys.readouterr().out == "title: Tea\n\nparts:\n- a\n- b\n"


def test_options_can_go_anywhere(folder, capsys):
    assert cli.main(["run", "--agent", "writer", "--var", "topic=x", "hello"]) == 0
    assert capsys.readouterr().out == "WRITER x: hello: ['tool-value']\n"


def test_warnings_are_shown_when_running(folder, capsys):
    assert cli.main(["run", "report", "hello"]) == 0
    assert "{{topic}}" in capsys.readouterr().err


@pytest.mark.parametrize("target, words", [
    ("bad", ["a", "it broke", "Completed with errors"]), ("stop", ["Failed", "it broke"]),
])
def test_other_outcomes(folder, capsys, target, words):
    assert cli.main(["run", target, "hello"]) == 1
    out, err = capsys.readouterr()
    assert all(word in err for word in words)
    assert "Traceback" not in err
    assert bool(out) == (target == "bad")


@pytest.mark.parametrize("arguments, named", [
    (["run", "report", "hi", "--var", "topic"], "NAME=VALUE"),
    (["run", "report"], "message"),
    (["run", "reprt", "hi"], "bad, report, stop"),
    (["run", "writer", "hi"], "--agent"),
    (["nonsense"], "nonsense"),
    ([], "usage"),
])
def test_wrong_arguments(folder, capsys, arguments, named):
    assert cli.main(arguments) == 2
    out, err = capsys.readouterr()
    assert named in err and out == ""


def test_project_with_errors_is_not_run(folder, capsys):
    write(folder, {"context/agents/writer.prompt.md": "---\nname: writer\nmaxTokens: 1\n---\nHi"})
    assert cli.main(["run", "report", "hi"]) == 2
    out, err = capsys.readouterr()
    assert "maxTokens" in err and out == ""


def test_history_that_cannot_be_written(folder, capsys):
    (folder / ".agentflow").write_text("in the way")
    assert cli.main(["run", "report", "hi"]) == 1
    err = capsys.readouterr().err
    assert ".agentflow" in err and "Traceback" not in err


# ── Approval ─────────────────────────────────────────────────────────────────


@pytest.fixture
def answers(monkeypatch):
    """Pretend a person is at the terminal, giving these answers."""
    given = []
    monkeypatch.setattr(cli, "_can_ask", lambda: True)
    monkeypatch.setattr(cli, "_read_answer", lambda: given.pop(0))
    return given


@pytest.mark.parametrize("first, second, results", [
    ("y\n", "YES\n", "sent to one|sent to two"), ("n\n", "y\n", "Denied|sent to two"),
    ("\n", "", "Denied|Denied"), ("yep\n", "sure\n", "Denied|Denied"),
])
def test_only_yes_approves(folder, capsys, answers, first, second, results):
    answers += [first, second]
    assert cli.main(["run", "--agent", "sender", "hi"]) == 0
    out, err = capsys.readouterr()
    for result in results.split("|"):
        assert result in out
    assert out.count("Denied") == results.count("Denied")
    assert "Send email" in err and err.count("[y/N]") == 2


def test_request_shows_everything_and_nothing_hidden(folder, capsys, answers):
    answers += ["n", "n"]
    cli.main(["run", "--agent", "sender", "hi"])
    err = capsys.readouterr().err
    assert "\\u001b[2K\\u202eevil" in err
    assert "\x1b" not in err and "\u202e" not in err


async def test_requests_are_asked_one_at_a_time(monkeypatch, capsys):
    import asyncio
    from agentflow.agent.tool_runner import ToolApprovalRequest

    asking = []

    def slowly():
        asking.append("start")
        time.sleep(0.05)
        asking.append("end")
        return "y"

    monkeypatch.setattr(cli, "_can_ask", lambda: True)
    monkeypatch.setattr(cli, "_read_answer", slowly)
    ask = cli.approver(lambda name: name)
    request = ToolApprovalRequest(ToolCall("c", "send", {}), "a")
    assert await asyncio.gather(ask(request), ask(request))
    assert asking == ["start", "end", "start", "end"]


def test_without_a_terminal_the_tool_is_denied(folder, capsys, monkeypatch):
    monkeypatch.setattr(cli, "_can_ask", lambda: False)
    assert cli.main(["run", "--agent", "sender", "hi"]) == 0
    out, err = capsys.readouterr()
    assert "Denied" in out and "no terminal" in err


# ── Ctrl-C ───────────────────────────────────────────────────────────────────

# Shells make background jobs ignore Ctrl-C, and programs they start inherit that
DRIVER = """
import signal
import sys
signal.signal(signal.SIGINT, signal.default_int_handler)
sys.path.insert(0, {tests!r})
from test_cli import FakeModel
from agentflow import cli
from agentflow.project import models, project
models.is_installed = lambda provider_type: True
project.create_provider = lambda *args: FakeModel()
sys.exit(cli.main(sys.argv[1:]))
"""


def read_until_exit(process, terminal):
    """Return the rest of the output. A program can't exit until its terminal is read."""
    text, deadline = b"", time.monotonic() + 10
    while time.monotonic() < deadline:
        ended = process.poll() is not None
        if select.select([terminal], [], [], 0.05)[0]:
            try:
                chunk = os.read(terminal, 4096)
            except OSError:  # Linux, once the other end has closed
                break
            text += chunk
            if chunk:
                continue
        if ended:
            break
    return text


@pytest.mark.skipif(sys.platform == "win32", reason="needs a Unix terminal")
@pytest.mark.parametrize("agent, wait_for", [("sender", b"[y/N]"), ("slow", b"Slow")])
def test_ctrl_c_stops_quickly_and_saves_the_run(folder, agent, wait_for):
    import pty

    ours, theirs = pty.openpty()
    process = subprocess.Popen(
        [sys.executable, "-c", DRIVER.format(tests=str(Path(__file__).parent)),
         "run", "--agent", agent, "hi"],
        cwd=folder, stdin=theirs, stderr=theirs, stdout=subprocess.PIPE,
    )
    os.close(theirs)
    try:
        seen = b""
        while wait_for not in seen:
            seen += os.read(ours, 4096)
        time.sleep(0.2)
        process.send_signal(signal.SIGINT)
        started = time.monotonic()
        rest = read_until_exit(process, ours)
        assert process.wait(5) == 130
        assert time.monotonic() - started < 2
    finally:
        process.kill()
        process.stdout.close()
        os.close(ours)
    assert b"Cancelled" in rest
    assert b"Traceback" not in rest and b"Fatal" not in rest
    from agentflow import Project
    [record] = Project(folder).runs.list()
    assert record.status == "cancelled"


@pytest.mark.skipif(sys.platform == "win32", reason="needs a Unix terminal")
def test_approving_at_a_real_terminal(folder):
    import pty

    ours, theirs = pty.openpty()
    process = subprocess.Popen(
        [sys.executable, "-c", DRIVER.format(tests=str(Path(__file__).parent)),
         "run", "--agent", "sender", "hi"],
        cwd=folder, stdin=theirs, stderr=theirs, stdout=subprocess.PIPE,
    )
    os.close(theirs)
    try:
        for answer in (b"y\n", b"n\n"):
            seen = b""
            while b"[y/N]" not in seen:
                seen += os.read(ours, 4096)
            time.sleep(0.2)
            os.write(ours, answer)
        read_until_exit(process, ours)
        out = process.communicate(timeout=10)[0].decode()
    finally:
        process.kill()
        os.close(ours)
    assert "sent to one" in out and "Denied" in out and "sent to two" not in out


def test_module_can_be_run():
    done = subprocess.run([sys.executable, "-m", "agentflow", "--version"], capture_output=True)
    assert done.returncode == 0 and agentflow.__version__.encode() in done.stdout


# ── Found in review ──────────────────────────────────────────────────────────


def test_failing_shutdown_does_not_lose_the_answer(folder, capsys):
    write(folder, {"project.py": "from contextlib import asynccontextmanager\n@asynccontextmanager\n"
                                 "async def setup(project):\n    yield\n    raise OSError('gone')\n"})
    assert cli.main(["run", "--agent", "writer", "hi"]) == 1
    out, err = capsys.readouterr()
    assert out == "WRITER {{topic}}: hi: ['tool-value']\n"
    assert "Completed" in err and "shutting down: gone" in err


def test_answer_that_is_not_valid_unicode_can_be_printed(folder, capsys):
    write(folder, {
        "tools/odd.py": "from agentflow import handler\n@handler\ndef odd(m, p):\n    return 'a\\udce9'\n",
        "context/workflows/odd.workflow.md": "---\nname: odd\nnodes:\n  - {id: a, handler: odd}\n---\n",
    })
    assert cli.main(["run", "odd", "hi"]) == 0
    assert capsys.readouterr().out == "a\\udce9\n"

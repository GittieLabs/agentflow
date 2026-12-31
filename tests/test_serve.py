"""The ``agentflow serve`` command, run for real."""
from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time

import httpx
import pytest

pytest.importorskip("uvicorn")

from agentflow.project.runs import RunStore  # noqa: E402
from tests.pretend import FILES, REPORT, SECRET, workflow  # noqa: E402

# Replaces the model with one that asks to send something, then runs the command
PROGRAM = '''
import signal, sys
signal.signal(signal.SIGINT, signal.default_int_handler)  # Background jobs ignore it
from agentflow.project import models, project
from agentflow.types import AgentResponse, ToolCall

class Model:
    async def chat(self, messages, **options):
        if len(messages) == 1:
            return AgentResponse(text="", tool_calls=[ToolCall("c", "send", {"to": "x"})],
                                 stop_reason="tool_use")
        return AgentResponse(text="done", stop_reason="end_turn")

models.is_installed = lambda kind: True
project.create_provider = lambda *args: Model()
from agentflow import cli
sys.exit(cli.main(sys.argv[1:]))
'''
SETUP = '''
from contextlib import asynccontextmanager
from pathlib import Path

@asynccontextmanager
async def setup(project):
    yield
    Path(__file__).with_name("closed").write_text("yes")
'''


@pytest.fixture
def folder(tmp_path):
    files = {**FILES, **REPORT, **workflow("one", "id: a, agent: sender"), "project.py": SETUP}
    files["tools/work.py"] = files["tools/work.py"].replace(
        'SENT.append(to)', 'SENT.append(to); print("printed by a tool")')
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return tmp_path


def free_port():
    with socket.socket() as found:
        found.bind(("127.0.0.1", 0))
        return found.getsockname()[1]


class Command:
    def __init__(self, folder, *args, **env):
        self.port = free_port()
        self.process = subprocess.Popen(
            [sys.executable, "-c", PROGRAM, "serve", "--project", str(folder),
             "--port", str(self.port), *args],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            env={**os.environ, "GEMINI_API_KEY": SECRET, "PYTHONUNBUFFERED": "1", **env},
        )
        self.output = ""
        self.reading = threading.Thread(target=self._read, daemon=True)
        self.reading.start()

    def _read(self):
        for line in self.process.stdout:
            self.output += line

    def sign_in(self):
        link = self.wait_for(r"(http://\S+)/#token=(\S+)")
        home = f"http://127.0.0.1:{self.port}"
        client = httpx.Client(base_url=home, headers={"Origin": home}, timeout=5)
        for _ in range(100):
            try:
                assert client.post("/api/session", json={"token": link[2]}).status_code == 204
                return client, link
            except httpx.ConnectError:
                time.sleep(0.05)
        raise AssertionError(self.output)

    def wait_for(self, pattern):
        for _ in range(200):
            if match := re.search(pattern, self.output):
                return match
            if self.process.poll() is not None and not self.reading.is_alive():
                break
            time.sleep(0.05)
        raise AssertionError(self.output)

    def end(self):
        self.process.wait(10)
        self.reading.join(2)
        return self.process.returncode


@pytest.fixture
def serve(folder):
    started = []

    def start(*args, **env):
        started.append(Command(folder, *args, **env))
        return started[-1]

    yield start
    for command in started:
        if command.process.poll() is None:
            command.process.kill()


def wait_for_approval(client):
    body = {"kind": "workflow", "target": "one", "message": "hi", "variables": {}}
    run_id = client.post("/api/runs", json=body).json()["id"]
    with client.stream("GET", f"/api/runs/{run_id}/stream") as response:
        for line in response.iter_lines():
            if line.startswith("data: {"):
                if waiting := json.loads(line[6:])["approvals"]:
                    return run_id, waiting[0]["id"]


def test_the_link_signs_in(serve):
    command = serve()
    client, link = command.sign_in()
    assert link[1] == f"http://127.0.0.1:{command.port}"
    assert "Helper is running" in command.output
    assert client.get("/api/project").json()["name"] == "Helper"
    run_id, approval = wait_for_approval(client)
    client.post(f"/api/runs/{run_id}/approvals/{approval}", json={"approved": True})
    command.wait_for("printed by a tool")
    assert command.output.count(link[2]) == 1  # In the link, and nowhere else
    assert SECRET not in command.output


@pytest.mark.parametrize("how", [signal.SIGINT, signal.SIGTERM])
def test_stopping_while_a_tool_waits(serve, folder, how):
    command = serve()
    client, _ = command.sign_in()
    run_id, _ = wait_for_approval(client)
    with client.stream("GET", f"/api/runs/{run_id}/stream") as response:
        next(response.iter_lines())
        started = time.monotonic()
        command.process.send_signal(how)
        code = command.end()
    assert time.monotonic() - started < 5
    assert code == 0, command.output
    assert RunStore(folder / ".agentflow" / "runs", ()).get(run_id).status == "interrupted"
    assert (folder / "closed").read_text() == "yes"
    assert "printed by a tool" not in command.output and "Traceback" not in command.output


def test_link_uses_the_port_docker_publishes(serve):
    assert serve(AGENTFLOW_PORT="9999").wait_for(r"(http://\S+)/#token=")[1] == (
        "http://127.0.0.1:9999")


def test_host_names_can_be_allowed(serve):
    command = serve("--allow-host", "box.example")
    client, _ = command.sign_in()
    assert client.get("/api/session", headers={"Host": "box.example"}).status_code == 204


def test_port_in_use(serve):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        command = serve("--port", str(taken.getsockname()[1]))
        assert command.end() == 2
    assert "--port" in command.output and "Traceback" not in command.output
    assert "#token" not in command.output


def test_project_with_mistakes_still_starts(serve, folder):
    (folder / "context/agents/bad.prompt.md").write_text("---\nname: [\n---\n")
    command = serve()
    client, _ = command.sign_in()
    assert client.get("/api/project").json()["problems"]
    assert "bad.prompt.md" in command.output


def test_failing_setup_stops_it(serve, folder):
    (folder / "project.py").write_text(SETUP.replace("    yield", "    raise OSError('no database')\n    yield"))
    command = serve()
    assert command.end() == 2
    assert "no database" in command.output and "Traceback" not in command.output


def test_server_packages_missing(folder):
    code = ("import sys; sys.modules['uvicorn'] = None\nfrom agentflow import cli\n"
            f"sys.exit(cli.main(['serve', '--project', {str(folder)!r}]))")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 2
    assert 'pip install "gittielabs-agentflow[serve]"' in result.stderr
    assert "Traceback" not in result.stderr

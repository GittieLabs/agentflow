"""``agentflow init`` and the project it creates."""
from __future__ import annotations

import os
import runpy
from pathlib import Path

import pytest

from agentflow import cli
from agentflow.project import models, project as project_module
from agentflow.project.create import DEFAULT_MODELS
from agentflow.types import AgentResponse, ToolCall

KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY")


@pytest.fixture(autouse=True)
def outside(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "is_installed", lambda provider_type: True)
    monkeypatch.setattr(os, "environ", os.environ.copy())
    for name in KEYS:
        os.environ.pop(name, None)
    monkeypatch.chdir(tmp_path)


def files_in(folder):
    return {path.relative_to(folder).as_posix() for path in Path(folder).rglob("*") if path.is_file()}


def test_new_project_is_correct_and_runs(capsys, monkeypatch):
    os.environ["ANTHROPIC_API_KEY"] = "the-secret-key"
    assert cli.main(["init", "my: project"]) == 0
    assert "agentflow run article" in capsys.readouterr().out
    monkeypatch.chdir("my: project")
    assert cli.main(["check"]) == 0
    assert capsys.readouterr().out == "No problems found\n"

    used = []

    class FakeModel:
        async def chat(self, messages, tools=None, **options):
            last = messages[-1]
            if tools and not last.tool_results:
                [tool] = tools
                return AgentResponse(
                    text="", stop_reason="tool_use",
                    tool_calls=[ToolCall("c", tool["name"], {"text": "one two three"})],
                )
            used.extend(result.content for result in last.tool_results)
            return AgentResponse(text="An article", stop_reason="end_turn")

    monkeypatch.setattr(project_module, "create_provider", lambda *args: FakeModel())
    assert cli.main(["run", "article", "tea"]) == 0
    assert capsys.readouterr().out == "An article\n"
    assert used == ["3"]
    for name in files_in("."):
        assert b"the-secret-key" not in Path(name).read_bytes()  # Some are compiled Python


def test_files_that_keep_secrets_and_history_out_of_git():
    assert cli.main(["init", "p", "--provider", "google"]) == 0
    assert ".env" in Path("p/.gitignore").read_text().splitlines()
    assert Path("p/.agentflow/.gitignore").read_text() == "*\n!.gitignore\n"
    assert Path("p/.env.example").read_text().strip().endswith("GEMINI_API_KEY=")
    assert "gittielabs-agentflow[google]" in Path("p/requirements.txt").read_text()


@pytest.mark.parametrize("key, provider", [
    ("ANTHROPIC_API_KEY", "anthropic"), ("GEMINI_API_KEY", "google"),
])
def test_provider_is_the_one_with_a_key(key, provider):
    os.environ[key] = "x"
    assert cli.main(["init", "p"]) == 0
    text = Path("p/agentflow.yaml").read_text()
    assert f"provider: {provider}" in text and DEFAULT_MODELS[provider] in text


@pytest.mark.parametrize("keys", [(), KEYS[:2]])
def test_provider_that_cannot_be_guessed(capsys, keys):
    os.environ.update({key: "x" for key in keys})
    assert cli.main(["init", "p"]) == 2
    err = capsys.readouterr().err
    assert all(name in err for name in ("--provider", "anthropic", "openai-responses", "google"))
    assert not Path("p").exists()


@pytest.mark.parametrize("provider", ["openai", "openai-responses"])
def test_openai_needs_a_model(capsys, provider):
    assert cli.main(["init", "p", "--provider", provider]) == 2
    assert "--model" in capsys.readouterr().err
    assert not Path("p").exists()
    assert cli.main(["init", "p", "--provider", provider, "--model", "some-model"]) == 0
    assert "model: some-model" in Path("p/agentflow.yaml").read_text()
    assert "[openai]" in Path("p/requirements.txt").read_text()


def test_nothing_is_overwritten(capsys):
    Path("p/tools").mkdir(parents=True)
    Path("p/agentflow.yaml").write_text("mine")
    assert cli.main(["init", "p", "--provider", "google"]) == 2
    assert "agentflow.yaml" in capsys.readouterr().err
    assert files_in("p") == {"agentflow.yaml"}
    assert Path("p/agentflow.yaml").read_text() == "mine"


def test_folder_with_other_files_can_be_used():
    Path("notes.txt").write_text("mine")
    assert cli.main(["init", ".", "--provider", "google"]) == 0
    assert {"notes.txt", "agentflow.yaml"} <= files_in(".")


def test_folder_that_cannot_be_created(capsys):
    Path("file").write_text("x")
    assert cli.main(["init", "file/p", "--provider", "google"]) == 1
    assert "Traceback" not in capsys.readouterr().err


def test_default_models_match_the_live_check():
    script = Path(__file__).parent.parent / "examples" / "live_check.py"
    providers = runpy.run_path(str(script))["PROVIDERS"]
    names = {"gemini": "google"}
    assert DEFAULT_MODELS == {
        names.get(name, name): model for name, (_, _, model) in providers.items() if model
    }

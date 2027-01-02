"""``agentflow init`` and the project it creates."""
from __future__ import annotations

import os
import re
import runpy
from pathlib import Path

import pytest
import yaml

import agentflow
from agentflow import cli
from agentflow.project import models, project as project_module
from agentflow.project.create import DEFAULT_MODELS, add_docker, create_project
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
    assert Path("p/.env.example").read_text().splitlines()[1] == "GEMINI_API_KEY="
    assert "gittielabs-agentflow[serve,google]" in Path("p/requirements.txt").read_text()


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
    assert "[serve,openai]" in Path("p/requirements.txt").read_text()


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


# ── Docker ───────────────────────────────────────────────────────────────────

DOCKER = {"Dockerfile", "compose.yaml", ".dockerignore"}


def test_new_project_can_run_in_docker():
    assert cli.main(["init", "p", "--provider", "google"]) == 0
    assert DOCKER <= files_in("p")
    compose = yaml.safe_load(Path("p/compose.yaml").read_text())
    [service] = compose["services"].values()
    assert service["ports"] == ["127.0.0.1:${AGENTFLOW_PORT:-8400}:8400"]  # This computer only
    assert service["user"] == "${AGENTFLOW_UID:-1000}:${AGENTFLOW_GID:-1000}"
    assert Path("p/.dockerignore").read_text().split() == ["*", "!requirements.txt"]  # So never .env
    dockerfile = Path("p/Dockerfile").read_text()
    assert re.search(r"gittielabs-agentflow\[serve,mcp\]>=\d", dockerfile)


def test_the_page_shows_the_line_that_adds_git():
    assert cli.main(["init", "p", "--provider", "anthropic"]) == 0
    lines = Path("p/Dockerfile").read_text().splitlines()
    git = next(line for line in lines if "install" in line and " git " in line)
    page = Path(__file__).parents[1] / "web/src/Commit.tsx"
    assert f'"{git}"' in page.read_text()
    assert lines.index(git) < lines.index("COPY requirements.txt /tmp/requirements.txt")  # So changing tools doesn't repeat it


def test_docker_files_for_an_existing_project(capsys, monkeypatch):
    Path("agentflow.yaml").write_text("name: p\nprovider: google\nmodel: m\n")
    assert cli.main(["init", "--docker"]) == 0
    assert "docker compose up" in capsys.readouterr().out
    assert files_in(".") == {"agentflow.yaml", "requirements.txt", ".agentflow/.gitignore"} | DOCKER
    assert "[serve,google]" in Path("requirements.txt").read_text()


def test_docker_requirements_for_other_providers():
    for settings, extras in [
        ("", "all"),  # Agents choose their own
        ("provider: local\nproviders:\n  local: {type: openai, base_url: 'http://x'}\n", "openai"),
    ]:
        folder = Path(extras)
        folder.mkdir()
        (folder / "agentflow.yaml").write_text(f"name: p\n{settings}")
        assert cli.main(["init", extras, "--docker"]) == 0
        assert f"[serve,{extras}]" in (folder / "requirements.txt").read_text()


def test_docker_files_leave_other_files_alone():
    Path("p/.agentflow").mkdir(parents=True)
    Path("p/agentflow.yaml").write_text("name: p\nprovider: google\nmodel: m\n")
    Path("p/requirements.txt").write_text("mine")
    Path("p/.agentflow/.gitignore").write_text("mine")
    assert cli.main(["init", "p", "--docker"]) == 0
    assert DOCKER <= files_in("p")
    assert Path("p/requirements.txt").read_text() == "mine"
    assert Path("p/.agentflow/.gitignore").read_text() == "mine"


def test_docker_files_are_not_overwritten(capsys):
    Path("agentflow.yaml").write_text("name: p\nprovider: google\nmodel: m\n")
    Path("compose.yaml").write_text("mine")
    assert cli.main(["init", ".", "--docker"]) == 2
    assert "compose.yaml" in capsys.readouterr().err
    assert files_in(".") == {"agentflow.yaml", "compose.yaml"}
    assert Path("compose.yaml").read_text() == "mine"


@pytest.mark.parametrize("settings", [None, "name: [", "name: p\nprovider: nothing"])
def test_docker_files_need_a_working_project(capsys, settings):
    if settings:
        Path("agentflow.yaml").write_text(settings)
    before = files_in(".")
    assert cli.main(["init", "--docker"]) == 2
    err = capsys.readouterr().err
    assert "agentflow.yaml" in err and "Traceback" not in err
    assert files_in(".") == before


@pytest.mark.parametrize("options", [[], ["--docker", "--provider", "google"], ["--docker", "--model", "m"]])
def test_options_that_do_not_belong_together(capsys, options):
    assert cli.main(["init", *options]) == 2
    assert files_in(".") == set()


def mounts(folder):
    return yaml.safe_load((folder / "compose.yaml").read_text())["services"]["agentflow"]["volumes"]


def test_a_new_project_can_be_edited_in_docker(tmp_path):
    create_project(tmp_path, "anthropic", None, {})
    assert mounts(tmp_path) == [
        ".:/project:ro", "./.agentflow:/project/.agentflow", "./context:/project/context"]
    assert f"agentflow[serve,mcp]>={agentflow.__version__}\"" in (tmp_path / "Dockerfile").read_text()


@pytest.mark.parametrize("context, mount", [
    ("config/$agents", "./config/$$agents:/project/config/$$agents"),
    ("./context/", "./context:/project/context"),
    (".", None), ("../shared", None), ("tools", None), (".agentflow/context", None), ("missing", None),
    ("a:b", None),
])
def test_docker_can_only_write_to_the_config_folder(tmp_path, context, mount):
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "agentflow.yaml").write_text(f"name: x\ncontext: {context}\n")
    if context != "missing":
        (folder / context).mkdir(parents=True, exist_ok=True)
    add_docker(folder)
    assert mounts(folder)[2:] == ([mount] if mount else [])
    assert f">={agentflow.__version__}\"" in (folder / "Dockerfile").read_text()


def test_docker_cannot_write_through_a_link_out_of_the_project(tmp_path):
    folder = tmp_path / "project"
    (tmp_path / "elsewhere").mkdir()
    folder.mkdir()
    (folder / "context").symlink_to(tmp_path / "elsewhere")
    (folder / "agentflow.yaml").write_text("name: x\n")
    add_docker(folder)
    assert len(mounts(folder)) == 2

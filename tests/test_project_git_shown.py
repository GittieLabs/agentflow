"""What a project says about its files in Git, and what its runs remember."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from dataclasses import asdict

import pytest

from agentflow.project import git as git_module, project as project_module
from agentflow.project.editing import Edit, Start
from tests.pretend import SECRET, workflow
from tests.test_project_git import run, someone, write  # noqa: F401
from tests.test_project_run import make, outside  # noqa: F401

pytestmark = pytest.mark.skipif(not shutil.which("git") or sys.platform == "win32", reason="needs git and bash")
WRITER, STYLE = "context/agents/writer.prompt.md", "context/shared/style.context.md"


@pytest.fixture
def project(make, tmp_path):  # noqa: F811
    made = make({".gitignore": ".agentflow/\n__pycache__/\n"})
    run(tmp_path, "init", "-q", "-b", "main")
    run(tmp_path, "add", "-A")
    run(tmp_path, "commit", "-qm", "first")
    return made


def change(project, **changes):
    start = Start("file", "writer")
    return Edit("agent", start, project.editor.open("agent", start).hash, changes)


def writer(project):
    return next(agent for agent in project.describe().agents if agent.name == "writer").git


def sha(folder, file):
    return run(folder, "log", "-1", "--format=%h", "--", file)


def test_it_follows_saving_and_committing(project, tmp_path):
    first = sha(tmp_path, WRITER)
    found = project.describe()
    assert (writer(project).state, writer(project).commit) == ("committed", first)
    assert found.workflows[0].git.state == "committed" and found.texts[0].git.state == "committed"
    assert found.to_commit.files == [] and found.git_missing is None
    project.editor.save(change(project, name="author"))
    found = project.describe()
    [author] = [agent for agent in found.agents if agent.name == "author"]
    assert (author.git.state, author.git.commit) == ("changed", first)
    assert found.to_commit.files == [(WRITER, "changed"), ("context/workflows/report.workflow.md", "changed")]
    assert "'Update author and report'" in found.to_commit.commands[1]
    subprocess.run(["bash", "-ec", "\n".join(found.to_commit.commands)], cwd=tmp_path, check=True, capture_output=True)
    found = project.describe()
    assert found.to_commit.files == []
    assert found.agents[-1].git.commit == sha(tmp_path, WRITER) != first


def test_shared_text_is_called_by_its_label(project, tmp_path):
    write(tmp_path, STYLE, "changed")
    assert "'Update style'" in project.describe().to_commit.commands[1]


def test_outside_a_repository(make):  # noqa: F811
    found = make().describe()
    assert found.to_commit is None and found.git_missing is None and found.agents[0].git is None


@pytest.mark.parametrize("docker, said", [(True, "docker"), (False, "here")])
def test_a_repository_without_git(project, monkeypatch, tmp_path, docker, said):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setattr(project_module, "IN_DOCKER", tmp_path if docker else tmp_path / "no")
    found = project.describe()
    assert (found.git_missing, found.to_commit, found.agents[0].git) == (said, None, None)


def test_a_config_folder_that_changes_while_open(project, tmp_path):
    project.describe()
    shutil.move(tmp_path / "context", tmp_path / "moved")
    (tmp_path / "agentflow.yaml").write_text("name: Helper\nprovider: google\nmodel: gemini-x\ncontext: moved\n")
    assert {file for file, _ in project.describe().to_commit.files} > {"moved/agents/writer.prompt.md", "agentflow.yaml"}


def test_secrets_in_file_names_are_hidden(project, tmp_path):
    write(tmp_path, f"context/agents/{SECRET}.prompt.md", "---\nname: odd\n---\nHi")
    assert SECRET not in json.dumps(asdict(project.describe()))


async def ran(project, target="report", **options):
    async with project:
        return await (await project.start(target, "hi", **options)).wait()


async def test_a_run_remembers_what_it_used(project, tmp_path):
    write(tmp_path, STYLE, "STYLE changed")
    record = await ran(project)
    assert [(each["file"], each["kind"], each["maybe"], each["state"]) for each in record.files] == [
        ("context/workflows/report.workflow.md", "workflow", False, "committed"),
        (WRITER, "agent", False, "committed"),
        ("context/agents/checker.prompt.md", "agent", False, "committed"),
        (STYLE, "text", False, "changed"),
        ("context/shared/when.context.md", "text", False, "committed"),
        ("context/shared/blog.context.md", "text", True, "committed"),
        ("context/shared/formal.context.md", "text", True, "committed"),
        ("agentflow.yaml", "settings", False, "committed"),
    ]
    assert [each["commit"] for each in record.files] == [sha(tmp_path, each["file"]) for each in record.files]
    assert record.files[1]["name"] == "writer" and record.files[1]["committed_at"]
    assert project.runs.get(record.id).files == record.files == project.runs.view(record)["files"]


async def test_running_one_agent(project):
    record = await ran(project, "sender", kind="agent")
    assert [each["file"] for each in record.files] == ["context/agents/sender.prompt.md", "agentflow.yaml"]


async def test_trying_a_change(project):
    record = await ran(project, "writer", kind="agent", edit=change(project, body="WRITER again"))
    assert record.unsaved and [each["state"] for each in record.files] == ["unsaved", "committed", "committed"]


async def test_text_that_is_used_for_sure_and_on_a_condition(make, tmp_path):  # noqa: F811
    made = make({
        "context/agents/checker.prompt.md":
            "---\nname: checker\ncontext_files: [shared/when.context.md, shared/blog.context.md]\n---\nCHECKER",
        **workflow("report", "id: draft, agent: checker"),
    })
    run(tmp_path, "init", "-q")
    record = await ran(made)
    assert {each["name"]: each["maybe"] for each in record.files if each["kind"] == "text"} == {
        "shared/when.context.md": False, "shared/blog.context.md": False, "shared/formal.context.md": True}
    assert {each["state"] for each in record.files} == {"new"}


async def test_outside_a_repository_runs_remember_nothing(make):  # noqa: F811
    assert (await ran(make())).files == []


async def test_a_git_that_hangs_only_delays_a_run(project, monkeypatch, tmp_path):
    slow = write(tmp_path.parent, f"{tmp_path.name}-bin/git", "#!/bin/sh\nexec sleep 10\n")
    slow.chmod(0o755)
    monkeypatch.setattr(git_module, "LONGEST", 0.3)
    monkeypatch.setenv("PATH", f"{slow.parent}:/usr/bin:/bin")
    began = time.monotonic()
    record = await ran(project)
    assert record.status == "completed" and record.files == [] and time.monotonic() - began < 2


async def test_a_run_from_an_earlier_version(project, tmp_path):
    record = await ran(project)
    path = project.runs.folder / record.id / "run.json"
    saved = json.loads(path.read_text())
    del saved["files"]
    path.write_text(json.dumps(saved))
    assert project.runs.get(record.id).files == []


def test_domains_and_where_messages_go_are_counted(project, tmp_path):
    write(tmp_path, "context/domains/news.domain.md", "---\nname: The news\nagents: [writer]\n---\n")
    write(tmp_path, "context/router.prompt.md", "---\nfallback: writer\n---\n")
    found = project.describe()
    assert [file for file, _ in found.to_commit.files] == ["context/domains/news.domain.md", "context/router.prompt.md"]
    assert "Update The news and where messages go" in found.to_commit.commands[-1]
    assert (found.domains[0].git.state, found.asking.git.state) == ("new", "new")

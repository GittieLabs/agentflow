"""Where a project's files stand in Git, with real repositories."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from agentflow.project import git as git_module
from agentflow.project.git import Git, GitFile

pytestmark = pytest.mark.skipif(not shutil.which("git") or sys.platform == "win32", reason="needs git and bash")
AGENTS = "context/agents"
PLACES = ["context", "agentflow.yaml", "tools", "project.py"]


@pytest.fixture(autouse=True)
def someone(monkeypatch, tmp_path):
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "Someone")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "someone@example.com")
    # Nobody's own settings matter here
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-settings"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def run(folder, *words):
    return subprocess.run(["git", "-C", folder, *words], check=True, capture_output=True, text=True).stdout.strip()


def write(folder, name, text="x"):
    path = folder / (name if "/" in name or "." in name else f"{AGENTS}/{name}.prompt.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def commit(folder, *names):
    for name in names:
        write(folder, name, f"{name} at first")
    run(folder, "add", "-A")
    run(folder, "commit", "-qm", " ".join(names) or "more")


def look(folder):
    return Git(folder, PLACES).look()


def last(folder, name):
    sha, when = run(folder, "log", "-1", "--format=%h %cI", "--", f"{AGENTS}/{name}.prompt.md").split()
    return GitFile("committed", sha, when)


def state(view, name):
    found = view.file(f"{AGENTS}/{name}.prompt.md")
    return found and found.state


@pytest.fixture
def repo(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    run(folder, "init", "-q", "-b", "main")
    return folder


def everything(folder):
    files = [path for path in sorted(folder.rglob("*")) if path.is_file()]
    return {str(path): (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns) for path in files}


# ── Where files stand ────────────────────────────────────────────────────────


def test_each_state(repo):
    commit(repo, "a", "b")
    write(repo, ".gitignore", "d.prompt.md\n")
    commit(repo)
    for name in "bcde":
        write(repo, name, "changed")
    run(repo, "add", f"{AGENTS}/e.prompt.md")
    view = look(repo)
    assert view.file(f"{AGENTS}/a.prompt.md") == last(repo, "a")
    assert view.file(f"{AGENTS}/b.prompt.md") == GitFile("changed", last(repo, "b").commit, last(repo, "b").committed_at)
    assert [state(view, name) for name in "cde"] == ["new", "ignored", "new"]


def test_the_commit_is_the_last_that_changed_the_file(repo):
    commit(repo, "a")
    first = last(repo, "a")
    commit(repo, "b")
    assert look(repo).file(f"{AGENTS}/a.prompt.md") == first
    assert first.commit != last(repo, "b").commit


def test_it_follows_commits_and_changes(repo):
    commit(repo, "a")
    asked = Git(repo, PLACES)
    assert state(asked.look(), "a") == "committed"
    write(repo, "a", "changed")
    assert state(asked.look(), "a") == "changed"
    run(repo, "commit", "-qam", "again")
    assert asked.look().file(f"{AGENTS}/a.prompt.md") == last(repo, "a")


def test_a_file_that_is_staged_counts_as_changed(repo):
    commit(repo, "a")
    write(repo, "a", "changed")
    run(repo, "add", "-A")
    assert state(look(repo), "a") == "changed"


def test_nothing_is_claimed_about_a_file_git_says_nothing_about(repo):
    commit(repo, "a")
    assert look(repo).file(f"{AGENTS}/not-there.prompt.md") is None


def test_a_folder_that_is_ignored(repo):
    write(repo, ".gitignore", "/context\n")
    commit(repo, "a")
    assert state(look(repo), "a") == "ignored"
    assert look(repo).to_commit({}).files == []


def test_a_project_in_a_subfolder(tmp_path, repo):
    project = repo / "apps" / "böt"
    project.mkdir(parents=True)
    commit(project, "a", "b")
    write(project, "b", "changed")
    write(repo, "context/agents/outside.prompt.md")
    view = look(project)
    assert view.file(f"{AGENTS}/a.prompt.md") == last(project, "a")
    assert view.to_commit({}).files == [(f"{AGENTS}/b.prompt.md", "changed")]


def test_a_worktree(tmp_path, repo):
    commit(repo, "a")
    run(repo, "worktree", "add", "-q", str(tmp_path / "other"))
    assert look(tmp_path / "other").file(f"{AGENTS}/a.prompt.md") == last(repo, "a")


def test_a_copy_with_only_recent_commits_gives_no_sha_for_older_files(tmp_path, repo):
    commit(repo, "a")
    commit(repo, "b")
    commit(repo, "c")
    run(tmp_path, "clone", "-q", "--depth", "2", f"file://{repo}", "copy")
    view = look(tmp_path / "copy")
    assert view.file(f"{AGENTS}/a.prompt.md") == GitFile("committed")
    assert view.file(f"{AGENTS}/c.prompt.md") == last(repo, "c")


# ── What to commit ───────────────────────────────────────────────────────────


def test_what_there_is_to_commit(repo):
    commit(repo, "a", "b", "agentflow.yaml", "tools/search.py", "README.md")
    write(repo, "a", "changed")
    (repo / AGENTS / "b.prompt.md").unlink()
    for name in ("c", "project.py", "README.md", "tools/new.py", "tools/__pycache__/x.pyc", "tools/.DS_Store", ".env", "tools/.env"):
        write(repo, name, "new")
    found = look(repo).to_commit({f"{AGENTS}/a.prompt.md": "writer"})
    assert found.files == [
        (f"{AGENTS}/a.prompt.md", "changed"), (f"{AGENTS}/b.prompt.md", "deleted"), (f"{AGENTS}/c.prompt.md", "new"),
        ("project.py", "new"), ("tools/new.py", "new"),
    ]
    assert found.commands[1].startswith("git commit -m 'Update 5 files' -- ")


def test_a_hidden_config_folder(repo):
    write(repo, ".config/agents/a.prompt.md")
    write(repo, ".config/.DS_Store")
    assert Git(repo, [".config"]).look().to_commit({}).files == [(".config/agents/a.prompt.md", "new")]


@pytest.mark.parametrize("names, message", [
    (["a"], "Update writer"), (["a", "b"], "Update writer and b.prompt.md"),
    (["a", "b", "c"], "Update writer, b.prompt.md and c.prompt.md"), (["a", "b", "c", "d"], "Update 4 files"),
])
def test_the_message(repo, names, message):
    commit(repo, "z")
    for name in names:
        write(repo, name)
    assert f"-m '{message}'" in look(repo).to_commit({f"{AGENTS}/a.prompt.md": "writer"}).commands[1]


def deleted(repo, path):
    path.unlink()


def deletion_staged(repo, path):
    run(repo, "rm", "-q", str(path))


def moved(repo, path):
    run(repo, "mv", str(path), str(path.with_name("moved.prompt.md")))


def staged_then_changed(repo, path):
    path.write_text("one")
    run(repo, "add", str(path))
    path.write_text("two")


def deleted_then_made_again(repo, path):
    run(repo, "rm", "-q", str(path))
    write(repo, str(path.relative_to(repo)), "made again")


def changed(repo, path):
    path.write_text("changed")


def made(repo, path):
    write(repo, f"{AGENTS}/made.prompt.md", "new")


@pytest.mark.parametrize("name", ["plain", "it's ü", "a[1]", "-x", "two  spaces", "$HOME `x`", "*"])
@pytest.mark.parametrize("does", [
    changed, made, deleted, deletion_staged, moved, staged_then_changed, deleted_then_made_again,
], ids=lambda does: does.__name__)
def test_the_commands_commit_those_files_and_no_others(repo, name, does):
    commit(repo, f"{AGENTS}/{name}.prompt.md", "other", "README.md")
    write(repo, "README.md", "staged by someone")
    run(repo, "add", "README.md")
    does(repo, repo / AGENTS / f"{name}.prompt.md")
    found = look(repo).to_commit({f"{AGENTS}/{name}.prompt.md": name})
    done = subprocess.run(["bash", "-ec", "\n".join(found.commands)], cwd=repo, capture_output=True, text=True)
    assert done.returncode == 0, (found.commands, done.stderr)
    committed = run(repo, "show", "--name-only", "--no-renames", "--format=", "-z").strip("\0").split("\0")
    assert sorted(committed) == [file for file, _ in found.files] != []
    assert look(repo).to_commit({}).files == []
    assert run(repo, "status", "--porcelain") == "M  README.md"


def test_a_repository_without_commits(repo):
    write(repo, "a")
    view = look(repo)
    assert view.file(f"{AGENTS}/a.prompt.md") == GitFile("new")
    subprocess.run(["bash", "-ec", "\n".join(view.to_commit({}).commands)], cwd=repo, check=True, capture_output=True)
    assert state(look(repo), "a") == "committed"


@pytest.mark.parametrize("resolved", [False, True])
def test_during_a_merge_there_is_no_command(repo, resolved):
    commit(repo, "a")
    run(repo, "checkout", "-qb", "side")
    write(repo, "a", "one")
    run(repo, "commit", "-qam", "one")
    run(repo, "checkout", "-q", "main")
    write(repo, "a", "two")
    run(repo, "commit", "-qam", "two")
    subprocess.run(["git", "-C", repo, "merge", "side"], capture_output=True)
    if resolved:
        write(repo, "a", "both")
        run(repo, "add", "-A")
    found = look(repo).to_commit({})
    assert (found.files, found.commands, found.merging) == ([(f"{AGENTS}/a.prompt.md", "changed")], [], True)


# ── Keeping out of the way ───────────────────────────────────────────────────


def test_nothing_is_written(repo):
    commit(repo, "a")
    os.utime(repo / AGENTS / "a.prompt.md", (1, 1))  # Git would note that this is the same after all
    before = everything(repo)
    look(repo).to_commit({})
    assert everything(repo) == before


def test_a_program_that_the_repository_names_is_not_run(repo):
    commit(repo, "a")
    run(repo, "config", "core.fsmonitor", f"touch {repo}/was-run; false")
    assert state(look(repo), "a") == "committed"
    assert not (repo / "was-run").exists()


def test_settings_that_change_what_git_prints(repo):
    commit(repo, "a")
    for setting in ("log.showSignature=true", "status.relativePaths=false", "status.showUntrackedFiles=no",
                    "log.follow=true", "core.abbrev=12", "color.ui=always", "log.date=relative"):
        run(repo, "config", *setting.split("=", 1))
    write(repo, "b")
    view = look(repo)
    assert view.file(f"{AGENTS}/a.prompt.md") == last(repo, "a")
    assert state(view, "b") == "new"


def test_surroundings_that_name_another_repository(tmp_path, repo, monkeypatch):
    commit(repo, "a")
    sha = last(repo, "a")
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "index"))
    assert look(repo).file(f"{AGENTS}/a.prompt.md") == sha


def test_outside_a_repository(tmp_path):
    write(tmp_path, "a")
    asked = Git(tmp_path, PLACES)
    assert asked.look() is None and not asked.missing()


def test_places_outside_the_project_are_left_out(tmp_path, repo):
    commit(repo, "a")
    assert state(Git(repo, [*PLACES, "../elsewhere", str(tmp_path)]).look(), "a") == "committed"


def test_a_folder_whose_name_looks_like_a_pattern(repo):
    write(repo, "con*/agents/a.prompt.md")
    write(repo, "context/agents/b.prompt.md")
    assert [file for file, _ in Git(repo, ["con*"]).look().to_commit({}).files] == ["con*/agents/a.prompt.md"]


def test_without_git(repo, monkeypatch, tmp_path):
    commit(repo, "a")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    asked = Git(repo, PLACES)
    assert asked.look() is None and asked.missing()


def test_a_git_that_hangs(repo, monkeypatch, tmp_path):
    commit(repo, "a")
    slow = write(tmp_path, "bin/git", "#!/bin/sh\nsleep 10\n")
    slow.chmod(0o755)
    monkeypatch.setenv("PATH", f"{slow.parent}{os.pathsep}{os.environ['PATH']}")
    asked, began = Git(repo, PLACES), time.monotonic()
    assert asked.look() is None
    assert time.monotonic() - began < 3
    began = time.monotonic()
    assert asked.look() is None  # It isn't asked again straight away, which would slow everything down
    assert time.monotonic() - began < 0.5


def test_a_repository_that_git_refuses(repo, monkeypatch):
    commit(repo, "a")
    monkeypatch.setenv("GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")
    monkeypatch.setattr(git_module, "_KEPT", ("GIT_CONFIG", "GIT_TEST"))
    assert look(repo) is None
    monkeypatch.setattr(git_module, "IN_DOCKER", Path(repo))  # As if in a container
    assert state(look(repo), "a") == "committed"

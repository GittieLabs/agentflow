"""Saving changes, and keeping what was there before."""
from __future__ import annotations

import os
import stat
from concurrent.futures import ThreadPoolExecutor

import pytest

from agentflow.project.editing import Changed, Edit, Start
from agentflow.project.saving import NotSaved
from tests.test_project_editing import (  # noqa: F401  (fixtures)
    CHECKER, COMMENTED, REPORT_FILE, STYLE, WHEN, WRITER, edit, make, outside,
)

BLOG = "shared/blog.context.md"


def everything(folder):
    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in folder.rglob("*") if path.is_file() and "__pycache__" not in path.parts
    }


def test_saving_writes_what_was_previewed(make, tmp_path):
    editor = make({WRITER: COMMENTED})
    (tmp_path / WRITER).chmod(0o640)
    assert editor.save(edit(editor, "agent", "writer", description="Writes")) == "writer"
    assert (tmp_path / WRITER).read_text() == COMMENTED.replace(
        "house_rule: kept\n", "house_rule: kept\ndescription: Writes\n")
    assert stat.S_IMODE((tmp_path / WRITER).stat().st_mode) == 0o640
    assert not [name for name in everything(tmp_path) if name.endswith(".tmp")]


def test_a_blocked_change_is_not_saved(make, tmp_path):
    editor = make()
    before = everything(tmp_path)
    with pytest.raises(NotSaved) as caught:
        editor.save(edit(editor, "agent", "writer", tools=["nothing"]))
    assert [p.setting for p in caught.value.problems] == ["tools"]
    assert everything(tmp_path) == before


def test_someone_elses_change_is_never_overwritten(make, tmp_path, monkeypatch):
    editor = make()
    change = edit(editor, "agent", "writer", description="mine")
    real = editor._plan

    def plan_then_someone_saves(edit):
        found = real(edit)
        (tmp_path / WRITER).write_text(COMMENTED)
        return found

    monkeypatch.setattr(editor, "_plan", plan_then_someone_saves)
    with pytest.raises(Changed):
        editor.save(change)
    assert (tmp_path / WRITER).read_text() == COMMENTED
    assert editor.versions("agent", "writer") == []


def test_two_saves_at_once(make):
    editor = make()
    changes = [edit(editor, "agent", "writer", description=str(n)) for n in range(2)]

    def save(change):
        try:
            return editor.save(change)
        except Changed:
            return "changed"

    with ThreadPoolExecutor() as pool:
        assert sorted(pool.map(save, changes)) == ["changed", "writer"]


@pytest.mark.parametrize("fails_at", [1, 2, 3])
def test_a_rename_that_fails_halfway_changes_nothing(make, tmp_path, monkeypatch, fails_at):
    editor = make({CHECKER: f"---\nname: checker\ncontext_files: [{BLOG}]\n---\nHi"})
    change = edit(editor, "text", BLOG, name="articles")
    before, real, calls = everything(tmp_path), os.replace, []

    def replace(*paths):
        calls.append(paths)
        if len(calls) == fails_at:
            raise OSError(28, "No space left on device")
        return real(*paths)

    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(NotSaved, match="No space left"):
        editor.save(change)
    assert everything(tmp_path) == before


def test_renaming_shared_text_keeps_its_versions(make, tmp_path):
    editor = make()
    editor.save(edit(editor, "text", BLOG, body="Second"))
    new = editor.save(edit(editor, "text", BLOG, name="articles"))
    assert not (tmp_path / "context" / BLOG).exists()
    assert (tmp_path / "context" / new).read_text() == "Second"
    assert [v.why for v in editor.versions("text", new)] == ["renamed", "edited"]
    assert editor.deleted() == [] and "articles" in (tmp_path / WHEN).read_text()


def test_links(make, tmp_path):
    editor = make()
    outside, inside = tmp_path / "outside.md", tmp_path / "context/shared/real.md"
    for target in (outside, inside):
        target.write_text("Linked")
        link = tmp_path / STYLE
        link.unlink()
        link.symlink_to(target)
        change = edit(editor, "text", "shared/style.context.md", body="New")
        if target is outside:
            with pytest.raises(NotSaved, match="outside"):
                editor.save(change)
            assert outside.read_text() == "Linked"
        else:
            editor.save(change)
            assert link.is_symlink() and inside.read_text() == "New"


@pytest.mark.skipif(os.name == "nt" or not os.getuid(), reason="Needs file permissions")
def test_a_folder_that_cannot_be_written(make, tmp_path):
    editor = make()
    change = edit(editor, "agent", "writer", description="new")
    (tmp_path / "context/agents").chmod(0o500)
    try:
        with pytest.raises(NotSaved, match="permission"):
            editor.save(change)
    finally:
        (tmp_path / "context/agents").chmod(0o700)
    assert editor.versions("agent", "writer") == []


def test_deleting_and_restoring(make, tmp_path):
    editor = make({"context/agents/spare.prompt.md": COMMENTED.replace("writer", "spare")})
    spare = tmp_path / "context/agents/spare.prompt.md"
    before = spare.read_bytes()
    with pytest.raises(Changed):
        editor.delete("agent", "spare", "old")
    editor.delete("agent", "spare", editor.open("agent", Start("file", "spare")).hash)
    assert not spare.exists()
    [gone] = editor.deleted()
    assert (gone.kind, gone.name, gone.why) == ("agent", "spare", "deleted")
    start = Start("version", version=gone.id)
    opened = editor.open("agent", start)
    assert opened.hash is None and opened.values["tools"] == ["search"]
    assert editor.save(Edit("agent", start, None, {})) == "spare"
    assert spare.read_bytes() == before and editor.deleted() == []


def test_what_is_in_use_is_not_deleted(make, tmp_path):
    editor = make()
    for kind, name, user in (("agent", "writer", "report"), ("text", BLOG, "when")):
        with pytest.raises(NotSaved, match=user):
            editor.delete(kind, name, editor.open(kind, Start("file", name)).hash)
    assert (tmp_path / WRITER).exists()


def test_restoring_an_earlier_version(make, tmp_path):
    editor = make({WRITER: COMMENTED})
    editor.save(edit(editor, "agent", "writer", name="author", body="New"))
    assert "agent: author" in (tmp_path / REPORT_FILE).read_text()
    [version] = editor.versions("agent", "author")
    start = Start("version", version=version.id)
    editor.save(Edit("agent", start, editor.open("agent", start).hash, {}))
    assert (tmp_path / WRITER).read_text() == COMMENTED
    assert "agent: writer" in (tmp_path / REPORT_FILE).read_text()


def test_a_file_that_cannot_be_read_can_be_restored(make, tmp_path):
    editor = make({WRITER: COMMENTED})
    editor.save(edit(editor, "agent", "writer", body="New"))
    (tmp_path / WRITER).write_bytes(b"---\nname: [\xff\n---\n")
    [version] = editor.versions("agent", "writer")
    start = Start("version", version=version.id)
    editor.save(Edit("agent", start, editor.open("agent", start).hash, {}))
    assert (tmp_path / WRITER).read_text() == COMMENTED
    newest = editor.versions("agent", "writer")[0]
    assert b"\xff" in (tmp_path / ".agentflow/versions" / newest.id).read_bytes()


def test_only_the_last_twenty_versions_are_kept(make, tmp_path):
    editor = make()
    for number in range(22):
        editor.save(edit(editor, "agent", "writer", body=f"Version {number}"))
    versions = editor.versions("agent", "writer")
    assert len(versions) == 20
    texts = [editor.open("agent", Start("version", version=v.id)).values["body"] for v in versions]
    assert texts[0] == "Version 20" and texts[-1] == "Version 1"
    for path in (tmp_path / ".agentflow/versions").rglob("*"):
        assert not stat.S_IMODE(path.stat().st_mode) & 0o077


def test_saving_nothing_keeps_no_version(make):
    editor = make()
    editor.save(edit(editor, "agent", "writer"))
    assert editor.versions("agent", "writer") == []

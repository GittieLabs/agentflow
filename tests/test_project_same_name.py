"""Two files that give the same name: each can be seen, renamed and deleted as itself."""
from __future__ import annotations

import pytest

from agentflow import Project, ProjectError
from agentflow.project.editing import Changed, Edit, NotThere, Start
from agentflow.project.saving import NotSaved
from tests.pretend import FILES, REPORT, SECRET, workflow

FIRST, SECOND = "context/agents/writer.prompt.md", "context/agents/second.prompt.md"
REPORT_FILE = "context/workflows/report.workflow.md"


def agent(name, text="Hi", **settings):
    lines = "".join(f"{key}: {value}\n" for key, value in {"name": name, **settings}.items())
    return f"---\n{lines}---\n{text}"


TWO = {
    FIRST: agent("writer", "WRITER {{topic}}", description="The first"),
    SECOND: agent("writer", "SECOND {{tone}}", description="The second"),
}


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)

    def build(files=None):
        for name, text in {**FILES, **REPORT, **TWO, **(files or {})}.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return Project(tmp_path)

    return build


def edit(project, kind, address, **changes):
    start = Start("file", address)
    return Edit(kind, start, project.editor.open(kind, start).hash, changes)


def delete(project, kind, address):
    project.editor.delete(kind, address, project.editor.open(kind, Start("file", address)).hash)


def called(targets, name):
    return [target for target in targets if target.name == name]


def errors(project):
    """Mistakes in the files. Some tests run where the providers' packages aren't installed."""
    return [p.message for p in project.describe().problems if p.severity == "error" and "needs a package" not in p.message]


def warnings(preview):
    return [p.message for p in preview.problems if p.severity == "warning"]


def test_both_are_listed(make):
    writers = called(make().describe().agents, "writer")
    assert [(t.address, t.file, t.same_name) for t in writers] == [
        (SECOND, SECOND, [FIRST]), (FIRST, FIRST, [SECOND])]
    assert [t.description for t in writers] == ["The second", "The first"]
    assert [t.variables for t in writers] == [["tone"], ["topic"]]
    for each in writers:
        assert any("also defined" in p.message for p in each.problems) and each.graph


def test_a_name_that_is_used_once_is_its_own_address(make):
    found = make().describe()
    [checker] = called(found.agents, "checker")
    assert (checker.address, checker.file, checker.same_name) == ("checker", "context/agents/checker.prompt.md", [])
    [report] = found.workflows
    assert (report.address, report.file) == ("report", REPORT_FILE)
    assert {text.name: text.file for text in found.texts}["shared/style.context.md"] == "context/shared/style.context.md"


def test_two_workflows(make):
    other = "context/workflows/other.workflow.md"
    project = make({
        FIRST: FILES[FIRST], SECOND: agent("second"),
        other: workflow("report", "id: only, agent: checker")["context/workflows/report.workflow.md"],
    })
    found = project.describe().workflows
    assert [(t.address, len(t.graph)) for t in found] == [(other, 1), (REPORT_FILE, 2)]
    assert [step.id for step in project.details("workflow", REPORT_FILE).steps] == ["draft", "check"]
    assert [step.id for step in project.details("workflow", other).steps] == ["only"]


def test_details_are_its_own(make):
    project = make()
    assert "SECOND" in project.details("agent", SECOND).instructions
    assert "WRITER" in project.details("agent", FIRST).instructions
    assert project.details("agent", "checker") == project.details("agent", "context/agents/checker.prompt.md")
    for nothing in ("nobody", "context/agents/no.prompt.md", "agentflow.yaml", REPORT_FILE, "../x"):
        with pytest.raises(KeyError):
            project.details("agent", nothing)


def test_opening_each(make):
    project = make()
    found = {address: project.editor.open("agent", Start("file", address)) for address in (FIRST, SECOND)}
    assert [(e.file, e.name, e.values["description"], e.same_name) for e in found.values()] == [
        (FIRST, "writer", "The first", [SECOND]), (SECOND, "writer", "The second", [FIRST])]
    assert project.editor.open("agent", Start("copy", SECOND)).values["description"] == "The second"
    assert project.editor.open("agent", Start("file", "checker")).same_name == []
    for nothing in ("agentflow.yaml", REPORT_FILE, "context/agents/no.prompt.md"):
        with pytest.raises(NotThere):
            project.editor.open("agent", Start("file", nothing))


def test_deleting_one_leaves_the_steps_to_the_other(make, tmp_path):
    project = make()
    delete(project, "agent", FIRST)
    assert errors(project) == []
    [writer] = called(project.describe().agents, "writer")
    assert (writer.address, writer.file, writer.description) == ("writer", SECOND, "The second")
    with pytest.raises(NotSaved, match="can't be deleted"):  # It's the only one now
        delete(project, "agent", "writer")
    assert (tmp_path / SECOND).exists()


def test_the_wrong_one_is_never_deleted(make, tmp_path):
    project = make()
    with pytest.raises(Changed):
        project.editor.delete("agent", "writer", project.editor.open("agent", Start("file", FIRST)).hash)
    assert (tmp_path / FIRST).exists() and (tmp_path / SECOND).exists()


@pytest.mark.parametrize("renamed, left", [(FIRST, SECOND), (SECOND, FIRST)])
def test_renaming_one_says_what_the_steps_will_use(make, tmp_path, renamed, left):
    project = make()
    change = edit(project, "agent", renamed, name="author")
    preview = project.editor.preview(change)
    assert not preview.blocked and [f.file for f in preview.files] == [renamed]
    assert warnings(preview)[:1] == [f"report uses 'writer', which will now be the one in {left}."]
    assert project.editor.save(change) == "author"
    assert errors(project) == []
    assert "agent: writer" in (tmp_path / REPORT_FILE).read_text()


def test_renaming_something_nothing_uses_says_nothing(make):
    project = make({"context/agents/a.prompt.md": agent("spare"), "context/agents/b.prompt.md": agent("spare")})
    preview = project.editor.preview(edit(project, "agent", "context/agents/a.prompt.md", name="other"))
    assert not any("will now" in message for message in warnings(preview))


def test_three_files(make):
    third = "context/agents/third.prompt.md"
    project = make({third: agent("writer")})
    assert [t.same_name for t in called(project.describe().agents, "writer")] == [
        [third, FIRST], [SECOND, FIRST], [SECOND, third]]
    preview = project.editor.preview(edit(project, "agent", third, name="author"))
    assert not preview.blocked
    assert "2 files still use the name 'writer', so report can't run." in warnings(preview)
    delete(project, "agent", third)
    assert len(called(project.describe().agents, "writer")) == 2 and errors(project)


def test_a_broken_file_whose_file_name_is_anothers_name(make):
    broken = "context/agents/checker.prompt.md"
    named = "context/agents/named.prompt.md"
    project = make({broken: "---\nname: [\n---\nHi", named: agent("checker", description="Fine"), SECOND: agent("second")})
    found = called(project.describe().agents, "checker")
    assert [(t.address, t.description, bool(t.graph)) for t in found] == [(broken, "", False), (named, "Fine", True)]
    assert project.editor.open("agent", Start("file", broken)).unreadable
    delete(project, "agent", broken)
    assert errors(project) == []


def test_a_name_that_looks_like_a_file(make):
    odd = "context/agents/odd.prompt.md"
    project = make({odd: agent("context/agents/checker.prompt.md", description="Odd"), SECOND: agent("second")})
    opened = project.editor.open("agent", Start("file", "context/agents/checker.prompt.md"))
    assert opened.file == odd  # A name comes first, as it does everywhere else


def test_editing_one_without_renaming_it(make, tmp_path):
    project = make()
    change = edit(project, "agent", SECOND, description="Better")
    assert project.editor.preview(change).tries == []  # It couldn't run
    project.editor.save(change)
    assert "Better" in (tmp_path / SECOND).read_text() and "Better" not in (tmp_path / FIRST).read_text()
    assert [v.path for v in project.editor.versions("agent", SECOND)] == ["agents/second.prompt.md"]
    assert project.editor.versions("agent", FIRST) == []


async def test_neither_can_run(make):
    async with make() as project:
        for target in ("writer", FIRST, SECOND):
            with pytest.raises(ProjectError):
                await project.start(target, "hi", kind="agent")

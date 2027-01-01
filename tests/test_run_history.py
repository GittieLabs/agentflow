"""Run history on disk."""
from __future__ import annotations

import json
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from agentflow.project.runs import RunRecord, RunStore, secret_values
from agentflow.transcript import messages_from_json, messages_to_json
from agentflow.types import Message, Role, ToolCall

SECRET = "sk-very-secret-value"


@pytest.fixture
def folder(tmp_path):
    return tmp_path / ".agentflow" / "runs"


@pytest.fixture
def store(folder):
    return RunStore(folder, {SECRET})


def record(**changes):
    return RunRecord.new(kind="workflow", target="report", message="hi", variables={"a": "b"}, **changes)


def test_a_run_can_be_read_back(folder, store):
    messages = [
        Message(role=Role.USER, content="hi"),
        Message(role=Role.ASSISTANT, content="", tool_calls=[ToolCall("c", "f", {"x": 1})]),
    ]
    run = record()
    run.steps["a"] = {"status": "completed", "output": "x", "messages": messages_to_json(messages)}
    store.create(run)
    run.answer, run.status, run.tokens = "done", "completed", {"input_tokens": 3}
    store.save(run)

    loaded = RunStore(folder, set()).get(run.id)
    assert loaded == run
    assert messages_from_json(loaded.steps["a"]["messages"]) == messages


def test_a_run_saved_by_an_earlier_version(folder, store):
    text = (Path(__file__).parent / "data" / "run-0.21.0.json").read_text()
    made = json.loads(text)["id"]
    (folder / made).mkdir(parents=True)
    (folder / made / "run.json").write_text(text)
    run = store.get(made)
    assert run.status == "completed" and run.steps["list"]["lists"] == ["items"]
    assert "results" not in run.steps["list"] and store.view(run)["steps"]["list"]["output"] == "a,b"


def test_ids_sort_by_time_and_are_unique():
    ids = {record().id for _ in range(50)}
    assert len(ids) == 50
    datetime.strptime(ids.pop()[:15], "%Y%m%d-%H%M%S")


def test_runs_are_listed_newest_first_and_unreadable_ones_are_skipped(folder, store):
    runs = [record(), record(), record()]
    for index, run in enumerate(runs):
        run.started_at = f"2026-01-0{index + 1}T00:00:00+00:00"
        store.create(run)
    (folder / "junk").mkdir()
    (folder / "20260101-000000-abcdef").mkdir()
    (folder / "20260101-000000-abcdef" / "run.json").write_text("{")
    assert [run.id for run in store.list()] == [run.id for run in reversed(runs)]


def test_no_runs_yet(store):
    assert store.list() == []


@pytest.mark.parametrize("run_id", ["../../x", "nothing", "", "20260101-000000-abcdef", "."])
def test_unknown_or_unsafe_ids(folder, store, run_id):
    (folder.parent.parent / "x").mkdir(parents=True)
    (folder.parent.parent / "x" / "run.json").write_text("{}")
    with pytest.raises(KeyError):
        store.get(run_id)
    with pytest.raises(KeyError):
        store.events(run_id)


# ── Events ───────────────────────────────────────────────────────────────────


def test_events_are_numbered_and_can_be_read_from_any_point(folder, store):
    run = record()
    store.create(run)
    events = [store.append_event(run.id, "tool_called", {"n": n}) for n in range(4)]
    assert [event.seq for event in events] == [1, 2, 3, 4]
    later = RunStore(folder, set()).events(run.id, after=2)
    assert later == events[2:]
    assert store.events(run.id, after=9) == []


def test_half_written_last_event_is_ignored(folder, store):
    run = record()
    store.create(run)
    store.append_event(run.id, "a", {})
    with (folder / run.id / "events.jsonl").open("a") as file:
        file.write('{"seq": 2, "ti')
    assert [event.seq for event in store.events(run.id)] == [1]


def test_event_data_json_cannot_hold(store):
    loop = {}
    loop["self"] = loop
    run = record()
    store.create(run)
    for data in ({"f": print}, {"loop": loop}, {("a", 1): "x"}, {"n": float("nan")}, {"b": b"\xff"}):
        store.append_event(run.id, "odd", data)
    events = store.events(run.id)
    assert len(events) == 5
    assert "print" in events[0].data["f"]


# ── Secrets ──────────────────────────────────────────────────────────────────


def test_secrets_are_hidden_everywhere(folder, store):
    run = record()
    run.message = f"use {SECRET}"
    run.error = f"401 for {SECRET}"
    run.steps["a"] = {"output": f"it is {SECRET}", "iterations": [{"output": SECRET}]}
    store.create(run)
    returned = store.append_event(run.id, "tool_result", {"raw": {"deep": [f"x{SECRET}y"], SECRET: 1}})
    text = "".join(path.read_text() for path in folder.rglob("*.*") if path.is_file())
    assert SECRET not in text and SECRET not in repr(returned)
    assert store.get(run.id).error == "401 for [hidden]"
    assert returned.data["raw"]["deep"] == ["x[hidden]y"]
    # The run itself still has the real values
    assert run.error == f"401 for {SECRET}"


def test_secrets_that_json_escapes_are_hidden(folder):
    secret = 'pass"word\\é\nx'
    store = RunStore(folder, {secret})
    run = record()
    store.create(run)
    assert store.append_event(run.id, "a", {"v": f"<{secret}>"}).data["v"] == "<[hidden]>"
    assert store.hide(f"<{secret}>") == "<[hidden]>"


def test_which_values_are_secret():
    env = {
        "OPENAI_API_KEY": "aaaaaaaaaa", "SLACK_TOKEN": "bbbbbbbbbb", "DB_PASSWORD": "cccccccccc",
        "WEBHOOK_SECRET": "dddddddddd", "SHORT_KEY": "abc", "PATH": "/usr/bin/something",
        "ODD_NAME": "eeeeeeeeee", "EMPTY_KEY": "",
    }
    assert secret_values(env, {"ODD_NAME", "MISSING"}) == {
        "aaaaaaaaaa", "bbbbbbbbbb", "cccccccccc", "dddddddddd", "eeeeeeeeee",
    }


# ── Interrupted runs ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("age, status", [(59, "running"), (61, "interrupted")])
def test_run_that_stopped_updating_was_interrupted(folder, store, age, status):
    run = record()
    store.create(run)
    path = folder / run.id / "run.json"
    data = json.loads(path.read_text())
    data["updated_at"] = (datetime.now(timezone.utc) - timedelta(seconds=age)).isoformat()
    path.write_text(json.dumps(data))
    assert store.get(run.id).status == status
    assert store.list()[0].status == status


def test_finished_runs_are_never_interrupted(folder, store):
    run = record()
    store.create(run)
    run.status = "completed"
    store.save(run)
    path = folder / run.id / "run.json"
    path.write_text(path.read_text().replace(run.updated_at[:4], "2001"))
    assert store.get(run.id).status == "completed"


# ── Files ────────────────────────────────────────────────────────────────────


def test_only_the_owner_can_read_runs(folder, store):
    run = record()
    store.create(run)
    store.append_event(run.id, "a", {})
    store.save(run)
    for path in [folder, folder / run.id]:
        assert stat.S_IMODE(path.stat().st_mode) == 0o700
    for path in (folder / run.id).iterdir():
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_history_keeps_itself_out_of_git(folder, store):
    store.create(record())
    assert (folder.parent / ".gitignore").read_text() == "*\n!.gitignore\n"


def test_saving_replaces_the_file_in_one_step(folder, store, monkeypatch):
    run = record()
    store.create(run)
    path = folder / run.id / "run.json"
    before = path.read_text()
    monkeypatch.setattr("agentflow.project.runs.os.replace", lambda *a: (_ for _ in ()).throw(OSError()))
    run.answer = "new"
    with pytest.raises(OSError):
        store.save(run)
    assert path.read_text() == before


# ── For the page ─────────────────────────────────────────────────────────────


def test_runs_saved_by_other_versions_can_be_read(folder, store):
    run = record()
    store.create(run)
    path = folder / run.id / "run.json"
    data = json.loads(path.read_text())
    del data["graph"]
    path.write_text(json.dumps({**data, "added_later": 1}))
    assert store.get(run.id).graph == []


def test_only_the_newest_runs_are_read(folder, store, monkeypatch):
    runs = [record() for _ in range(5)]
    for index, run in enumerate(runs):
        run.id = f"2026010{index + 1}-000000-abcdef"
        run.started_at = f"2026-01-0{index + 1}T00:00:00+00:00"
        store.create(run)
    (folder / "20260105-000000-abcdef" / "run.json").write_text("{")
    opened = []
    get = store.get
    monkeypatch.setattr(store, "get", lambda run_id: opened.append(run_id) or get(run_id))
    assert [run.id for run in store.list(limit=2)] == [runs[3].id, runs[2].id]
    assert opened == [runs[4].id, runs[3].id, runs[2].id]
    assert store.list(limit=0) == []


def test_limit_keeps_the_newest_of_runs_started_in_the_same_second(store):
    runs = [record() for _ in range(6)]
    for index, run in enumerate(runs):
        run.id = f"20260101-000000-{6 - index:06x}"
        run.started_at = f"2026-01-01T00:00:00.{index}+00:00"
        store.create(run)
    assert [run.id for run in store.list(limit=2)] == [runs[5].id, runs[4].id]


def test_following_returns_each_event_once(folder, store):
    run = record()
    store.create(run)
    reader = store.follow(run.id)
    assert reader.read() == []  # Nothing has been written yet
    for number in range(3):
        store.append_event(run.id, "x", {"number": number})
    assert [event.seq for event in reader.read()] == [1, 2, 3]
    assert reader.read() == []
    store.append_event(run.id, "x", {"text": "é\u2028\u0085"})
    assert [event.data for event in reader.read()] == [{"text": "é\u2028\u0085"}]
    assert [event.seq for event in store.follow(run.id, after=2).read()] == [3, 4]


def test_following_waits_for_the_rest_of_a_line(folder, store):
    run = record()
    store.create(run)
    store.append_event(run.id, "x", {"text": "é"})
    path = folder / run.id / "events.jsonl"
    whole = path.read_bytes()
    middle = whole.index("é".encode()) + 1  # Half way through a character
    path.write_bytes(whole[:middle])
    reader = store.follow(run.id)
    assert reader.read() == []
    path.write_bytes(whole)
    assert [event.data for event in reader.read()] == [{"text": "é"}]


def test_following_skips_a_damaged_line(folder, store):
    run = record()
    store.create(run)
    store.append_event(run.id, "x", {})
    with open(folder / run.id / "events.jsonl", "a") as file:
        file.write("{\n")
    store.append_event(run.id, "x", {})
    assert [event.seq for event in store.follow(run.id).read()] == [1, 2]


def test_following_an_unknown_run(store):
    with pytest.raises(KeyError):
        store.follow("20260101-000000-abcdef")


def test_view_leaves_out_conversations_and_secrets(store):
    run = record()
    run.answer = SECRET
    run.steps["a"] = {
        "status": "running", "output": SECRET, "messages": "[]",
        "iterations": [{"input": "i", "output": "o", "messages": "[]"}],
    }
    view = store.view(run)
    assert view["id"] == run.id and view["answer"] == "[hidden]"
    assert view["steps"]["a"] == {
        "status": "running", "output": "[hidden]", "iterations": 1,  # What each did is in its events
    }
    run.status = "interrupted"
    assert store.view(run)["steps"]["a"]["status"] == "cancelled"
    assert run.steps["a"]["status"] == "running" and run.steps["a"]["messages"] == "[]"


def test_summaries_read_finished_runs_once(folder, store):
    done, going, lost = record(), record(), record()
    for run in (done, going, lost):
        store.create(run)
    done.status, done.finished_at = "completed", "2026-01-01T00:00:00+00:00"
    store.save(done)
    path = folder / lost.id / "run.json"
    old = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    data = json.loads(path.read_text())
    path.write_text(json.dumps({**data, "updated_at": old}))
    found = {run.id: run.status for run in store.summaries()}
    assert found == {done.id: "completed", going.id: "running", lost.id: "interrupted"}

    (folder / done.id / "run.json").write_text("{")  # Not read again
    going.status = "failed"
    store.save(going)
    store.save(lost)  # Its program was only paused
    found = {run.id: run.status for run in store.summaries()}
    assert found == {done.id: "completed", going.id: "failed", lost.id: "running"}

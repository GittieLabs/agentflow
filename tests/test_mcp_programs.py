"""Using the tools of an MCP server that is a program, and never leaving one running."""
from __future__ import annotations

import asyncio
import json
import logging
import time

import pytest

pytest.importorskip("mcp")

from agentflow.tools import _connect  # noqa: E402
from agentflow.tools._connect import Connections  # noqa: E402
from agentflow.tools._safe import ToolFailed  # noqa: E402
from tests.mcp_servers import left_running, of_program, program  # noqa: E402

KEY = "secret-file-key-9"
ENV = {"FILES_TOKEN": KEY, "OTHER_TOKEN": "never-given-to-it", "PATH": "/usr/bin:/bin"}


@pytest.fixture
def started(tmp_path):
    return tmp_path / "started.txt"


@pytest.fixture
async def connections(tmp_path, started):
    made = Connections(tmp_path, ENV)
    yield made
    await made.close()
    assert left_running(started) == []


async def use(connections, server, tool, values=None, **changes):
    return await connections.use(of_program(server, tool, **changes), values or {})


async def test_what_a_program_is_given(connections, started, tmp_path, monkeypatch):
    monkeypatch.setenv("OTHER_TOKEN", "never-given-to-it")
    server = program(started=started, env=("FILES_TOKEN",))
    found = json.loads((await use(connections, server, "env")).text)
    assert "FILES_TOKEN" in found["names"] and "PATH" in found["names"]
    assert "OTHER_TOKEN" not in found["names"]
    assert found["folder"] == str(tmp_path.resolve())


async def test_a_variable_that_isnt_set_starts_nothing(connections, started):
    called = await use(connections, program(started=started, env=("MISSING",)), "pid")
    assert (called.failed, called.text) == (True, "MISSING isn't set. Add it to .env, then restart.")
    assert not started.exists()


@pytest.mark.parametrize("kind", ["good", "old", "noisy"])
async def test_programs_that_work(connections, started, kind):
    called = await use(connections, program(kind, started, env=("FILES_TOKEN",)), "search", {"query": "a"})
    assert (called.failed, called.text) == (False, "found a")


async def test_an_older_one_that_ignores_the_newest_greeting(connections, started):
    called = await use(connections, program("old_and_quiet", started), "pid")
    assert not called.failed


async def test_ten_first_uses_start_one(connections, started):
    server = program(started=started)
    found = await asyncio.gather(*(use(connections, server, "pid") for _ in range(10)))
    assert len({each.text for each in found}) == 1
    assert len(started.read_text().split()) == 1


async def test_two_runs_have_two(connections, started, tmp_path):
    other = Connections(tmp_path, ENV)
    server = program(started=started)
    first, second = await use(connections, server, "pid"), await use(other, server, "pid")
    await other.close()
    assert first.text != second.text
    assert left_running(started) == [int(first.text)]


async def test_a_program_that_dies(connections, started):
    called = await use(connections, program("dies", started, env=("FILES_TOKEN",)), "pid")
    assert called.failed
    assert called.text == "Files stopped before it was ready. It said:\nfirst line\ncan't use [hidden]"


async def test_a_program_that_doesnt_exist(connections):
    with pytest.raises(ToolFailed, match="^Couldn't start Files: there is no program called 'uvz'.$"):
        await connections.offered(program(command="uvz", args=()))


async def test_a_program_that_never_answers(connections, started, monkeypatch):
    monkeypatch.setattr(_connect, "START_SECONDS", 0.5)
    called = await use(connections, program("silent", started), "pid")
    assert (called.failed, called.text) == (True, "Files wasn't ready after 0.5 seconds.")
    assert len(started.read_text().split()) == 1
    assert (await use(connections, program("silent", started), "pid")).failed
    assert len(started.read_text().split()) == 1  # It isn't started again


async def test_a_program_that_stops_halfway(connections, started):
    server = program(started=started)
    called = await use(connections, server, "stop")
    assert (called.failed, called.text) == (
        True, "Files stopped before it had answered. What was asked may have been done.")
    called = await use(connections, server, "pid")
    assert (called.failed, called.text) == (
        True, "Files has stopped, and isn't started again in the same run.")
    assert len(started.read_text().split()) == 1


async def test_an_answer_that_is_too_big(connections, started):
    called = await use(connections, program(started=started), "big")
    assert (called.failed, called.text) == (True, "The answer is over 1 MB.")


async def test_keys_in_what_it_prints(connections, started, caplog):
    with caplog.at_level(logging.DEBUG):
        called = await use(connections, program("noisy", started, env=("FILES_TOKEN",)), "say_key")
        await connections.close()
    assert called.text == "my key is [hidden]"
    printed = [each.getMessage() for each in caplog.records if each.name == "agentflow.servers"]
    assert "files: my key is [hidden]" in printed
    assert max(map(len, printed)) < 2_100
    assert KEY not in " ".join(f"{each.getMessage()} {each.exc_text}" for each in caplog.records)


@pytest.mark.parametrize("before, key", [
    ("z" * 9_990, KEY),
    ("at ", "".join(f"{number:05}" for number in range(3_000))),
], ids=["after much else", "a very long key"])
async def test_part_of_a_key_in_a_very_long_line(tmp_path, started, caplog, before, key):
    made = Connections(tmp_path, {**ENV, "FILES_TOKEN": key, "BEFORE": before})
    with caplog.at_level(logging.DEBUG):
        assert not (await use(made, program("long_line", started, env=("FILES_TOKEN", "BEFORE")), "pid")).failed
        await made.close()
    printed = [each.getMessage() for each in caplog.records if each.name == "agentflow.servers"]
    assert printed[-1] == "files: the next line"
    assert not any(key[at:at + 7] in line for line in printed for at in range(len(key) - 6))


@pytest.mark.parametrize("kind", ["good", "stubborn"])
async def test_none_is_left_after_closing(tmp_path, started, kind):
    made = Connections(tmp_path, ENV)
    assert not (await use(made, program(kind, started), "pid")).failed
    going = asyncio.create_task(use(made, program(kind, started), "slow"))
    await asyncio.sleep(0.1)
    began = time.monotonic()
    await made.close()
    assert time.monotonic() - began < 6
    assert left_running(started) == []
    assert (await asyncio.wait_for(going, 2)).failed
    await made.close()  # Twice does no harm


@pytest.mark.parametrize("kind", ["good", "silent"])
async def test_none_is_left_after_a_cancel(tmp_path, started, kind):
    made = Connections(tmp_path, ENV)
    going = asyncio.create_task(use(made, program(kind, started), "slow"))
    while not started.exists():
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.2)
    going.cancel()
    with pytest.raises(asyncio.CancelledError):
        await going
    await made.close()
    assert left_running(started) == []


async def test_nothing_starts_after_closing(tmp_path, started):
    made = Connections(tmp_path, ENV)
    await made.close()
    assert (await use(made, program(started=started), "pid")).failed
    assert not started.exists()
71732

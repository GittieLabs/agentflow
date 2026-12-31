"""Sending a run to the page as it happens."""
from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import asdict
from typing import Any

from agentflow._threads import in_thread
from agentflow.project.runs import SILENT_AFTER, RunRecord, RunStore
from agentflow.server.live import LiveRun

LONGEST_TEXT = 20_000
BATCH = 200
QUIET = 15.0  # Seconds before sending something to show that the server is still there


async def follow(
    store: RunStore, run_id: str, live: LiveRun | None, after: int, closing: Callable[[], bool]
) -> AsyncIterator[str]:
    """Yield a run's events and state, then changes to them until it ends.

    Args:
        live: The run, if this server started it and it hasn't ended.
        after: The last event the page already has.
        closing: Whether the server is stopping.
    """
    reader = store.follow(run_id, after)
    seen: object = None
    sent_at = time.monotonic()
    while not closing():
        version = live.version if live else await in_thread(_last_change, store, run_id)
        if version != seen:
            seen = version
            # The state comes first: once it says the run has ended, there are no more events
            try:
                record = live.run.record if live else await in_thread(store.get, run_id)
            except KeyError:  # Deleted
                return
            state = _state(store, record, live)
            events = await in_thread(reader.read)
            for start in range(0, len(events), BATCH):
                batch = events[start:start + BATCH]
                yield _message("events", [_shown(event) for event in batch], batch[-1].seq)
            yield _message("state", state)
            if state["run"]["status"] != "running":
                return
            sent_at = time.monotonic()
        elif time.monotonic() - sent_at > QUIET:
            yield ": still here\n\n"
            sent_at = time.monotonic()
        await asyncio.sleep(0.25 if live else 1)


def _last_change(store: RunStore, run_id: str) -> object:
    """Return something that differs once another program has changed a run."""
    found: list[object] = []
    for name in ("run.json", "events.jsonl"):
        try:
            status = os.stat(store.folder / run_id / name)
        except OSError:
            found.append(None)
        else:
            found.append((status.st_mtime_ns, status.st_size))
            if name == "run.json":  # Silence for this long means it was interrupted
                found.append(time.time() - status.st_mtime > SILENT_AFTER.total_seconds() + 1)
    return found


def _state(store: RunStore, record: RunRecord, live: LiveRun | None) -> dict[str, Any]:
    view = store.view(record)
    return {
        "run": {**_cut(view), "answer": view["answer"], "message": view["message"]},
        "approvals": [approval.shown() for approval in live.approvals] if live else [],
        "mine": live is not None and live.is_running,
    }


def _shown(event: Any) -> dict[str, Any]:
    shown = asdict(event)
    shown["data"].pop("raw_result", None)  # The result again, as the tool returned it
    return _cut(shown)


def _cut(value: Any) -> Any:
    """Shorten long text, which would make the page slow."""
    if isinstance(value, str) and len(value) > LONGEST_TEXT:
        left = len(value) - LONGEST_TEXT
        return f"{value[:LONGEST_TEXT]}… ({left} more characters are in the run's folder)"
    if isinstance(value, dict):
        return {key: _cut(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_cut(item) for item in value]
    return value


def _message(kind: str, data: Any, last: int | None = None) -> str:
    number = f"id: {last}\n" if last is not None else ""
    return f"event: {kind}\n{number}data: {json.dumps(data)}\n\n"

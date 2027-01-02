"""Run history: what each run did, kept as files in the project."""
from __future__ import annotations

import json
import logging
import math
import os
import re
import secrets as random
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal, TypeVar

logger = logging.getLogger("agentflow.project")

RunKind = Literal["workflow", "agent"]
RecordKind = Literal["workflow", "agent", "ask"]  # "ask" until something is chosen
RunStatus = Literal[
    "running", "completed", "completed_with_errors", "failed", "cancelled", "interrupted"
]
HIDDEN = "[hidden]"
IGNORE_HISTORY = "*\n!.gitignore\n"  # Contents of .agentflow/.gitignore
SILENT_AFTER = timedelta(seconds=60)  # A live run updates its record every few seconds

_ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}")
_STAMP = 15  # Length of the date and time in an id
_SECRET_ENDINGS = ("_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
_SHORTEST_SECRET = 8  # Hiding shorter values would blank out ordinary text


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def valid_unicode(text: str) -> str:
    """Show characters that can't be written as UTF-8 as codes.

    Python uses them for file names in other encodings, and a model's reply can
    contain half of an emoji.
    """
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


@dataclass
class RunRecord:
    """What is known about a run.

    Each of ``steps`` has a status, input, output, messages, iterations, tokens,
    ``lists``, the names of its results that are lists, and since 0.22.0 ``results``, the
    name and value of each one that was promised.
    Since 0.25.0 a step that wasn't on a chosen path has the status ``not_chosen``, and one that
    chose has ``chose``, with the ``paths`` it took, the steps those lead ``to``, and ``why``.
    ``graph`` is the workflow as it was when the run started, with an id, agent,
    handler, repeats and next for each step. Since 0.19.0 also with when it runs, and where
    its inputs and the list it repeats for come from.
    ``files`` says which version of each config file it used: its file, kind, name, whether only
    on a condition (``maybe``), and where it stood in Git. It is empty without Git.
    Since 0.26.0 a run can begin by choosing what answers its message. Then ``asked`` has the
    ``kind`` and ``name`` of each place it went to, ``how`` that was chosen, and ``why``, and
    ``needs`` names values that what was chosen lacked.
    """

    id: str
    kind: RecordKind
    target: str
    message: str
    variables: dict[str, str]
    started_at: str
    updated_at: str
    status: RunStatus = "running"
    finished_at: str | None = None
    tokens: dict[str, int] = field(default_factory=dict)
    answer: str = ""
    error: str | None = None
    steps: dict[str, dict[str, Any]] = field(default_factory=dict)
    graph: list[dict[str, Any]] = field(default_factory=list)
    unsaved: bool = False  # Whether it tried a change that hadn't been saved
    files: list[dict[str, Any]] = field(default_factory=list)
    asked: list[dict[str, Any]] | None = None  # None if it didn't begin by choosing
    needs: list[str] = field(default_factory=list)

    @classmethod
    def new(
        cls, *, kind: RecordKind, target: str, message: str, variables: Mapping[str, str]
    ) -> RunRecord:
        started = now()
        stamp = datetime.fromisoformat(started).strftime("%Y%m%d-%H%M%S")
        return cls(
            id=f"{stamp}-{random.token_hex(3)}", kind=kind, target=target, message=message,
            variables=dict(variables), started_at=started, updated_at=started,
        )


@dataclass(frozen=True)
class RunSummary:
    """Enough about a run to list it."""

    id: str
    kind: RecordKind
    target: str
    message: str
    status: RunStatus
    started_at: str
    finished_at: str | None
    unsaved: bool = False


Listed = TypeVar("Listed", RunRecord, RunSummary)


@dataclass(frozen=True)
class RunEvent:
    seq: int  # Starts at 1
    time: str
    type: str
    data: dict[str, Any]


def secret_values(env: Mapping[str, str], names: Iterable[str] = ()) -> set[str]:
    """Return the values that must not be written to disk.

    Args:
        names: Variables known to hold keys, whatever they are called.
    """
    known = set(names)
    return {
        value for name, value in env.items()
        if len(value) >= _SHORTEST_SECRET
        and (name in known or name.upper().endswith(_SECRET_ENDINGS))
    }


class RunStore:
    """Reads and writes ``.agentflow/runs/``. Secrets are hidden in everything written."""

    def __init__(self, folder: Path, secrets: Iterable[str]) -> None:
        self.folder = folder
        self._secrets: list[str] = []
        self._last_seq: dict[str, int] = {}
        self._finished: dict[str, RunSummary] = {}
        self.add_secrets(secrets)

    # ── Hiding secrets ───────────────────────────────────────────────────────

    def add_secrets(self, secrets: Iterable[str]) -> None:
        """Hide these from now on, as well as those already known."""
        # Text that is already JSON, such as a saved conversation, has them escaped
        forms = {
            form
            for secret in secrets
            for form in (
                secret, json.dumps(secret)[1:-1], json.dumps(secret, ensure_ascii=False)[1:-1]
            )
        }
        self._secrets = sorted(forms.union(self._secrets), key=len, reverse=True)

    def hide(self, text: str) -> str:
        """Replace secrets in some text, and make sure it can be saved."""
        for secret in self._secrets:
            text = text.replace(secret, HIDDEN)
        return valid_unicode(text)

    def has_secret(self, text: str) -> bool:
        return any(secret in text for secret in self._secrets)

    def clean(self, value: Any, inside: tuple[int, ...] = ()) -> Any:
        """Return a copy that JSON can hold, with secrets hidden."""
        if value is None or isinstance(value, (bool, int)):
            return value
        if isinstance(value, float) and math.isfinite(value):
            return value
        if isinstance(value, str):
            return self.hide(value)
        if isinstance(value, (Mapping, list, tuple, set, frozenset)):
            if id(value) in inside:
                return "[contains itself]"
            inside = (*inside, id(value))
            if isinstance(value, Mapping):
                return {self.hide(str(k)): self.clean(v, inside) for k, v in value.items()}
            return [self.clean(item, inside) for item in value]
        try:
            return self.hide(repr(value))
        except Exception:
            return f"[{type(value).__name__}]"

    # ── Runs ─────────────────────────────────────────────────────────────────

    def create(self, record: RunRecord) -> None:
        """Start a run's folder."""
        home = self.folder.parent
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        ignore = home / ".gitignore"
        if not ignore.exists():
            ignore.write_text(IGNORE_HISTORY, encoding="utf-8")
        self.folder.mkdir(mode=0o700, exist_ok=True)
        (self.folder / record.id).mkdir(mode=0o700)
        self._last_seq[record.id] = 0
        self.save(record)

    def save(self, record: RunRecord) -> None:
        """Write a run's record, replacing the old one in a single step."""
        record.updated_at = now()
        data = asdict(record)
        for name in (
            "target", "message", "variables", "answer", "error", "steps", "graph", "files", "asked",
        ):
            data[name] = self.clean(data[name])
        path = self._path(record.id) / "run.json"
        temporary = path.with_name("run.json.tmp")
        try:
            with open(temporary, "w", encoding="utf-8", opener=_private) as file:
                json.dump(data, file, ensure_ascii=False, indent=2)
            os.replace(temporary, path)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise

    def get(self, run_id: str) -> RunRecord:
        """Read a run.

        Raises:
            KeyError: if there is no such run, or its record can't be read.
        """
        try:
            text = (self._path(run_id) / "run.json").read_text(encoding="utf-8")
            known = {field.name for field in fields(RunRecord)}
            # Later versions may save more
            record = RunRecord(**{k: v for k, v in json.loads(text).items() if k in known})
            silent = datetime.now(timezone.utc) - datetime.fromisoformat(record.updated_at)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            raise KeyError(run_id) from exc
        if record.status == "running" and silent > SILENT_AFTER:
            record.status = "interrupted"
        return record

    def list(self, limit: int | None = None) -> list[RunRecord]:
        """Return readable runs, newest first."""
        return self._newest(self.get, limit)

    def summaries(self, limit: int | None = None) -> list[RunSummary]:
        """Like ``list``, without reading finished runs again each time."""
        return self._newest(self._summary, limit)

    def _summary(self, run_id: str) -> RunSummary:
        if run_id in self._finished:
            return self._finished[run_id]
        record = self.get(run_id)
        summary = RunSummary(**{f.name: getattr(record, f.name) for f in fields(RunSummary)})
        if summary.finished_at:
            self._finished[run_id] = summary
        return summary

    def _newest(self, read: Callable[[str], Listed], limit: int | None) -> list[Listed]:
        names = [path.name for path in self.folder.iterdir()] if self.folder.is_dir() else []
        records: list[Listed] = []
        for name in sorted(names, reverse=True):
            # Names give the time only to the second, so finish the last second begun
            if limit is not None and len(records) >= limit:
                if not records or name[:_STAMP] != records[-1].id[:_STAMP]:
                    break
            try:
                records.append(read(name))
            except KeyError:
                logger.debug("Skipping %s, which isn't a readable run", name)
        records.sort(key=lambda record: record.started_at, reverse=True)
        return records[:limit]

    def view(self, record: RunRecord) -> dict[str, Any]:
        """Return a run for showing to a person: no secrets, and no conversations."""
        steps = {
            name: {
                **{key: value for key, value in step.items() if key != "messages"},
                # Only how many. What each did is in its events, and there can be thousands
                "iterations": len(step.get("iterations", ())),
            }
            for name, step in record.steps.items()
        }
        if record.status != "running":  # Its program may have stopped without saying so
            for step in steps.values():
                if step["status"] == "running":
                    step["status"] = "cancelled"
        shown = {f.name: getattr(record, f.name) for f in fields(record)}
        return self.clean({**shown, "steps": steps})

    def _path(self, run_id: str) -> Path:
        if not _ID.fullmatch(run_id):  # Also keeps paths inside the folder
            raise KeyError(run_id)
        return self.folder / run_id

    # ── Events ───────────────────────────────────────────────────────────────

    def append_event(self, run_id: str, event_type: str, data: Mapping[str, Any]) -> RunEvent:
        """Add an event to a run, and return it as written."""
        path = self._path(run_id) / "events.jsonl"
        if run_id not in self._last_seq:
            earlier = self.events(run_id)
            self._last_seq[run_id] = earlier[-1].seq if earlier else 0
        event = RunEvent(self._last_seq[run_id] + 1, now(), event_type, self.clean(data))
        with open(path, "a", encoding="utf-8", opener=_private) as file:
            file.write(json.dumps(asdict(event), ensure_ascii=False) + "\n")
        self._last_seq[run_id] = event.seq
        return event

    def events(self, run_id: str, after: int = 0) -> list[RunEvent]:
        """Return a run's events that come after a given one.

        Raises:
            KeyError: if there is no such run.
        """
        return self.follow(run_id, after).read()

    def follow(self, run_id: str, after: int = 0) -> EventReader:
        """Read a run's events as they are written, by any program.

        Raises:
            KeyError: if there is no such run.
        """
        folder = self._path(run_id)
        if not folder.is_dir():
            raise KeyError(run_id)
        return EventReader(folder / "events.jsonl", after)


class EventReader:
    """Reads an event file bit by bit."""

    def __init__(self, path: Path, after: int) -> None:
        self._path = path
        self._after = after
        self._position = 0

    def read(self) -> list[RunEvent]:
        """Return the events written since the last call."""
        try:
            with open(self._path, "rb") as file:
                file.seek(self._position)
                new = file.read()
        except FileNotFoundError:
            return []
        complete = new[: new.rfind(b"\n") + 1]  # The last line may still be being written
        self._position += len(complete)
        events = []
        # Not splitlines(), which also splits at characters that JSON leaves unescaped
        for line in complete.decode("utf-8", errors="replace").split("\n"):
            try:
                event = RunEvent(**json.loads(line))
            except (ValueError, TypeError):
                continue  # The end of the file, or a line cut short by a crash
            if event.seq > self._after:
                events.append(event)
        return events


def _private(path: str, flags: int) -> int:
    return os.open(path, flags, 0o600)

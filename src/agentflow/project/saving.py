"""Writing config files, and keeping what was in them before."""
from __future__ import annotations

import os
import secrets
import stat
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from agentflow.config.parser import parse_prompt_string
from agentflow.project.checks import name_of
from agentflow.project.problems import Problem, not_permitted

KEPT = 20  # Earlier versions of each file
Why = Literal["edited", "renamed", "deleted"]
_KINDS = {".prompt.md": "agent", ".context.md": "text", ".workflow.md": "workflow"}
_STAMP = "%Y%m%d-%H%M%S-%f"


class NotSaved(Exception):
    """A change couldn't be saved, and nothing was. The message is for a person."""

    def __init__(self, message: str, problems: list[Problem] | None = None) -> None:
        super().__init__(message)
        self.problems = problems or []


@dataclass(frozen=True)
class FileChange:
    """One file's text before and after. None means that there is no file."""

    path: Path
    before: str | None
    after: str | None
    why: Why
    moved_to: Path | None = None


@dataclass(frozen=True)
class Version:
    """A file as it was before a change."""

    id: str
    kind: str
    name: str
    path: str  # In the context folder
    saved_at: str
    why: str  # What was about to happen to it


class Versions:
    """Earlier versions, as whole files in ``.agentflow/versions/``."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def of(self, path: Path) -> list[Version]:
        """Return the versions of a file in the context folder, newest first."""
        files = (self._folder / path).glob("*.md")
        return [self._version(file) for file in sorted(files, reverse=True)]

    def latest(self) -> list[Version]:
        """Return the newest version of each file, newest first."""
        newest: dict[Path, Path] = {}
        for file in sorted(self._folder.rglob("*.md")):
            if file.is_file():
                newest[file.parent] = file
        return [self._version(file) for file in sorted(
            newest.values(), key=lambda file: file.name, reverse=True)]

    def find(self, id: str) -> Version:
        """Return a version.

        Raises:
            KeyError: if there is no such version. An id can't lead to another file.
        """
        for file in self._folder.rglob("*.md"):
            if file.is_file() and self._id(file) == id:
                return self._version(file)
        raise KeyError(id)

    def text(self, version: Version) -> str:
        return (self._folder / version.id).read_bytes().decode("utf-8", "surrogateescape")

    def add(self, path: Path, text: str, why: Why) -> Path:
        """Keep a file's text, and return where."""
        folder = self._folder / path
        for parent in (folder, *folder.parents):
            if parent == self._folder.parent:
                break
            parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            parent.chmod(0o700)
        stamp = datetime.now(timezone.utc).strftime(_STAMP)
        file = folder / f"{stamp}-{secrets.token_hex(3)}-{why}.md"
        with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
            out.write(text.encode("utf-8", "surrogateescape"))
        return file

    def move(self, path: Path, to: Path) -> None:
        """Keep a file's versions with it when it is renamed."""
        old, new = self._folder / path, self._folder / to
        new.mkdir(mode=0o700, parents=True, exist_ok=True)
        for file in old.glob("*.md"):
            file.rename(new / file.name)
        old.rmdir()

    def tidy(self, path: Path) -> None:
        """Remove the oldest versions of a file."""
        for file in sorted((self._folder / path).glob("*.md"), reverse=True)[KEPT:]:
            file.unlink()

    def _id(self, file: Path) -> str:
        return file.relative_to(self._folder).as_posix()

    def _version(self, file: Path) -> Version:
        path = file.parent.relative_to(self._folder)
        kind = next((kind for ending, kind in _KINDS.items() if path.name.endswith(ending)), "")
        stamp, _, why = file.stem.rsplit("-", 2)
        try:
            settings = parse_prompt_string(file.read_bytes().decode("utf-8"))[0]
        except Exception:  # Broken files are worth keeping too
            settings = {}
        if kind == "text":
            name = path.name if path.parent.name == "agents" else path.as_posix()
        else:
            name = name_of(path, settings)
        saved = datetime.strptime(stamp, _STAMP).replace(tzinfo=timezone.utc)
        return Version(self._id(file), kind, name, path.as_posix(), saved.isoformat(), why)


def write_all(root: Path, versions: Versions, changes: list[FileChange]) -> None:
    """Make every change, or none of them.

    Raises:
        FileExistsError: if a file isn't as it was expected to be.
        NotSaved: if a file can't be written.
    """
    undo: list[Callable[[], object]] = []
    at = root
    try:
        targets = []
        for change in changes:
            at = change.path
            target = at.resolve()
            if not target.is_relative_to(root.resolve()):
                raise NotSaved(f"{at.name} is a link to somewhere outside the project's files.")
            if _text_of(target) != change.before:
                raise FileExistsError(at)
            targets.append(target)
        for change in changes:
            if change.before is not None:
                at = change.path
                kept = versions.add(at.relative_to(root), change.before, change.why)
                undo.append(lambda kept=kept: _forget(kept))
        for change, target in zip(changes, targets):
            at = change.path
            if not target.parent.is_dir():
                target.parent.mkdir()
                undo.append(target.parent.rmdir)
            if change.after is None:
                mode = stat.S_IMODE(target.stat().st_mode)
                at.unlink()
                undo.append(lambda c=change, t=target, m=mode: _write(t, c.before or "", m))
            elif change.before is None:
                _write(target, change.after, None)
                undo.append(target.unlink)
            else:
                mode = stat.S_IMODE(target.stat().st_mode)
                _write(target, change.after, mode)
                undo.append(lambda c=change, t=target, m=mode: _write(t, c.before or "", m))
    except BaseException as exc:
        for step in reversed(undo):
            step()
        if isinstance(exc, FileExistsError) or not isinstance(exc, OSError):
            raise
        if isinstance(exc, PermissionError):
            problem = not_permitted(at)
            raise NotSaved(f"{problem.message} {problem.fix}") from exc
        raise NotSaved(f"{at.name} couldn't be written: {exc.strerror}.") from exc
    for change in changes:
        path = change.path.relative_to(root)
        if change.moved_to:
            versions.move(path, change.moved_to.relative_to(root))
            path = change.moved_to.relative_to(root)
        versions.tidy(path)


def _text_of(path: Path) -> str | None:
    try:
        return path.read_bytes().decode("utf-8", "surrogateescape")
    except FileNotFoundError:
        return None


def _write(path: Path, text: str, mode: int | None) -> None:
    """Replace a file at once, so that nothing ever reads half of it."""
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        with open(temporary, "xb") as file:
            file.write(text.encode("utf-8", "surrogateescape"))
            file.flush()
            os.fsync(file.fileno())
        if mode is not None:
            temporary.chmod(mode)
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _forget(kept: Path) -> None:
    """Remove a version, and the folders made for it."""
    kept.unlink()
    for folder in kept.parents:
        if folder.name == ".agentflow" or any(folder.iterdir()):
            break
        folder.rmdir()

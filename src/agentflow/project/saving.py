"""Writing config files, and keeping what was in them before."""
from __future__ import annotations

import logging
import os
import re
import secrets
import shutil
import stat
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from agentflow.config.parser import parse_prompt_string
from agentflow.project.checks import name_of
from agentflow.project.domains import ROUTER_FILE
from agentflow.project.problems import Problem, not_permitted

logger = logging.getLogger(__name__)

KEPT = 20  # Earlier versions of each file
Why = Literal["edited", "renamed", "deleted"]
_KINDS = {".prompt.md": "agent", ".context.md": "text", ".workflow.md": "workflow",
          ".tool.md": "tool", ".server.md": "server", ".domain.md": "domain"}
_STAMP = "%Y%m%d-%H%M%S-%f"
_FILE = re.compile(r"(\d{8}-\d{6}-\d{6})-[0-9a-f]{6}-(edited|renamed|deleted)\.md")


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
        files = filter(_is_version, (self._folder / path).glob("*.md"))
        return [self._version(file) for file in sorted(files, reverse=True)]

    def latest(self) -> list[Version]:
        """Return the newest version of each file, newest first."""
        newest: dict[Path, Path] = {}
        for file in sorted(self._folder.rglob("*.md")):
            if _is_version(file):
                newest[file.parent] = file
        return [self._version(file) for file in sorted(
            newest.values(), key=lambda file: file.name, reverse=True)]

    def find(self, id: str) -> Version | None:
        """Return a version, if there is one. An id can't lead to another file."""
        for file in self._folder.rglob("*.md"):
            if _is_version(file) and self._id(file) == id:
                return self._version(file)
        return None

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
        try:
            with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
                out.write(text.encode("utf-8", "surrogateescape"))
        except OSError:
            if file.exists():
                _forget(file)  # Half a file is no use
            raise
        return file

    def move(self, path: Path, to: Path) -> None:
        """Keep a file's versions with it when it is renamed."""
        old, new = self._folder / path, self._folder / to
        new.mkdir(mode=0o700, parents=True, exist_ok=True)
        for file in filter(_is_version, old.glob("*.md")):
            file.rename(new / file.name)
        if not any(old.iterdir()):  # Finder may have left something
            old.rmdir()

    def tidy(self, path: Path) -> None:
        """Remove the oldest versions of a file."""
        files = filter(_is_version, (self._folder / path).glob("*.md"))
        for file in sorted(files, reverse=True)[KEPT:]:
            file.unlink()

    def _id(self, file: Path) -> str:
        return file.relative_to(self._folder).as_posix()

    def _version(self, file: Path) -> Version:
        path = file.parent.relative_to(self._folder)
        kind = "router" if path == Path(ROUTER_FILE) else next(
            (kind for ending, kind in _KINDS.items() if path.name.endswith(ending)), "")
        stamp, _, why = file.stem.rsplit("-", 2)
        try:
            settings = parse_prompt_string(file.read_bytes().decode("utf-8"))[0]
        except Exception:  # Broken files are worth keeping too
            settings = {}
        if kind == "text":
            name = path.name if path.parent.name == "agents" else path.as_posix()
        else:
            name = kind if kind == "router" else name_of(path, settings)
        saved = datetime.strptime(stamp, _STAMP).replace(tzinfo=timezone.utc)
        return Version(self._id(file), kind, name, path.as_posix(), saved.isoformat(), why)


def _is_version(file: Path) -> bool:
    found = _FILE.fullmatch(file.name)
    try:
        return bool(found and datetime.strptime(found[1], _STAMP)) and file.is_file()
    except ValueError:
        return False


def write_all(root: Path, versions: Versions, changes: list[FileChange]) -> None:
    """Make every change, or none of them.

    Raises:
        FileExistsError: if a file isn't as it was expected to be.
        NotSaved: if a file can't be written.
    """
    undo: list[Callable[[], object]] = []
    kept: list[Path] = []
    spare: list[Path] = []  # Temporary files
    at = root
    try:
        ready = []
        for change in changes:
            at = change.path
            target = at.resolve()
            if not target.is_relative_to(root.resolve()):
                raise NotSaved(f"{at.name} is a link to somewhere outside the project's files.")
            if _text_of(target) != change.before:
                raise FileExistsError(at)
            ready.append((change, target))
        for change, _ in ready:
            if change.before is not None:
                at = change.path
                kept.append(versions.add(at.relative_to(root), change.before, change.why))

        # Everything that needs room is done first, so that what follows only moves files
        moves = []
        for change, target in ready:
            at = change.path
            if change.after is None:
                moves.append((change, target, None, None))
                continue
            if not target.parent.is_dir():
                target.parent.mkdir()
                undo.append(target.parent.rmdir)
            old = None
            if change.before is not None:
                old = _beside(target)
                spare.append(old)
                shutil.copy2(target, old)
            new = _beside(target)
            spare.append(new)
            _write(new, change.after, old)
            moves.append((change, target, new, old))

        for change, target, new, old in sorted(moves, key=lambda move: move[2] is None):
            at = change.path
            if _text_of(target) != change.before:
                raise FileExistsError(at)
            if new is None:  # The link itself is moved, if it is one
                aside = _beside(at)
                os.replace(at, aside)
                spare.append(aside)
                undo.append(lambda path=at, aside=aside: os.replace(aside, path))
            else:
                os.replace(new, target)
                undo.append(
                    target.unlink if old is None
                    else lambda target=target, old=old: os.replace(old, target))
    except BaseException as exc:
        stuck = False
        for step in reversed(undo):
            try:
                step()
            except OSError:
                logger.exception("A change that failed couldn't be undone")
                stuck = True
        if stuck:  # The temporary files and versions may be all there is
            raise NotSaved(
                f"{at.name} couldn't be written, and some files couldn't be put back. "
                "Look in Earlier versions for what they were."
            ) from exc
        for path in kept:
            _forget(path)
        _remove(spare)
        if isinstance(exc, FileExistsError) or not isinstance(exc, OSError):
            raise
        if isinstance(exc, PermissionError):
            problem = not_permitted(at)
            raise NotSaved(f"{problem.message} {problem.fix}") from exc
        raise NotSaved(f"{at.name} couldn't be written: {exc.strerror}.") from exc

    _remove(spare)
    for change in changes:
        path = change.path.relative_to(root)
        try:
            if change.moved_to:
                versions.move(path, change.moved_to.relative_to(root))
                path = change.moved_to.relative_to(root)
            versions.tidy(path)
        except OSError:  # It has been saved all the same
            logger.warning("The earlier versions of %s couldn't be tidied", path, exc_info=True)


def _text_of(path: Path) -> str | None:
    try:
        return path.read_bytes().decode("utf-8", "surrogateescape")
    except FileNotFoundError:
        return None


def _beside(path: Path) -> Path:
    """Return a new name in the same folder, which no config file could have."""
    return path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")


def _write(path: Path, text: str, like: Path | None) -> None:
    """Write a new file, with the permissions of another."""
    with open(path, "xb") as file:
        file.write(text.encode("utf-8", "surrogateescape"))
        file.flush()
        os.fsync(file.fileno())
    if like is not None:
        path.chmod(stat.S_IMODE(like.stat().st_mode))


def _remove(paths: list[Path]) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.warning("%s couldn't be removed", path, exc_info=True)


def _forget(kept: Path) -> None:
    """Remove a version, and the folders made for it."""
    kept.unlink()
    for folder in kept.parents:
        if folder.name == ".agentflow" or any(folder.iterdir()):
            break
        folder.rmdir()

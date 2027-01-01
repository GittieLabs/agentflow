"""Where a project's files stand in Git. Nothing here changes a repository."""
from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import time
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

IN_DOCKER = Path("/.dockerenv")  # Docker puts this in every container
LONGEST = 2.0  # Seconds, for everything that is asked at once
WAIT = 30.0  # Before asking again, after it took too long
_KEPT = ("GIT_CONFIG",)  # Other variables can lead to another repository

What = Literal["changed", "new", "deleted"]


@dataclass(frozen=True)
class GitFile:
    """Where one file stands."""

    state: Literal["committed", "changed", "new", "ignored"]
    commit: str | None = None  # The last that changed it, shortened. None if it isn't known
    committed_at: str | None = None


@dataclass(frozen=True)
class ToCommit:
    """The files that aren't committed yet."""

    files: list[tuple[str, What]]  # From the project's folder
    commands: list[str]  # For a person to run there. None during a merge, as Git would refuse
    merging: bool


class _NoAnswer(Exception):
    """Git failed, or took too long."""


class GitView:
    """Where files stood when Git was asked."""

    def __init__(
        self, commits: dict[str, GitFile], states: dict[str, What | Literal["ignored"]],
        merging: bool, places: Collection[str],
    ) -> None:
        self._commits = commits
        self._states = states
        self._merging = merging
        self._places = places

    def file(self, path: str) -> GitFile | None:
        """Return where a file stands, or None if Git says nothing about it."""
        state, last = self._states.get(path), self._commits.get(path)
        if state is None and last is None:  # Git names an ignored folder, not what is in it
            parts = path.split("/")
            if any(f"{'/'.join(parts[:end])}/" in self._states for end in range(1, len(parts))):
                state = "ignored"
        if state == "new" or state == "ignored":
            return GitFile(state)
        if last is None or state is None:
            return last
        return GitFile("changed", last.commit, last.committed_at)

    def to_commit(self, names: Mapping[str, str]) -> ToCommit:
        """Return what isn't committed, and how to commit it.

        Args:
            names: What to call files in the message, if not by their own name.
        """
        files = sorted(
            (path, state) for path, state in self._states.items()
            if state != "ignored" and not _is_private(path, self._places)
        )
        if not files or self._merging:
            return ToCommit(files, [], self._merging)
        called = [names.get(path, path.rsplit("/", 1)[-1]) for path, _ in files]
        what = f"{len(called)} files" if len(called) > 3 else " and ".join(
            filter(None, [", ".join(called[:-1]), called[-1]]))
        there = [path for path, state in files if state != "deleted"]
        add = [_command("add", there)] if there else []
        everything = [path for path, _ in files]
        return ToCommit(files, [*add, _command("commit", everything, "-m", f"Update {what}")], False)


class Git:
    """Asks Git about the files that decide how a project behaves."""

    def __init__(self, folder: Path, places: Collection[str]) -> None:
        """
        Args:
            places: Files and folders, from the project's folder. Others aren't looked at.
        """
        self._folder = folder.resolve()
        self._places = [
            place for place in places
            if Path(os.path.normpath(self._folder / place)).is_relative_to(self._folder)
        ]
        self._commits: tuple[str, dict[str, GitFile]] = ("", {})  # As of a commit
        self._not_before = 0.0

    def missing(self) -> bool:
        """Whether this is a repository, but Git isn't installed."""
        return (self._folder / ".git").exists() and shutil.which("git") is None

    def look(self) -> GitView | None:
        """Return where files stand now, or None if Git has nothing to say."""
        # On a Mac without Git, asking would offer to install it
        if not any((folder / ".git").exists() for folder in (self._folder, *self._folder.parents)):
            return None
        if time.monotonic() < self._not_before:
            return None
        until = time.monotonic() + LONGEST
        try:
            return self._look(until)
        except (_NoAnswer, OSError, ValueError):
            if time.monotonic() >= until:
                self._not_before = time.monotonic() + WAIT
            return None

    def _look(self, until: float) -> GitView:
        prefix = self._ask(until, "rev-parse", "--show-prefix").removesuffix("\n")
        status = self._ask(
            until, "status", "--porcelain=v2", "--branch", "--no-renames", "--untracked-files=all",
            "--ignored=matching", "-z", "--", *self._places,
        )
        now, states, merging = "", {}, False
        for line in status.split("\0"):
            kind, _, rest = line.partition(" ")
            if kind == "#" and rest.startswith("branch.oid "):
                now = rest.removeprefix("branch.oid ")
            fields = {"1": 7, "u": 9, "?": 0, "!": 0}.get(kind)
            if fields is None:
                continue
            path = rest.split(" ", fields)[-1].removeprefix(prefix)
            if kind == "!":
                states[path] = "ignored"
            elif kind == "?":  # It may also be a file whose deletion is staged
                states[path] = "changed" if path in states else "new"
            elif os.path.lexists(self._folder / path):
                states[path] = "new" if rest.startswith("A") else "changed"
            elif not rest.startswith("A"):
                states[path] = "deleted"
            merging = merging or kind == "u"
        if now != self._commits[0]:
            found = {} if now == "(initial)" else self._last_commits(until)
            self._commits = (now, found)
        if not merging and states:
            merging = bool(self._ask(
                until, "rev-parse", "--verify", "--quiet", "MERGE_HEAD", or_nothing=True))
        return GitView(self._commits[1], states, merging, self._places)

    def _last_commits(self, until: float) -> dict[str, GitFile]:
        oldest: set[str] = set()  # Where a copy with only recent commits begins
        shallow = self._ask(until, "rev-parse", "--git-path", "shallow").removesuffix("\n")
        if (self._folder / shallow).is_file():
            oldest = set((self._folder / shallow).read_text("ascii").split())
        found: dict[str, GitFile] = {}
        # Each commit is a mark, two SHAs and a time, and then its files
        for commit in self._ask(
            until, "log", "-z", "--format=%x01%h %H %cI", "--name-only", "--no-renames", "--relative",
            "--", *self._places,
        ).split("\x01")[1:]:
            about, *files = commit.split("\0")
            short, sha, when = about.split(" ")
            last = GitFile("committed") if sha in oldest else GitFile("committed", short, when)
            for path in files:
                if path := path.removeprefix("\n"):
                    found.setdefault(path, last)
        return found

    def _ask(self, until: float, *words: str, or_nothing: bool = False) -> str:
        """Return what Git prints."""
        settings = ["core.fsmonitor=false", "log.showSignature=false", "color.ui=false"]
        if IN_DOCKER.exists() and (self._folder / ".git").exists():
            settings.append(f"safe.directory={self._folder}")  # Files there can have another owner
        program = shutil.which("git")
        if program is None:
            raise _NoAnswer
        surroundings = {
            name: value for name, value in os.environ.items()
            if not name.startswith("GIT_") or name.startswith(_KEPT)
        }
        asked = subprocess.Popen(
            [program, "--literal-pathspecs", *(word for each in settings for word in ("-c", each)), *words],
            cwd=self._folder, env={**surroundings, "GIT_OPTIONAL_LOCKS": "0"},
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            answer, _ = asked.communicate(timeout=max(until - time.monotonic(), 0))
        except BaseException as exc:
            _stop(asked)
            raise _NoAnswer from exc
        if asked.returncode and not or_nothing:
            raise _NoAnswer
        return answer.decode("utf-8", "surrogateescape")


def _stop(asked: subprocess.Popen[bytes]) -> None:
    """Stop Git and what it started, which would otherwise keep us waiting."""
    try:
        if hasattr(os, "killpg"):
            os.killpg(asked.pid, signal.SIGKILL)
        else:
            asked.kill()
    except OSError:
        pass  # It has just ended
    asked.communicate()


def _is_private(path: str, places: Collection[str]) -> bool:
    """Whether a file is one that people don't commit, even if nothing ignores it."""
    for place in places:  # The config folder's own name may start with a dot
        path = path.removeprefix(f"{os.path.normpath(place)}/")
    parts = path.split("/")
    return "__pycache__" in parts or path.endswith(".env") or any(part.startswith(".") for part in parts)


def _command(does: str, files: list[str], *words: str) -> str:
    return " ".join(["git", does, *map(shlex.quote, words), "--", *map(shlex.quote, files)])

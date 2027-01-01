"""Where a project's files stand in Git. Nothing here changes a repository."""
from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import time
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

IN_DOCKER = Path("/.dockerenv")  # Docker puts this in every container
LONGEST = 2.0  # Seconds, for everything that is asked at once
WAIT = 30.0  # Before asking again, after it took too long
_NONE = "(initial)"  # What Git calls the commit before the first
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


@dataclass(frozen=True)
class _Known:
    """What stays the same until something is committed."""

    commit: str
    prefix: str  # Of the project's folder in the repository
    merge: Path  # Exists during a merge
    files: dict[str, GitFile]


@dataclass(frozen=True)
class _Commit:
    last: GitFile  # What to say about a file that it was the last to change
    parents: list[str]
    changed: list[set[str]]  # Files that differ from each parent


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
        self._known: _Known | None = None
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
        status = self._ask(
            until, "status", "--porcelain=v2", "--branch", "--no-renames", "--untracked-files=all",
            "--ignored=matching", "-z", "--", *self._places,
        )
        now, found, merging = "", {}, False
        for line in status.split("\0"):
            kind, _, rest = line.partition(" ")
            if kind == "#" and rest.startswith("branch.oid "):
                now = rest.removeprefix("branch.oid ")
            fields = {"1": 7, "u": 9, "?": 0, "!": 0}.get(kind)
            if fields is None:
                continue
            path = rest.split(" ", fields)[-1]
            if kind == "!":
                found[path] = "ignored"
            elif kind == "?":  # It may also be a file whose deletion is staged
                found[path] = "changed" if path in found else "new"
            else:
                found[path] = "new" if rest.startswith("A") else "changed"
            merging = merging or kind == "u"
        known = self._known
        if known is None or known.commit != now or now == _NONE:
            known = self._known = self._learn(until, now)
        states: dict[str, What | Literal["ignored"]] = {}
        for path, state in found.items():
            path = path.removeprefix(known.prefix)
            if state == "ignored" or os.path.lexists(self._folder / path):
                states[path] = state
            elif state == "changed":
                states[path] = "deleted"
        return GitView(known.files, states, merging or known.merge.exists(), self._places)

    def _learn(self, until: float, commit: str) -> _Known:
        """Ask for what only changes with the commit."""
        prefix, shallow, merge = self._ask(
            until, "rev-parse", "--show-prefix", "--git-path", "shallow", "--git-path", "MERGE_HEAD",
        ).removesuffix("\n").rsplit("\n", 2)
        files = {} if commit == _NONE else self._last_commits(until, self._folder / shallow)
        return _Known(commit, prefix, self._folder / merge, files)

    def _last_commits(self, until: float, shallow: Path) -> dict[str, GitFile]:
        oldest: set[str] = set()  # Where a copy with only recent commits begins
        if shallow.is_file():
            oldest = set(shallow.read_text("ascii").split())
        commits: dict[str, _Commit] = {}
        # Each commit is a mark, its SHAs, a time and its parents, and then its files
        for about, files in _marked(self._ask(
            until, "log", "-z", "--format=%x01%h %H %cI %P", "--full-history", "--parents", "--name-only",
            "--no-renames", "--relative", "--", *self._places,
        )):
            short, sha, when, *parents = about.split()
            last = GitFile("committed") if sha in oldest else GitFile("committed", short, when)
            commits[sha] = _Commit(last, parents, [files])
        # Git lists no files for a merge, so compare it with each of its parents
        pairs = [
            (sha, parent) for sha, commit in commits.items() for parent in commit.parents
            if len(commit.parents) > 1 or not commit.changed[0]
        ]
        if pairs:
            for sha, _ in pairs:
                commits[sha].changed.clear()
            compared = _marked(self._ask(
                until, "diff-tree", "--stdin", "--always", "-r", "-z", "--format=%x01%H", "--name-only",
                "--no-renames", "--relative", "--", *self._places,
                given="".join(f"{sha} {parent}\n" for sha, parent in pairs),
            ))
            for sha, files in compared:
                commits[sha].changed.append(files)
        return _follow(commits)

    def _ask(self, until: float, *words: str, given: str = "") -> str:
        """Return what Git prints."""
        settings = ["core.fsmonitor=false", "log.showSignature=false", "log.showRoot=true", "color.ui=false"]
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
            cwd=self._folder, env={
                **surroundings, "GIT_OPTIONAL_LOCKS": "0",
                "GIT_NO_LAZY_FETCH": "1",  # Otherwise a partial copy would download what it lacks
            },
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            answer, _ = asked.communicate(given.encode(), timeout=max(until - time.monotonic(), 0))
        except BaseException as exc:
            _stop(asked)
            raise _NoAnswer from exc
        if asked.returncode:
            raise _NoAnswer
        return answer.decode("utf-8", "surrogateescape")


def _marked(answer: str) -> Iterator[tuple[str, set[str]]]:
    """Yield what Git says about each commit, and its files."""
    for each in answer.split("\x01")[1:]:
        about, *files = each.split("\0")
        yield about.strip(), {name for file in files if (name := file.removeprefix("\n"))}


def _follow(commits: dict[str, _Commit]) -> dict[str, GitFile]:
    """Find the last commit that changed each file, as Git does when asked about one file.

    A merge that kept a parent's version didn't change the file, so only that parent matters. What
    the other side did to the file was thrown away.

    Args:
        commits: The newest first.
    """
    found: dict[str, GitFile] = {}
    everything = {file for commit in commits.values() for changed in commit.changed for file in changed}
    left = [(next(iter(commits)), everything)] if commits else []
    while left:
        sha, files = left.pop()
        if (commit := commits.get(sha)) is None:
            continue
        for parent, changed in zip(commit.parents, commit.changed):
            if same := files - changed:
                left.append((parent, same))
            files = files & changed
        if not commit.parents:
            files = files & commit.changed[0]
        found.update(dict.fromkeys(files, commit.last))
    return found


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
    exactly = any(file.startswith(":") or set(file) & set("*?[\\") for file in files)  # Git would see a pattern
    git = ["git", "--literal-pathspecs"] if exactly else ["git"]
    return " ".join([*git, does, *map(shlex.quote, words), "--", *map(shlex.quote, files)])

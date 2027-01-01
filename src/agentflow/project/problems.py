"""Mistakes in a project, described for the person who has to fix them."""
from __future__ import annotations

import difflib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


@dataclass(frozen=True)
class Problem:
    """One mistake, in words that don't need Python knowledge to act on."""

    severity: Literal["error", "warning"]
    message: str
    file: str | None = None  # Relative to the project folder
    setting: str | None = None
    fix: str | None = None

    def __str__(self) -> str:
        where = f"{self.file}: " if self.file else ""
        fix = f" {self.fix}" if self.fix else ""
        return f"{where}{self.message}{fix}"


class ProjectError(Exception):
    """A project can't be run. ``problems`` says why."""

    def __init__(self, problems: list[Problem]) -> None:
        super().__init__("\n".join(str(problem) for problem in problems))
        self.problems = problems


def not_permitted(path: Path) -> Problem:
    """Explain a file that belongs to someone else."""
    return Problem(
        "error", f"There is no permission to use {path}.",
        fix="Make sure that you own it. With Docker on Linux, set AGENTFLOW_UID and AGENTFLOW_GID "
        "in .env to the numbers that `id -u` and `id -g` show.",
    )


def closest(name: str, known: Iterable[str]) -> str | None:
    """Return the known name this one is probably a misspelling of."""
    def plain(text: str) -> str:
        return text.replace("_", "").replace("-", "").lower()

    # Sorted so the answer never varies, and snake_case wins over camelCase
    by_plain = {plain(option): option for option in sorted(known)}
    match = difflib.get_close_matches(plain(name), by_plain, n=1, cutoff=0.8)
    return by_plain[match[0]] if match else None


def listed(names: Iterable[str]) -> str:
    """Join names for a message."""
    return ", ".join(sorted(names)) or "none"


def suggest(name: str, known: Iterable[str], what: str) -> str:
    """Say what a name that doesn't exist should probably have been."""
    known = list(known)
    match = closest(name, known)
    return f"Did you mean '{match}'?" if match else f"The {what} here are: {listed(known)}."

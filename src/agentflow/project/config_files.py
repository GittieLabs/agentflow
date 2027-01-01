"""Reading a project's config files, with unsaved text in place of some of them."""
from __future__ import annotations

from collections.abc import Mapping
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from agentflow.config.parser import parse_prompt_string


class ConfigFiles:
    """The files in a project's context folder, as they would be with some changes saved."""

    def __init__(self, root: Path, unsaved: Mapping[Path, str | None] | None = None) -> None:
        """
        Args:
            unsaved: New text by file. None means that the file would be removed.
        """
        self.root = root
        self._unsaved = dict(unsaved or {})

    def folders(self) -> list[Path]:
        """Return the folders inside the context folder."""
        new = {
            path.parent for path, text in self._unsaved.items()
            if text is not None and path.parent != self.root
        }
        return sorted({path for path in self.root.iterdir() if path.is_dir()} | new)

    def matching(self, folder: str, pattern: str) -> list[Path]:
        """Return the files directly inside a folder whose names match a pattern."""
        inside = self.root / folder
        found = {path for path in inside.glob(pattern) if self._unsaved.get(path, "") is not None}
        found |= {
            path for path, text in self._unsaved.items()
            if text is not None and path.parent == inside and fnmatchcase(path.name, pattern)
        }
        return sorted(found)

    def text(self, path: Path) -> str:
        unsaved = self._unsaved.get(path)
        return path.read_bytes().decode("utf-8") if unsaved is None else unsaved

    def read(self, path: Path) -> tuple[dict[str, Any], str]:
        """Return a file's settings, and the text below them."""
        return parse_prompt_string(self.text(path))

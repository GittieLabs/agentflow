"""A project's settings: ``agentflow.yaml`` and ``.env``."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Literal, get_args

import yaml
from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from agentflow.project.problems import Problem, ProjectError, closest, listed, not_permitted
from agentflow.results import MISTAKE

SETTINGS_FILE = "agentflow.yaml"
ProviderType = Literal["anthropic", "openai", "openai-responses", "google"]
PROVIDER_TYPES: tuple[str, ...] = get_args(ProviderType)


class ProviderSettings(BaseModel):
    """An extra model service, such as one you host yourself."""

    model_config = ConfigDict(extra="forbid")

    type: ProviderType
    base_url: str | None = None
    api_key_env: str | None = None  # The variable's name, never the key itself

    @field_validator("api_key_env")
    @classmethod
    def _is_a_name(cls, value: str | None) -> str | None:
        # Keys usually have dashes, or both upper and lower case
        one_case = value is None or value in (value.upper(), value.lower())
        if value is not None and not (one_case and re.fullmatch(r"[A-Za-z_]\w*", value)):
            raise ValueError("it must be a variable's name, such as MY_API_KEY, not the key itself")
        return value


class ProjectSettings(BaseModel):
    """What ``agentflow.yaml`` can contain."""

    model_config = ConfigDict(extra="forbid")

    name: str
    context: str = "context"
    provider: str | None = None  # For agents that don't choose their own
    model: str | None = None
    providers: dict[str, ProviderSettings] = Field(default_factory=dict)

    @property
    def provider_names(self) -> list[str]:
        return [*PROVIDER_TYPES, *self.providers]


def load_settings(folder: Path) -> tuple[ProjectSettings | None, list[Problem]]:
    """Read ``agentflow.yaml``. The settings are None if anything is wrong."""
    def error(message: str, fix: str, setting: str | None = None) -> Problem:
        return Problem("error", message, SETTINGS_FILE, setting, fix)

    try:
        data = yaml.safe_load((folder / SETTINGS_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, [error(
            "This folder has no agentflow.yaml.",
            "Create one, or run 'agentflow init' to start a new project.",
        )]
    except (yaml.YAMLError, UnicodeDecodeError, OSError) as exc:
        return None, [error(*unreadable(exc))]
    if not isinstance(data, dict):
        return None, [error(
            "There are no settings in this file.", "Add at least a name, such as 'name: My project'."
        )]

    try:
        settings = ProjectSettings(**{str(key): value for key, value in data.items()})
    except ValidationError as exc:
        return None, [_settings_problem(detail) for detail in exc.errors()]

    problems = []
    for name, provider in settings.providers.items():
        if name in PROVIDER_TYPES:
            problems.append(error(
                f"'{name}' is already a built-in provider.", "Choose another name.",
                f"providers.{name}",
            ))
        if provider.base_url and not provider.type.startswith("openai"):
            problems.append(error(
                f"base_url doesn't work with the '{provider.type}' type.",
                "Remove base_url, or use the 'openai' type.",
                f"providers.{name}.base_url",
            ))
    if settings.provider and settings.provider not in settings.provider_names:
        problems.append(error(
            f"There is no provider called '{settings.provider}'.",
            f"Use one of: {listed(settings.provider_names)}.",
            "provider",
        ))
    return (None if problems else settings), problems


def load_environment(folder: Path) -> dict[str, str]:
    """Return ``.env`` and the real environment together; the real one wins."""
    path = folder / ".env"
    try:
        values = dotenv_values(path, interpolate=False)
    except PermissionError as exc:
        raise ProjectError([not_permitted(path)]) from exc
    return {**{k: v for k, v in values.items() if v is not None}, **os.environ}


def unreadable(exc: Exception) -> tuple[str, str]:
    """Describe a file that couldn't be read, and what to do."""
    mark = getattr(exc, "problem_mark", None)
    if mark is not None:
        return (
            f"The settings can't be read, at or before line {mark.line + 1}.",
            "Look for a missing quote, bracket or colon, or uneven indentation.",
        )
    if isinstance(exc, UnicodeDecodeError):
        return "This file isn't plain text.", "Save it as UTF-8 text."
    if isinstance(exc, OSError):
        return "This file can't be opened.", "Check that you have permission to read it."
    return "The settings can't be read.", "Check the lines between the '---' marks."


def value_problem(detail: Any) -> tuple[str, str]:
    """Describe one of pydantic's complaints, without repeating the value."""
    if detail["type"] == "missing":
        return "This setting is required.", "Add it."
    if detail["type"] == MISTAKE:  # Already in words
        return detail["ctx"]["message"], detail["ctx"]["fix"]
    message = detail["msg"].removeprefix("Value error, ").rstrip(".")
    return f"This value isn't allowed: {message}.", "Change it."


def _settings_problem(detail: Any) -> Problem:
    place = [str(part) for part in detail["loc"]]
    setting = ".".join(place)
    if detail["type"] != "extra_forbidden":
        message, fix = value_problem(detail)
        return Problem("error", message, SETTINGS_FILE, setting, fix)

    fields = ProviderSettings.model_fields if len(place) > 1 else ProjectSettings.model_fields
    if len(place) > 1 and place[-1].lower().replace("_", "") in ("apikey", "key", "token"):
        fix = "Put the key in .env, and its variable's name here as api_key_env."
        return Problem("error", "Keys don't belong in this file.", SETTINGS_FILE, setting, fix)
    match = closest(place[-1], fields)
    fix = f"Did you mean '{match}'?" if match else f"Settings here are: {listed(fields)}."
    return Problem(
        "error", f"There is no setting called '{place[-1]}'.", SETTINGS_FILE, setting, fix
    )

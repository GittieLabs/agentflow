"""Creating a new project."""
from __future__ import annotations

import json
from collections.abc import Mapping
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from string import Template

from agentflow.project.models import KINDS
from agentflow.project.problems import Problem, ProjectError
from agentflow.project.runs import IGNORE_HISTORY

# The OpenAI providers have none, since the right one depends on the account.
# Keep these the same as in examples/live_check.py, which tests them.
DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-6", "google": "gemini-flash-latest"}

# Named without the dot in the package, where build tools would act on them
_DOTTED = {"gitignore": ".gitignore", "env.example": ".env.example"}


def create_project(
    folder: Path, provider: str | None, model: str | None, env: Mapping[str, str]
) -> str:
    """Create a small working project, and return the provider it uses.

    Raises:
        ProjectError: if the provider or model is unclear, or a file is in the way.
    """
    provider = provider or _only_provider_with_a_key(env)
    model = model or DEFAULT_MODELS.get(provider)
    if not model:
        raise ProjectError([Problem(
            "error", f"There is no default model for {provider}.",
            fix="Say which to use, with --model.",
        )])

    kind = KINDS[provider]
    values = {
        "name": json.dumps(folder.resolve().name, ensure_ascii=False),  # Quoted, for YAML
        "provider": provider, "model": model, "extra": kind.extra, "key": kind.key_variable,
    }
    contents = {
        name: Template(text).substitute(values)
        for name, text in _template(files("agentflow.project") / "template").items()
    }
    contents[".agentflow/.gitignore"] = IGNORE_HISTORY

    if existing := sorted(name for name in contents if (folder / name).exists()):
        raise ProjectError([Problem(
            "error", f"These files already exist: {', '.join(existing)}. Nothing was changed.",
            fix="Choose another folder.",
        )])
    (folder / ".agentflow").mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, text in contents.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "x", encoding="utf-8") as file:
            file.write(text)
    return provider


def _only_provider_with_a_key(env: Mapping[str, str]) -> str:
    # Both OpenAI providers use the same key, so it can't choose between them
    found = [name for name, kind in KINDS.items() if env.get(kind.key_variable)]
    if len(found) == 1:
        return found[0]
    why = "More than one provider could be used" if found else "No API key is set"
    raise ProjectError([Problem(
        "error", f"{why}, so it isn't clear which to use.",
        fix=f"Add --provider with one of: {', '.join(KINDS)}.",
    )])


def _template(folder: Traversable, inside: str = "") -> dict[str, str]:
    found = {}
    for item in folder.iterdir():
        if item.is_dir():
            if item.name != "__pycache__":
                found.update(_template(item, f"{inside}{item.name}/"))
        else:
            name = _DOTTED.get(item.name, item.name)
            found[inside + name] = item.read_text(encoding="utf-8")
    return found

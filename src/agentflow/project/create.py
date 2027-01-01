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
from agentflow.project.settings import load_settings

# The OpenAI providers have none, since the right one depends on the account.
# Keep these the same as in examples/live_check.py, which tests them.
DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-6", "google": "gemini-flash-latest"}

# Named without the dot in the package, where build tools would act on them
_DOTTED = {
    "gitignore": ".gitignore", "env.example": ".env.example", "dockerignore": ".dockerignore",
}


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
    template = files("agentflow.project") / "template"
    contents = {
        name: Template(text).substitute(values) for name, text in _template(template).items()
    }
    contents |= _docker_files(template, "context")
    contents[".agentflow/.gitignore"] = IGNORE_HISTORY
    _write(folder, contents)
    return provider


def add_docker(folder: Path) -> None:
    """Add what an existing project needs to run in Docker.

    Raises:
        ProjectError: if the folder isn't a project, or a file is in the way.
    """
    settings, problems = load_settings(folder)
    if settings is None or any(problem.severity == "error" for problem in problems):
        raise ProjectError(problems)
    template = files("agentflow.project") / "template"
    contents = _docker_files(template, _editable(folder, settings.context))
    if not (folder / "requirements.txt").exists():
        named = settings.providers.get(settings.provider or "")
        kind = KINDS.get(named.type if named else settings.provider or "")
        extra = kind.extra if kind else "all"  # Without one, agents choose their own
        text = (template / "requirements.txt").read_text(encoding="utf-8")
        contents["requirements.txt"] = Template(text).substitute(extra=extra)
    if not (folder / ".agentflow/.gitignore").exists():
        contents[".agentflow/.gitignore"] = IGNORE_HISTORY
    _write(folder, contents)


def _docker_files(template: Traversable, context: str | None) -> dict[str, str]:
    """Docker's files, which let the container change the context folder if it's given."""
    import agentflow  # Not at the top, since it may be loading this

    contents = _template(template / "docker")
    compose, mark = contents["compose.yaml"], "      - CONTEXT_FOLDER\n"
    if context is None:
        before, after = compose.split(mark)
        compose = before[:before.rstrip("\n").rindex("\n") + 1] + after  # Without its comment
    else:
        path = context.replace("$", "$$")  # Compose would fill in a variable
        mount = json.dumps(f"./{path}:/project/{path}", ensure_ascii=False)
        compose = compose.replace(mark, f"      - {mount}\n")
    contents["compose.yaml"] = compose
    contents["Dockerfile"] = contents["Dockerfile"].replace(
        "AGENTFLOW_VERSION", agentflow.__version__)
    return contents


def _editable(folder: Path, context: str) -> str | None:
    """The context folder, if the container can be allowed to change it and nothing else."""
    root, path = folder.resolve(), (folder / context).resolve()
    if not path.is_dir() or not path.is_relative_to(root):
        return None  # Docker would create a missing folder, owned by root
    inside = path.relative_to(root)
    if not inside.parts or inside.parts[0] in ("tools", ".agentflow") or ":" in str(inside):
        return None
    return inside.as_posix()


def _write(folder: Path, contents: Mapping[str, str]) -> None:
    """Write new files, or none if any of them exists."""
    if existing := sorted(name for name in contents if (folder / name).exists()):
        raise ProjectError([Problem(
            "error", f"These files already exist: {', '.join(existing)}. Nothing was changed.",
            fix="Choose another folder, or move them first.",
        )])
    (folder / ".agentflow").mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, text in contents.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "x", encoding="utf-8") as file:
            file.write(text)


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
            if item.name not in ("__pycache__", "docker"):  # Docker's files contain $
                found.update(_template(item, f"{inside}{item.name}/"))
        else:
            name = _DOTTED.get(item.name, item.name)
            found[inside + name] = item.read_text(encoding="utf-8")
    return found

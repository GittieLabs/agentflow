"""Choosing each agent's model, and connecting to it."""
from __future__ import annotations

import importlib.util
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from agentflow.config.schemas import AgentConfig
from agentflow.project.problems import Problem, ProjectError, listed
from agentflow.project.settings import ProjectSettings, ProviderSettings
from agentflow.protocols import LLMProvider
from agentflow.providers import (
    AnthropicProvider,
    GoogleGenAIProvider,
    OpenAICompatProvider,
    OpenAIResponsesProvider,
)


@dataclass(frozen=True)
class ProviderKind:
    provider: Any
    key_variable: str
    package: str  # What Python imports
    extra: str  # What pip installs


KINDS = {
    "anthropic": ProviderKind(AnthropicProvider, "ANTHROPIC_API_KEY", "anthropic", "anthropic"),
    "openai": ProviderKind(OpenAICompatProvider, "OPENAI_API_KEY", "openai", "openai"),
    "openai-responses": ProviderKind(
        OpenAIResponsesProvider, "OPENAI_API_KEY", "openai", "openai"
    ),
    "google": ProviderKind(GoogleGenAIProvider, "GEMINI_API_KEY", "google.genai", "google"),
}


def is_installed(provider_type: str) -> bool:
    """Whether the vendor's package is available."""
    try:
        return importlib.util.find_spec(KINDS[provider_type].package) is not None
    except ModuleNotFoundError:  # The package that would contain it is missing
        return False


def choose_model(config: AgentConfig, settings: ProjectSettings) -> tuple[str, str] | Problem:
    """Return an agent's (provider, model), or what is missing.

    ``AgentConfig`` has defaults of its own. They are ignored, so a project
    never uses a model nobody chose.
    """
    own_provider = config.provider if "provider" in config.model_fields_set else None
    own_model = config.model if "model" in config.model_fields_set else None

    provider = own_provider or settings.provider
    if not provider:
        return Problem(
            "error", f"Nothing says which provider '{config.name}' uses.", setting="provider",
            fix="Add provider and model here, or in agentflow.yaml for every agent.",
        )
    if provider not in settings.provider_names:
        return Problem(
            "error", f"There is no provider called '{provider}'.", setting="provider",
            fix=f"Use one of: {listed(settings.provider_names)}.",
        )
    model = own_model or (settings.model if provider == settings.provider else None)
    if not model:
        return Problem(
            "error", f"Nothing says which {provider} model '{config.name}' uses.", setting="model",
            fix="Add model here.",
        )
    return provider, model


def key_variable(name: str, settings: ProjectSettings) -> str | None:
    """Return the variable holding a provider's key, or None if it needs none."""
    custom = settings.providers.get(name)
    if custom is None:
        return KINDS[name].key_variable
    if custom.api_key_env:
        return custom.api_key_env
    # Another service must never be sent the vendor's own key
    return None if custom.base_url else KINDS[custom.type].key_variable


def package_problem(name: str, settings: ProjectSettings) -> Problem | None:
    kind = _settings_for(name, settings).type
    if is_installed(kind):
        return None
    return Problem(
        "error", f"The '{name}' provider needs a package that isn't installed.",
        fix=f"Install gittielabs-agentflow[{KINDS[kind].extra}].",
    )


def key_problem(name: str, settings: ProjectSettings, env: Mapping[str, str]) -> Problem | None:
    variable = key_variable(name, settings)
    if variable is None or env.get(variable):
        return None
    return Problem(
        "error", f"The '{name}' provider needs an API key, and {variable} isn't set.",
        setting=variable, fix=f"Add {variable} to .env.",
    )


def create_provider(
    name: str, model: str, settings: ProjectSettings, env: Mapping[str, str]
) -> LLMProvider:
    """Connect to a model.

    Raises:
        ProjectError: if its key or package is missing.
    """
    problems = [
        problem
        for problem in (package_problem(name, settings), key_problem(name, settings, env))
        if problem
    ]
    if problems:
        raise ProjectError(problems)

    chosen = _settings_for(name, settings)
    variable = key_variable(name, settings)
    options = {"base_url": chosen.base_url} if chosen.base_url else {}
    return KINDS[chosen.type].provider(
        api_key=env[variable] if variable else "not-needed", model=model, **options
    )


def _settings_for(name: str, settings: ProjectSettings) -> ProviderSettings:
    return settings.providers.get(name) or ProviderSettings(type=name)  # type: ignore[arg-type]

"""agentflow.yaml, .env, and choosing a model."""
from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from agentflow.config.schemas import AgentConfig
from agentflow.project import models
from agentflow.project.models import choose_model, create_provider
from agentflow.project.problems import Problem, ProjectError
from agentflow.project.settings import ProjectSettings, load_environment, load_settings


def write(folder, text, name="agentflow.yaml"):
    (folder / name).write_text(text)
    return folder


# ── agentflow.yaml ───────────────────────────────────────────────────────────


def test_settings_are_read(tmp_path):
    write(tmp_path, """
name: Helper
provider: google
model: gemini-2.5-pro
providers:
  local:
    type: openai
    base_url: http://localhost:11434/v1
    api_key_env: LOCAL_KEY
""")
    settings, problems = load_settings(tmp_path)
    assert problems == []
    assert (settings.name, settings.context, settings.provider) == ("Helper", "context", "google")
    assert settings.providers["local"].base_url == "http://localhost:11434/v1"


def test_only_a_name_is_needed(tmp_path):
    settings, problems = load_settings(write(tmp_path, "name: Helper"))
    assert problems == [] and settings.provider is None


def one_error(folder):
    settings, problems = load_settings(folder)
    [problem] = problems
    assert settings is None
    assert (problem.severity, problem.file) == ("error", "agentflow.yaml")
    assert problem.fix
    return problem


def test_missing_settings_file(tmp_path):
    assert "agentflow init" in one_error(tmp_path).fix


def test_settings_that_are_not_yaml_name_the_line(tmp_path):
    assert "line 2" in one_error(write(tmp_path, "name: Helper\nmodel: [a")).message


@pytest.mark.parametrize("text", ["", "just words", "- a\n- b"])
def test_settings_that_are_not_a_set_of_names(tmp_path, text):
    one_error(write(tmp_path, text))


def test_unknown_setting_suggests_the_right_one(tmp_path):
    problem = one_error(write(tmp_path, "name: Helper\nprovder: google"))
    assert problem.setting == "provder" and "provider" in problem.fix


def test_key_in_the_file_is_refused_without_repeating_it(tmp_path):
    problem = one_error(write(tmp_path, """
name: Helper
providers:
  local: {type: openai, api_key: sk-secret-value}
"""))
    assert problem.setting == "providers.local.api_key"
    assert "api_key_env" in problem.fix
    assert "sk-secret-value" not in repr(problem)


@pytest.mark.parametrize("provider_type", ["anthropic", "google"])
def test_base_url_needs_an_openai_type(tmp_path, provider_type):
    problem = one_error(write(tmp_path, f"""
name: Helper
providers:
  mine: {{type: {provider_type}, base_url: "http://x"}}
"""))
    assert problem.setting.startswith("providers.mine") and "base_url" in problem.message


@pytest.mark.parametrize("text, setting", [
    ("provider: nobody", "provider"),
    ("providers:\n  mine: {type: nobody}", "providers.mine.type"),
    ("providers:\n  google: {type: openai}", "providers.google"),
])
def test_unknown_or_reused_provider_names(tmp_path, text, setting):
    problem = one_error(write(tmp_path, f"name: Helper\n{text}"))
    assert problem.setting == setting


# ── Environment ──────────────────────────────────────────────────────────────


def test_environment_wins_over_env_file(tmp_path, monkeypatch):
    write(tmp_path, "SHARED_KEY=file\nONLY_FILE=pa$$word\nEMPTY\n", ".env")
    monkeypatch.setenv("SHARED_KEY", "real")
    env = load_environment(tmp_path)
    assert (env["SHARED_KEY"], env["ONLY_FILE"]) == ("real", "pa$$word")
    assert "EMPTY" not in env
    assert "ONLY_FILE" not in os.environ


def test_env_file_is_optional(tmp_path):
    assert load_environment(tmp_path) == dict(os.environ)


# ── Choosing a model ─────────────────────────────────────────────────────────

PROJECT = ProjectSettings(name="p", provider="google", model="gemini-x")


@pytest.mark.parametrize("agent, chosen", [
    ({}, ("google", "gemini-x")),
    ({"model": "gemini-y"}, ("google", "gemini-y")),
    ({"provider": "google"}, ("google", "gemini-x")),
    ({"provider": "anthropic", "model": "claude-x"}, ("anthropic", "claude-x")),
])
def test_agents_use_their_own_choice_then_the_projects(agent, chosen):
    assert choose_model(AgentConfig(name="a", **agent), PROJECT) == chosen


@pytest.mark.parametrize("agent, settings, setting", [
    ({"provider": "anthropic"}, PROJECT, "model"),
    ({}, ProjectSettings(name="p"), "provider"),
    ({"model": "x"}, ProjectSettings(name="p"), "provider"),
    ({}, ProjectSettings(name="p", provider="google"), "model"),
    ({"provider": "nobody", "model": "x"}, PROJECT, "provider"),
])
def test_no_model_is_ever_assumed(agent, settings, setting):
    problem = choose_model(AgentConfig(name="a", **agent), settings)
    assert isinstance(problem, Problem)
    assert (problem.severity, problem.setting) == ("error", setting)
    assert problem.fix


# ── Creating a provider ──────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def installed(monkeypatch):
    monkeypatch.setattr(models, "is_installed", lambda provider_type: True)


@pytest.mark.parametrize("name, module, variable", [
    ("anthropic", "anthropic", "ANTHROPIC_API_KEY"),
    ("openai", "openai_compat", "OPENAI_API_KEY"),
    ("openai-responses", "openai_responses", "OPENAI_API_KEY"),
    ("google", "google_genai", "GEMINI_API_KEY"),
])
def test_each_provider_uses_its_own_key(name, module, variable):
    sdk = {"anthropic": "anthropic", "google_genai": "genai"}.get(module, "openai")
    with patch(f"agentflow.providers.{module}.{sdk}") as fake:
        create_provider(name, "m", PROJECT, {variable: "the-key"})
    assert "the-key" in str(fake.mock_calls)

    with pytest.raises(ProjectError) as caught:
        create_provider(name, "m", PROJECT, {variable: ""})
    assert variable in str(caught.value)


@pytest.mark.parametrize("extra, env, key", [
    ({}, {"OPENAI_API_KEY": "for-openai-only"}, "not-needed"),
    ({"api_key_env": "LOCAL_KEY"}, {"LOCAL_KEY": "local"}, "local"),
])
def test_other_services(extra, env, key):
    settings = ProjectSettings(
        name="p", providers={"local": {"type": "openai", "base_url": "http://x/v1", **extra}}
    )
    with patch("agentflow.providers.openai_compat.openai") as fake:
        create_provider("local", "m", settings, env)
    fake.AsyncOpenAI.assert_called_once_with(api_key=key, base_url="http://x/v1")


def test_named_provider_without_its_own_address_uses_the_usual_key():
    settings = ProjectSettings(name="p", providers={"mine": {"type": "openai"}})
    with pytest.raises(ProjectError, match="OPENAI_API_KEY"):
        create_provider("mine", "m", settings, {})


def test_missing_package_says_what_to_install(monkeypatch):
    monkeypatch.setattr(models, "is_installed", lambda provider_type: False)
    with pytest.raises(ProjectError) as caught:
        create_provider("google", "m", PROJECT, {"GEMINI_API_KEY": "k"})
    assert "gittielabs-agentflow[google]" in str(caught.value)


@pytest.mark.parametrize("key", ["sk-abc-DEF123", "AIzaSyExample123"])
def test_key_given_as_a_variable_name_is_refused_without_repeating_it(tmp_path, key):
    problem = one_error(write(tmp_path, f"""
name: Helper
providers:
  local: {{type: openai, api_key_env: {key}}}
"""))
    assert problem.setting == "providers.local.api_key_env"
    assert key not in repr(problem)

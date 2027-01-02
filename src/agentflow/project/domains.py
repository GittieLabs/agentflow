"""A project's domains, and the file that says where messages go first.

Applications read these files too, and may put things in them that only they know.
So most of what can't be used here is a warning, and is left out of the choice.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from agentflow.config.schemas import AgentConfig, DomainConfig, RouterConfig, RoutingRule
from agentflow.project.asking import DIRECT, Level, Place
from agentflow.project.models import choose_model
from agentflow.project.problems import Problem, suggest
from agentflow.project.settings import SETTINGS_FILE
from agentflow.router.rules import RuleConditionError

if TYPE_CHECKING:
    from agentflow.project.checks import ProjectChecker

ROUTER_FILE, DOMAIN_FILES = "router.prompt.md", "*.domain.md"
NO_MODEL = "Nothing says which model chooses."
_QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"|\[[^\]]*\]")
_NAMES_IN_RULES = {"in", "or", "and", "true", "false"}


class Domains:
    """What a project's domain files and router say. Its mistakes are given to the checker."""

    def __init__(self, found: ProjectChecker) -> None:
        self._found = found
        self.files: dict[str, list[str]] = {}  # By name. More than one is a mistake
        self.domains: dict[str, DomainConfig] = {}
        self.router: RouterConfig | None = None
        self.router_file: str | None = None
        self.own_otherwise: dict[str, Place] = {}  # By domain, if it says so itself
        self.problems: list[Problem] = []  # Those that matter when asking
        self._instructions: dict[str | None, str] = {None: ""}  # None is the first level
        self._levels: dict[str | None, Level] = {}

    @property
    def providers(self) -> set[str]:
        """The providers of the models that are asked."""
        return {
            level.model[0] for level in self._levels.values()
            if level.model and level.asks_a_model}

    def paths(self) -> list[Path]:
        """Return the files that say where messages go, whether or not they can be read."""
        files = self._found.files
        return [*files.matching("domains", DOMAIN_FILES), *files.matching("", ROUTER_FILE)]

    def read(self) -> None:
        found = self._found
        before = len(found.problems)
        paths = found.files.matching("domains", DOMAIN_FILES)
        for path in paths:
            self._read_domain(path)
        for name, files in self.files.items():
            if len(files) > 1:
                self.domains.pop(name, None)
        if paths:
            self._read_router()
            self._levels[None] = self._top()
            for name in self.domains:
                self._levels[name] = self._inside(name)
            self._check_models()
        self.problems = found.problems[before:]

    def level(self, domain: str | None) -> Level | None:
        """Return what there is to choose from first, or in a domain. None without domains."""
        return self._levels.get(domain)

    def instructions(self) -> dict[str | None, tuple[str, str]]:
        """Return the file and the instructions of each domain, and of the first level."""
        files = {**{name: self.files[name][0] for name in self.domains}, None: self.router_file}
        return {name: (file, self._instructions.get(name, "")) for name, file in files.items() if file}

    # ── Reading ──────────────────────────────────────────────────────────────

    def _read_domain(self, path: Path) -> None:
        from agentflow.project.checks import name_of

        found, file = self._found, self._found.show(path)
        read = found.read(path)
        name = name_of(path, read[0] if read else {})
        others = self.files.setdefault(name, [])
        others.append(file)
        if len(others) > 1:
            found.error(f"The domain '{name}' is also defined in {others[0]}.", file, "name",
                        "Rename one of them. Until then, neither is used.")
            return
        config = found.parse(path, read[0], DomainConfig) if read else None
        if read and config:
            self.domains[name] = config
            self._instructions[name] = read[1]

    def _read_router(self) -> None:
        for path in self._found.files.matching("", ROUTER_FILE):
            self.router_file = self._found.show(path)
            read = self._found.read(path)
            self.router = self._found.parse(path, read[0], RouterConfig) if read else None
            self._instructions[None] = read[1] if read else ""

    # ── What there is to choose from ─────────────────────────────────────────

    def _top(self) -> Level:
        router, file = self.router or RouterConfig(), self.router_file
        places = [
            Place("domain", name, config.description) for name, config in sorted(self.domains.items())]
        otherwise = None
        fix = "Set fallback to an agent or a workflow. Without it, a message that fits nothing fails."
        if "fallback" not in router.model_fields_set or not router.fallback:
            if file is None or self.router:
                self._found.warn(
                    "Nothing says who answers if nothing fits.", file, "fallback",
                    fix if file else f"Add {ROUTER_FILE} with a fallback: an agent or a workflow.")
        elif router.fallback == DIRECT:
            self._found.warn(
                f"'{DIRECT}' is for Python applications. Here it means that nobody answers.", file,
                "fallback", fix)
        else:
            otherwise = self._named(router.fallback, [], file)
        return Level(
            places, self._rules(router.routing_rules, places, file), otherwise,
            self._instructions[None], self._model(router.router_model) if router.llm_fallback else None,
            asks=router.llm_fallback,
        )

    def _inside(self, name: str) -> Level:
        config, file = self.domains[name], self.files[name][0]
        top = self._levels[None]
        if not config.description:
            self._found.warn(
                "This domain has no description, so a model only has its name to go by.", file,
                "description", "Say in a few words which messages belong here.")
        places = [
            *self._members("agent", config.agents, file), *self._members("workflow", config.workflows, file)]
        if not places:
            self._found.error("This domain has nothing in it.", file, "agents",
                              "Add an agent or a workflow that exists.")
        for place in places:
            known = self._found.agents if place.kind == "agent" else self._found.workflows
            if not place.description and place.name in known:
                self._found.warn(
                    f"'{place.name}' has no description, so a model only has its name to go by.", file,
                    f"{place.kind}s", "Give it a description that says what it does.")
        for text in config.context_files:
            if text not in self._found.context and text not in self._found.broken:
                self._found.warn(
                    f"There is no context file called '{text}'.", file, "contextFiles",
                    suggest(text, self._found.context, "context files"))
        if config.fallback not in ("", DIRECT) and (
            own := self._named(config.fallback, places, file)
        ):
            self.own_otherwise[name] = own
        chosen = config.router_model if "router_model" in config.model_fields_set else None
        return Level(
            places, self._rules(config.routing_rules, places, file),
            self.own_otherwise.get(name, top.otherwise),
            self._instructions[name], self._model(chosen), config.router_temperature)

    def _members(
        self, kind: Literal["agent", "workflow"], names: Iterable[str], file: str
    ) -> list[Place]:
        known = self._found.agent_files if kind == "agent" else self._found.workflow_files
        members = []
        for name in dict.fromkeys(names):
            if name in known:
                members.append(self._place(kind, name))
            else:
                self._found.warn(
                    f"There is no {kind} called '{name}', so it can't be chosen.", file, f"{kind}s",
                    suggest(name, known, f"{kind}s"))
        return members

    def _place(self, kind: Literal["agent", "workflow"], name: str) -> Place:
        found = self._found
        if kind == "agent":
            return Place(kind, name, found.agents[name][1].description if name in found.agents else "")
        return Place(kind, name, found.workflows[name].description if name in found.workflows else "")

    def _named(self, name: str, members: list[Place], file: str | None) -> Place | None:
        """Return the agent or workflow that ``fallback`` names."""
        found = self._found
        kinds: list[Literal["agent", "workflow"]] = [
            kind for kind, known in (("agent", found.agent_files), ("workflow", found.workflow_files))
            if name in known]  # type: ignore[misc]
        here = [place for place in members if place.name == name]
        if len(here) == 1:
            return here[0]
        if len(kinds) == 1:
            return self._place(kinds[0], name)
        if kinds:
            found.warn(f"'{name}' is both an agent and a workflow, so this isn't used.", file,
                       "fallback", "Rename one of them.")
        else:
            found.warn(f"There is no agent or workflow called '{name}'.", file, "fallback",
                       suggest(name, {*found.agent_files, *found.workflow_files}, "names"))
        return None

    # ── Rules and models ─────────────────────────────────────────────────────

    def _rules(
        self, rules: list[RoutingRule], places: list[Place], file: str | None
    ) -> list[tuple[str, Place | None]]:
        """Return the rules that can be used."""
        from agentflow.project.checks import _check_condition

        usable: list[tuple[str, Place | None]] = []
        for number, rule in enumerate(rules):
            setting = f"routingRules.{number}"
            condition = rule.condition.strip()
            try:
                _check_condition(condition)
            except RuleConditionError:
                self._found.warn("This rule can't be read, so it is skipped.", file, setting,
                                 "Write it like: 'word' in message")
                continue
            others = names_in_rule(condition) - {"message"}
            if others:
                self._found.warn(
                    f"This rule uses '{sorted(others)[0]}', which only an application knows, so it is "
                    "skipped.", file, setting, "Here, a rule can only use the message.")
                continue
            to = [place for place in places if place.name == rule.route_to]
            if rule.route_to == DIRECT and not to:
                usable.append((condition, None))
            elif len(to) == 1:
                usable.append((condition, to[0]))
            elif to:
                self._found.warn(
                    f"'{rule.route_to}' is both an agent and a workflow, so this rule is skipped.",
                    file, setting, "Rename one of them.")
            else:
                self._found.warn(
                    f"This rule leads to '{rule.route_to}', which isn't here, so it is skipped.", file,
                    setting, suggest(rule.route_to, [place.name for place in places], "places"))
        return usable

    def _model(self, name: str | None) -> tuple[str, str] | None:
        settings = self._found.settings
        asking = AgentConfig(name="ask", **({"model": name} if name else {}))
        chosen = choose_model(asking, settings)
        return None if isinstance(chosen, Problem) else chosen

    def _check_models(self) -> None:
        """Say so if a level needs a model, and none was chosen."""
        for level in self._levels.values():
            if level.asks_a_model and level.model is None:
                self._found.error(
                    NO_MODEL, SETTINGS_FILE, "model",
                    f"Set provider and model in {SETTINGS_FILE}.")
                return


def names_in_rule(condition: str) -> set[str]:
    """Return the names of the values that a condition looks at."""
    return set(re.findall(r"\w+", _QUOTED.sub(" ", condition))) - _NAMES_IN_RULES


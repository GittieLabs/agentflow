"""What ``agentflow check`` finds about the results that steps give back and take."""
from __future__ import annotations

import pytest

from agentflow.cli import main
from tests.test_project_checks import EXAMPLE, check, outside  # noqa: F401
from tests.test_results import test_mistakes as mistakes

PLAN, WORKFLOW = "context/agents/plan.prompt.md", "context/workflows/article.workflow.md"
TOOLS = '''
from agentflow import handler

@handler
def split(message, prior_outputs):
    return "a"

@handler(returns={"parts": list[str], "count": int})
def divide(message, prior_outputs):
    return {"parts": ["a"], "count": 1}
'''


def project(steps, returns="returns: {title: text, sections: list}", **files):
    lines = "\n".join(f"  - {step}" for step in steps)
    return {
        **dict.fromkeys(EXAMPLE), "agentflow.yaml": EXAMPLE["agentflow.yaml"],
        "tools/parts.py": TOOLS,
        PLAN: f"---\nname: plan\n{returns}\n---\nPlan.",
        "context/agents/writer.prompt.md": "---\nname: writer\n---\nWrite.",
        WORKFLOW: f"---\nname: article\nnodes:\n{lines}\n---\n",
        **files,
    }


def first(name="plan", **settings):
    kind = "handler" if name in ("split", "divide", "added") else "agent"
    extra = "".join(f", {key}: {value}" for key, value in settings.items())
    return f"{{id: {name}, {kind}: {name}{extra}, next: last}}"


def last(takes=None, foreach=None):
    repeats = f", foreach: {foreach}" if foreach else ""
    return f"{{id: last, agent: writer{repeats}, inputs: {{message: {takes or '__loop__.text'}}}}}"


def found(problems):
    return [(each.severity, f"{each.message} {each.fix}") for each in problems]


TITEL = "'plan' doesn't give back 'titel'. Did you mean 'title'?"


@pytest.mark.parametrize("steps, expected", [
    ([first(), last("plan.artifacts.title")], []),
    ([first(), last(foreach="plan.artifacts.sections")], []),
    ([first(), last("plan.text")], []),
    ([first(), last("plan.artifacts.titel")], [("error", TITEL)]),
    ([first(), last("plan.artifacts.zzz")],
     [("error", "'plan' doesn't give back 'zzz'. The results here are: sections, title.")]),
    ([first(), last(foreach="plan.artifacts.titel")], [("error", TITEL)]),
    ([first(), last(foreach="plan.artifacts.title")],
     [("error", "'title' isn't a list. Choose one of its lists: sections.")]),
    ([first(), last(foreach="plan.text")],
     [("error", "A step can only repeat for a list. Choose one of its lists: sections.")]),
    ([first("writer"), last("writer.artifacts.x")],
     [("warning", "'writer' doesn't give back named results, so this would be empty. "
                  "Say what it gives back, with returns, or use writer.text.")]),
    ([first("writer"), last(foreach="writer.artifacts.x")],
     [("warning", "'writer' doesn't give back named results, so this would be empty. "
                  "Say what it gives back, with returns.")]),
    ([first("writer"), last(foreach="writer.text")],
     [("warning", "A step can only repeat for a list. 'writer' has no lists. Add one to what it "
                  "gives back.")]),
    ([first("split"), last("split.artifacts.x")], []),
    ([first("split"), last(foreach="split.artifacts.x")], []),
    ([first("split"), last(foreach="split.text")],
     [("warning", "A step can only repeat for a list. Use one that 'split' gives back, such as "
                  "split.artifacts.items.")]),
    ([first("divide"), last(foreach="divide.artifacts.parts")], []),
    ([first("divide"), last("divide.artifacts.part")],
     [("error", "'divide' doesn't give back 'part'. Did you mean 'parts'?")]),
    ([first("divide"), last(foreach="divide.artifacts.count")],
     [("error", "'count' isn't a list. Choose one of its lists: parts.")]),
])
def test_what_steps_take(check, steps, expected):  # noqa: F811
    problems = check(project(steps))
    assert found(problems) == expected
    for problem in problems:
        assert problem.file == WORKFLOW
        assert problem.setting in ("nodes.last.inputs.message", "nodes.last.foreach")


@pytest.mark.parametrize("name, takes, expected", [
    ("plan", "title", "error"), ("plan", "results", None), ("plan", "error_index", None),
    ("writer", "title", "warning"), ("split", "title", "warning"), ("divide", "parts", "error"),
])
def test_repeated_steps_give_back_one_list(check, name, takes, expected):  # noqa: F811
    steps = [
        "{id: first, handler: divide, next: each}",
        f"{{id: each, {'handler' if name in ('split', 'divide') else 'agent'}: {name}, "
        "foreach: first.artifacts.parts, inputs: {message: __loop__.text}, next: last}",
        last(f"each.artifacts.{takes}"),
    ]
    message = ("'each' repeats, so it only gives back a list called 'results'. "
               "Use each.artifacts.results.")
    assert found(check(project(steps))) == ([(expected, message)] if expected else [])


def test_a_list_that_is_missing(check):  # noqa: F811
    problems = check(project([first(), last(foreach="plan.artifacts.title")], "returns: {title: text}"))
    assert found(problems) == [
        ("error", "'title' isn't a list. 'plan' has no lists. Add one to what it gives back.")]


@pytest.mark.parametrize(
    "returns, place, message", [case for case in mistakes.pytestmark[0].args[1]
                                if not isinstance(case[0], dict) or True not in case[0]])
def test_mistakes_in_the_setting(check, returns, place, message):  # noqa: F811
    """Once, where it is, and not again for each step that uses the agent."""
    import json
    steps = [first(), last("plan.artifacts.title")]
    [problem] = check(project(steps, f"returns: {json.dumps(returns, ensure_ascii=False)}"))
    assert (problem.severity, problem.file) == ("error", PLAN)
    assert problem.setting == f"returns.{place}".rstrip(".")
    assert f"{problem.message} {problem.fix}" == message


def test_names_that_yaml_reads_as_something_else(check):  # noqa: F811
    [problem] = check(project([first()[:-12] + "}"], "returns: {yes: text}"))
    assert problem.setting == "returns.True" and "isn't read as text" in problem.message


@pytest.mark.parametrize("params, name", [
    ("{output_config: {effort: low, format: {}}}", "output_config.format"),
    ("{text: {format: {}}}", "text.format"), ("{response_format: {}}", "response_format"),
    ("{response_mime_type: text/plain}", "response_mime_type"),
    ("{response_schema: {}}", "response_schema"), ("{response_json_schema: {}}", "response_json_schema"),
])
def test_a_form_in_params(check, params, name):  # noqa: F811
    steps = [first(), last("plan.text")]
    problems = check(project(steps, f"returns: {{title: text}}\nparams: {params}"))
    assert found(problems) == [("error", f"'{name}' is also set by returns. Remove one of them.")]
    assert (problems[0].file, problems[0].setting) == (PLAN, "params")
    assert check(project(steps, f"params: {params}")) == []
    assert check(project(steps, "returns: {title: text}\nparams: {output_config: {effort: low}}")) == []


SETUP = '''
from contextlib import asynccontextmanager
from agentflow import handler

@handler(returns={"parts": list[str]})
def made(message, prior_outputs):
    return {"parts": []}

@asynccontextmanager
async def setup(project):
    project.add_handler("added", made)
    yield
'''


def test_functions_from_setup(check, tmp_path, capsys, monkeypatch):  # noqa: F811
    steps = [first("added"), last("added.artifacts.part")]
    check(project(steps, **{"project.py": SETUP}))
    monkeypatch.chdir(tmp_path)
    assert main(["check"]) == 0
    assert "isn't in tools/" in capsys.readouterr().out
    assert main(["check", "--setup"]) == 1
    shown = capsys.readouterr().out
    assert "'added' doesn't give back 'part'." in shown and "Did you mean 'parts'?" in shown


def test_printed_by_check(check, tmp_path, capsys, monkeypatch):  # noqa: F811
    check(project([first("writer"), last("writer.artifacts.x")]))
    monkeypatch.chdir(tmp_path)
    assert main(["check"]) == 0
    assert "doesn't give back named results" in capsys.readouterr().out



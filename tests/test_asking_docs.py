"""The guide to asking the project works as it is written."""
import json
import re
from pathlib import Path

import pytest

from agentflow import Project
from agentflow.cli import main
from agentflow.project import models, project as project_module
from agentflow.types import AgentResponse

DOCS = Path(__file__).parent.parent / "docs"
GUIDE = (DOCS / "guides/asking.md").read_text()
FILES = dict(re.findall(r"`(context/[^`]+)`:\n\n```markdown\n(.*?)```", GUIDE, re.S))
AGENTS = re.findall(r"^\| `(\w+)` \| (.+?) \|$", GUIDE, re.M)


class Model:
    """Goes to support, and then to refund. Everything else it answers."""

    async def chat(self, messages, system="", answer_form=None, **options):
        if not answer_form:
            return AgentResponse(text="We will pay it back.")
        places = answer_form["properties"]["goes_to"]["enum"]
        return AgentResponse(text=json.dumps({"because": "It fits.", "goes_to": next(name for name in ("support", "refund") if name in places)}))


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "is_installed", lambda provider_type: True)
    monkeypatch.setattr(project_module, "create_provider", lambda *args: Model())
    files = {
        "agentflow.yaml": "name: Shop\nprovider: anthropic\nmodel: pretend\n", ".env": "ANTHROPIC_API_KEY=pretend-key\n", **FILES,
        **{f"context/agents/{name}.prompt.md": f"---\nname: {name}\ndescription: {about}\n---\nAnswer." for name, about in AGENTS},
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    return tmp_path


def test_the_files_have_no_mistakes(folder, capsys):
    assert {"context/domains/support.domain.md", "context/domains/sales.domain.md", "context/router.prompt.md"} == set(FILES)
    assert [name for name, _ in AGENTS] == ["quote", "refund", "repair", "answer"]
    assert main(["check", "--project", str(folder)]) == 0
    said = capsys.readouterr().out
    assert "error " not in said and "warning " not in said, said


async def test_asking_goes_where_the_guide_says(folder):
    async with Project(folder) as project:
        record = await (await project.ask("My order is late")).wait()
        by_rule = await project.where("I was charged twice")
    assert [step["name"] for step in record.asked] == ["support", "refund"]
    assert (by_rule.steps[1]["how"], by_rule.to["name"] if isinstance(by_rule.to, dict) else by_rule.to.name) == ("rule", "refund")


def test_the_guide_to_domains_in_python_says_what_is_true():
    text = (DOCS / "guides/domain-routing.md").read_text()
    assert "used by the router LLM" not in text and "'content' in message" not in text
    assert "asking.md" in text

"""The examples of choices in the docs work as they are written."""
import re
from pathlib import Path

import pytest

from agentflow.cli import main
from agentflow.config.choices import TESTS
from agentflow.project import models

DOCS = Path(__file__).parent.parent / "docs"
TEXT = (DOCS / "concepts/workflows.md").read_text()
[EXAMPLE] = re.findall(r"```markdown\n(---\nname: Support\n.*?\n---\n)```", TEXT, re.S)


@pytest.fixture
def project(tmp_path):
    files = {
        "agentflow.yaml": "name: Helper\nprovider: anthropic\nmodel: pretend\n", ".env": "ANTHROPIC_API_KEY=pretend-key\n",
        "context/workflows/support.workflow.md": EXAMPLE,
        "context/agents/sort.prompt.md": "---\nname: sort\nreturns:\n  team: {kind: choice, choices: [billing, technical, other]}\n"
                                         "  amount: number\n---\nSort this.",
        "tools/people.py": "from agentflow import handler\n\n@handler\ndef tell_sam(message, prior_outputs):\n    return 'Told'\n",
        **{f"context/agents/{name}.prompt.md": f"---\nname: {name}\n---\nAnswer this." for name in ("refund", "look_up", "reply")},
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    return tmp_path


def test_the_example_has_no_mistakes(project, capsys, monkeypatch):
    monkeypatch.setattr(models, "is_installed", lambda provider_type: True)
    main(["check", "--project", str(project)])
    said = capsys.readouterr().out
    assert "error " not in said and "warning " not in said, said


def test_the_table_has_every_test():
    table = TEXT.split("one test:\n")[1].split("### Which nodes run")[0]
    written = {word.split(":")[0] for word in re.findall(r"`([^`]+)`", table)}
    assert set(TESTS) <= written

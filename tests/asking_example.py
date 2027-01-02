"""A project with two domains, as in the guide to asking the project."""
from __future__ import annotations

from pathlib import Path

ROUTER, SALES, SUPPORT = (
    "context/router.prompt.md", "context/domains/sales.domain.md", "context/domains/support.domain.md")
STYLE = "context/shared/how-we-speak.context.md"


def agent(name: str, description: str = "", more: str = "", body: str = "Help.") -> str:
    about = f"description: {description}\n" if description else ""
    return f"---\nname: {name}\n{about}{more}---\n{body}\n"


def workflow(name: str, description: str, *agents: str) -> str:
    steps = "".join(
        f"  - {{id: s{number}, agent: {each}, onError: abort"
        + (f", inputs: {{message: s{number - 1}.text}}" if number else "")
        + (f", next: s{number + 1}" if number + 1 < len(agents) else "") + "}\n"
        for number, each in enumerate(agents))
    return f"---\nname: {name}\ndescription: {description}\nnodes:\n{steps}---\n"


EXAMPLE = {
    "agentflow.yaml": "name: Shop\nprovider: google\nmodel: gemini-x\n",
    "context/agents/quote.prompt.md": agent("quote", "Says what something costs", body="Quote {{currency}}."),
    "context/agents/refund.prompt.md": agent("refund", "Gives money back", body="Refund it."),
    "context/agents/answer.prompt.md": agent("answer", "Answers anything else", body="Answer it."),
    "context/agents/plan.prompt.md": agent(
        "plan", "Plans a visit", "context_files: [shared/how-we-speak.context.md]\n", "Plan it."),
    "context/workflows/big-order.workflow.md": workflow("big-order", "Takes an order of over 100", "plan"),
    "context/workflows/repair.workflow.md": workflow("repair", "Mends what is broken", "plan", "answer"),
    STYLE: "Be kind.",
    SALES: "---\nname: sales\ndescription: Prices and orders\nagents: [quote]\nworkflows: [big-order]\n---\n",
    SUPPORT: """---
name: support
description: Payments, repairs and questions
agents: [refund, answer]
workflows: [repair]
contextFiles: [shared/how-we-speak.context.md]
fallback: answer
---
Anything about a late delivery goes to repair.
""",
    ROUTER: "---\nfallback: answer\n---\n",
}


def write(folder: Path, changes: dict[str, str | None] | None = None) -> Path:
    """Write the example, with changes. None leaves a file out."""
    for name, text in {**EXAMPLE, **(changes or {})}.items():
        if text is not None:
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    return folder

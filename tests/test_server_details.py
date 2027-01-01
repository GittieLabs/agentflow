"""Asking the server how something is set up."""
from __future__ import annotations

import pytest

pytest.importorskip("starlette")

from tests.serving import SECRET, Page, make, outside  # noqa: E402, F401


async def test_an_agent_and_a_workflow(make):
    name = "My/writer 100%?"
    async with Page(make({
        "context/agents/odd.prompt.md": f"---\nname: {name}\nparams: {{key: {SECRET}}}\n---\nUse {SECRET}",
    })) as page:
        agent = await page.client.get("/api/config/agent/My%2Fwriter%20100%25%3F")
        assert agent.status_code == 200
        assert (agent.json()["name"], agent.json()["model"]) == (name, "gemini-x")
        assert SECRET not in agent.text
        report = (await page.client.get("/api/config/workflow/report")).json()
        assert [step["id"] for step in report["steps"]] == ["draft", "check"]


@pytest.mark.parametrize("path", ["agent/gone", "workflow/writer", "tool/search", "agent/../writer"])
async def test_something_that_is_not_there(make, path):
    async with Page(make()) as page:
        answer = await page.client.get(f"/api/config/{path}")
        assert answer.status_code == 404 and answer.json()["message"]


async def test_signing_in_is_needed(make):
    async with Page(make()) as page:
        page.client.cookies.clear()
        assert (await page.client.get("/api/config/agent/writer")).status_code == 401

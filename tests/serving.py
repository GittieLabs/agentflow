"""Helpers for testing the server."""
from __future__ import annotations

import asyncio

import httpx
import pytest

from agentflow import Project
from agentflow.project import models, project as project_module
from agentflow.server.app import create_app
from tests.pretend import FILES, REPORT, SECRET, FakeModel, plainly, workflow

HOME = "http://127.0.0.1:8400"
TOKEN = "the-login-token"


@pytest.fixture(autouse=True)
def outside(monkeypatch):
    monkeypatch.setattr(models, "is_installed", lambda provider_type: True)
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)


@pytest.fixture
def make(tmp_path, monkeypatch):
    """Create a project whose models all reply with a function."""
    def build(files=None, reply=plainly):
        for name, text in {**FILES, **REPORT, **(files or {})}.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        fake = FakeModel(reply)
        monkeypatch.setattr(project_module, "create_provider", lambda *args: fake)
        project = Project(tmp_path)
        project.fake = fake
        return project

    return build


class Page:
    """A signed-in page."""

    def __init__(self, project, **options):
        self.project = project
        self.app = create_app(project, TOKEN, **options)
        self.runs = self.app.state.runs

    async def __aenter__(self):
        await self.project.__aenter__()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(self.app), base_url=HOME, headers={"Origin": HOME})
        await self.post("/api/session", token=TOKEN)
        return self

    async def __aexit__(self, *error):
        await self.runs.close()
        await self.client.aclose()
        await self.project.__aexit__(*error)

    async def post(self, path, **body):
        return await self.client.post(path, json=body)

    async def start(self, target="report", message="hi", kind="workflow", **variables):
        response = await self.post(
            "/api/runs", kind=kind, target=target, message=message, variables=variables)
        assert response.status_code == 201, response.text
        return response.json()["id"]

    async def listed(self):
        return (await self.client.get("/api/runs")).json()["runs"]

    async def waiting(self, run_id, count=1):
        """Wait until a run is asking for this many approvals."""
        for _ in range(200):
            live = self.runs.get(run_id)
            if live and len(live.approvals) == count:
                return [approval.shown() for approval in live.approvals]
            await asyncio.sleep(0.01)
        raise AssertionError("It never asked")

    async def answer(self, run_id, approval_id, **body):
        return await self.post(f"/api/runs/{run_id}/approvals/{approval_id}", **body)

    async def ended(self, run_id):
        for _ in range(300):
            record = self.project.runs.get(run_id)
            if record.status != "running":
                return record
            await asyncio.sleep(0.01)
        raise AssertionError("It never ended")


__all__ = ["HOME", "SECRET", "TOKEN", "Page", "make", "outside", "workflow"]

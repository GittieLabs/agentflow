"""Trying a tool without an agent."""
from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("starlette")

from agentflow.project import tools as tools_module  # noqa: E402
from tests.pretend import SECRET  # noqa: E402
from tests.service import service  # noqa: E402, F401
from tests.serving import Page, make, outside  # noqa: E402, F401
from tests.test_project_tools import FILE, INPUT, KEY, tool_file  # noqa: E402

MORE = '''
import asyncio, time
from agentflow import tool

@tool
def fails() -> str:
    """Fails."""
    raise RuntimeError("it broke with %s")

@tool
async def slow() -> str:
    """Slow."""
    await asyncio.sleep(30)

@tool
def parts(n: int) -> dict:
    """Parts."""
    return {"n": n}
''' % SECRET
SETUP = """from contextlib import asynccontextmanager
from agentflow import ToolRegistry

@asynccontextmanager
async def setup(project):
    tools = ToolRegistry()
    async def call(**values):
        return f"from setup {values}"
    tools.add_tool('added', call, 'Added.')
    project.add_tools(tools)
    yield
"""


@pytest.fixture
def page(make, service):
    def build(*lines, files=None, **options):
        return Page(make({
            FILE: tool_file(f"{service.address}/find", *INPUT, *lines),
            ".env": f"WEATHER={KEY}\n", "tools/more.py": MORE, "project.py": SETUP, **(files or {}),
        }), **options)
    return build


async def tried(page, name="look_up", **inputs):
    response = await page.post("/api/tools/try", name=name, inputs=inputs)
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_web_service(page, service):
    service.answer = {"a": {"b": "green"}, "other": [1, None]}
    async with page("take: a.b") as open_page:
        found = await tried(open_page, q="tea")
        assert (found["status"], found["answer"], found["text"], found["failed"]) == (
            200, service.answer, "green", False)
        assert found["seconds"] >= 0 and found["cut"] == 0
        assert service.last.query == [("q", "tea")]
        assert await open_page.listed() == []  # It isn't a run


async def test_by_its_file(page):
    async with page() as open_page:
        assert (await tried(open_page, FILE, q="tea"))["status"] == 200


async def test_an_answer_with_keys_and_odd_text(page, service):
    service.answer = (200, {"Content-Type": "application/json"},
                      f'{{"a": "{KEY} {SECRET}", "b": NaN, "c": "\\ud83d", "{KEY}": 1e999}}')
    async with page("keys: [{variable: WEATHER, header: X-Key}]") as open_page:
        found = await tried(open_page, q="tea")
        assert found["status"] == 200
        assert KEY not in str(found) and SECRET not in str(found)


@pytest.mark.parametrize("name, inputs, text, failed", [
    ("search", {"query": "x"}, "found x", False),
    ("added", {"a": 1}, "from setup {'a': 1}", False),
    ("parts", {"n": 2}, '{"n": 2}', False),
    ("fails", {}, "it broke with [hidden]", True),
])
async def test_a_python_tool(name, inputs, text, failed, page):
    async with page() as open_page:
        found = await tried(open_page, name, **inputs)
        assert (found["text"], found["failed"]) == (text, failed)
        assert found["status"] is None and found["answer"] is None


async def test_wrong_inputs(page, service):
    async with page() as open_page:
        found = await tried(open_page, wrong="x")
        assert found["failed"] and "isn't one of its inputs" in found["text"]
        assert (await tried(open_page, "search", wrong="x"))["failed"]
        assert service.received == []
        sent = await open_page.post("/api/tools/try", name="look_up", inputs=["x"])
        assert sent.status_code == 422


async def test_a_tool_with_a_mistake(page, service):
    async with page("seconds: 0") as open_page:
        sent = await open_page.post("/api/tools/try", name="look_up", inputs={"q": "x"})
        assert sent.status_code == 422 and sent.json()["problems"][0]["setting"] == "seconds"
        assert service.received == []


async def test_what_isnt_there(page):
    async with page() as open_page:
        for sent in ({"name": "nope", "inputs": {}}, {"name": 5, "inputs": {}}, {"inputs": {}}):
            found = await open_page.post("/api/tools/try", **sent)
            assert found.status_code == (404 if sent.get("name") == "nope" else 422)


def editing(service, **changes):
    return {"kind": "tool", "start": {"source": "file", "name": "look_up"}, "changes": {
        "address": f"{service.address}/new", **changes}}


async def test_before_saving(page, service, tmp_path):
    async with page() as open_page:
        before = (tmp_path / FILE).read_text()
        opened = (await open_page.post(
            "/api/edit/open", kind="tool", start={"source": "file", "name": "look_up"})).json()
        edit = {**editing(service), "hash": opened["hash"]}
        sent = await open_page.post("/api/tools/try", edit=edit, inputs={"q": "x"})
        assert sent.json()["status"] == 200 and service.last.path == "/new?q=x"
        assert (tmp_path / FILE).read_text() == before
        assert not (tmp_path / ".agentflow/versions").exists()
        edit["changes"]["seconds"] = 0
        sent = await open_page.post("/api/tools/try", edit=edit, inputs={"q": "x"})
        assert sent.status_code == 422 and sent.json()["problems"][0]["setting"] == "seconds"
        assert len(service.received) == 1
        other = {**edit, "kind": "agent", "start": {"source": "file", "name": "writer"}}
        assert (await open_page.post("/api/tools/try", edit=other, inputs={})).status_code == 422


async def test_when_editing_is_off(page, service):
    async with page(read_only=True) as open_page:
        assert (await tried(open_page, q="tea"))["status"] == 200
        sent = await open_page.post("/api/tools/try", edit=editing(service), inputs={"q": "x"})
        assert sent.status_code == 403
        assert len(service.received) == 1


async def test_signing_in_is_needed(page, service):
    async with page() as open_page:
        open_page.client.cookies.clear()
        sent = await open_page.post("/api/tools/try", name="look_up", inputs={"q": "x"})
        assert sent.status_code == 401 and service.received == []


async def test_a_python_tool_that_takes_too_long(page, monkeypatch):
    monkeypatch.setattr(tools_module, "LONGEST_TRY", 0.05)
    async with page() as open_page:
        found = await tried(open_page, "slow")
        assert found["failed"] and "didn't finish" in found["text"]


async def test_too_many_at_once(page, monkeypatch):
    monkeypatch.setattr(tools_module, "LONGEST_TRY", 0.3)
    async with page() as open_page:
        going = [asyncio.create_task(tried(open_page, "slow")) for _ in range(10)]
        await asyncio.sleep(0.1)
        sent = await open_page.post("/api/tools/try", name="slow", inputs={})
        assert sent.status_code == 409
        assert sent.json()["message"] == "10 tries are already going. Wait for one to finish."
        await asyncio.gather(*going)
        assert (await tried(open_page, "added"))["failed"] is False

"""Who may use the server."""
from __future__ import annotations

import os
import stat
import subprocess
import sys

import pytest

pytest.importorskip("starlette")
import httpx  # noqa: E402

from agentflow import Project, ProjectError  # noqa: E402
from agentflow.project.create import create_project  # noqa: E402
from agentflow.project import models  # noqa: E402
from agentflow.server import app as app_module  # noqa: E402
from agentflow.server.access import load_token  # noqa: E402
from agentflow.server.app import create_app  # noqa: E402

HOME = "http://127.0.0.1:8400"
TOKEN = "the-login-token"
SECRET = "sk-very-secret-value"


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "is_installed", lambda provider_type: True)
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    create_project(tmp_path, "anthropic", None, {})
    return Project(tmp_path)


@pytest.fixture
def connect(project):
    """Return a client for an app, as a page on ``home`` would be."""
    def build(token=TOKEN, home=HOME, **options):
        transport = httpx.ASGITransport(
            create_app(project, token, **options), raise_app_exceptions=False)
        return httpx.AsyncClient(transport=transport, base_url=home, headers={"Origin": home})
    return build


async def sign_in(client, token=TOKEN):
    return await client.post("/api/session", json={"token": token})


async def test_signing_in(connect):
    client = connect()
    assert (await client.get("/api/session")).status_code == 401
    refused = await client.get("/api/project")
    assert refused.status_code == 401 and refused.json()["problems"] == []
    assert (await sign_in(client)).status_code == 204
    assert (await client.get("/api/session")).status_code == 204
    found = (await client.get("/api/project")).json()
    assert [workflow["name"] for workflow in found["workflows"]] == ["article"]
    assert found["problems"] == [] and SECRET not in str(found)


@pytest.mark.parametrize("body", [
    {"token": "wrong"}, {"token": ""}, {"token": None}, {"token": "é"}, {}, [], "x",
])
async def test_wrong_tokens(connect, body):
    client = connect()
    response = await client.post("/api/session", json=body)
    assert response.status_code == 401 and "set-cookie" not in response.headers


async def test_cookie_is_protected_and_belongs_to_one_project(connect):
    first = (await sign_in(connect())).headers["set-cookie"]
    second = (await sign_in(connect(token="another"), "another")).headers["set-cookie"]
    assert first.split("=")[0] != second.split("=")[0]
    for part in ("httponly", "samesite=strict", "path=/", "max-age=2592000"):
        assert part in first.lower()


async def test_cookie_for_another_token_is_refused(connect):
    client = connect()
    name = (await sign_in(client)).headers["set-cookie"].split("=")[0]
    client.cookies.clear()
    client.cookies.set(name, "wrong")
    assert (await client.get("/api/project")).status_code == 401


@pytest.mark.parametrize("home", [
    "http://localhost:8400", "http://127.0.0.1:9", "http://[::1]:8400", "http://LOCALHOST",
])
async def test_names_for_this_computer(connect, home):
    assert (await sign_in(connect(home=home))).status_code == 204


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8400", "127.0.0.1.evil.example",
                                  "", "localhost@evil.example", "[::1"])
async def test_other_host_names_are_refused(connect, host):
    client = connect()
    for path in ("/", "/api/session"):
        assert (await client.get(path, headers={"Host": host})).status_code == 403


async def test_host_name_can_be_allowed(connect):
    client = connect(home="http://box.example:8400", allowed_hosts=["box.example"])
    assert (await sign_in(client)).status_code == 204


@pytest.mark.parametrize("origin", [
    None, "null", "http://evil.example", "http://127.0.0.1:8401", "http://127.0.0.1",
    "http://127.0.0.1:8400.evil.example", "file://127.0.0.1:8400",
])
async def test_requests_from_other_pages_are_refused(connect, origin):
    client = connect()
    del client.headers["Origin"]
    headers = {"Origin": origin} if origin else {}
    response = await client.post("/api/session", json={"token": TOKEN}, headers=headers)
    assert response.status_code == 403


async def test_only_json_is_accepted(connect):
    # Browsers let any page send text/plain without asking first
    client = connect()
    response = await client.post(
        "/api/session", content=f'{{"token": "{TOKEN}"}}', headers={"Content-Type": "text/plain"})
    assert response.status_code == 403
    response = await client.post(
        "/api/session", content="{", headers={"Content-Type": "application/json"})
    assert response.status_code == 422


@pytest.mark.parametrize("chunked", [True, False])
async def test_huge_bodies_are_refused(connect, chunked):
    async def pieces():
        for _ in range(11):
            yield b" " * 100_000

    response = await connect().post(
        "/api/session", content=pieces() if chunked else b" " * 1_100_000,
        headers={"Content-Type": "application/json"})
    assert response.status_code == 413


async def test_headers_on_every_response(connect, project, monkeypatch):
    client = connect()
    await sign_in(client)
    good = await client.get("/api/project")
    monkeypatch.setattr(project, "describe", lambda: 1 / 0)
    for response in (good, await client.get("/api/project"), await client.get("/nothing"),
                     await client.get("/", headers={"Host": "evil.example"})):
        policy = response.headers["content-security-policy"]
        assert "default-src 'self'" in policy and "frame-ancestors 'none'" in policy
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["referrer-policy"] == "no-referrer"
    assert good.headers["cache-control"] == "no-store"


async def test_unexpected_errors_are_plain(connect, project, monkeypatch):
    client = connect()
    await sign_in(client)

    def fail():
        raise RuntimeError(SECRET)

    monkeypatch.setattr(project, "describe", fail)
    response = await client.get("/api/project")
    assert response.status_code == 500
    assert SECRET not in response.text and "Traceback" not in response.text
    assert response.json()["message"]


def test_token_is_private_and_kept(project):
    folder = project.folder
    token = load_token(folder)
    path = folder / ".agentflow" / "token"
    assert len(token) >= 40 and load_token(folder) == token
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    subprocess.run(["git", "init", "-q", folder], check=True)
    assert subprocess.run(["git", "-C", folder, "check-ignore", "-q", path]).returncode == 0
    path.write_text(" \n")
    assert len(load_token(folder)) >= 40


def test_token_in_a_project_without_the_folder(tmp_path):
    load_token(tmp_path)
    assert (tmp_path / ".agentflow" / ".gitignore").exists()


def test_library_works_without_the_server_packages():
    code = ("import sys; sys.modules['starlette'] = sys.modules['uvicorn'] = None\n"
            "import agentflow, agentflow.cli")
    subprocess.run([sys.executable, "-c", code], check=True)


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs folders it can't write to")
@pytest.mark.parametrize("belongs_to_someone_else", ["folder", "contents of folder", "token", ".env"])
def test_files_of_another_user(tmp_path, belongs_to_someone_else):
    """As in a container whose user isn't the one who created the project."""
    create_project(tmp_path, "anthropic", None, {})
    home = tmp_path / ".agentflow"
    for name in (home / "token", tmp_path / ".env"):
        name.write_text("A=1")
    path, mode = {
        "folder": (home, 0o000), "contents of folder": (home, 0o500),
        "token": (home / "token", 0o000), ".env": (tmp_path / ".env", 0o000),
    }[belongs_to_someone_else]
    if belongs_to_someone_else == "contents of folder":
        (home / "token").unlink()
    path.chmod(mode)
    try:
        with pytest.raises(ProjectError) as caught:
            load_token(Project(tmp_path).folder)
    finally:
        path.chmod(0o700)
    [problem] = caught.value.problems
    assert path.name in problem.message and "AGENTFLOW_UID" in problem.fix


# ── The page's own files ─────────────────────────────────────────────────────


@pytest.fixture
def page(tmp_path_factory, monkeypatch):
    folder = tmp_path_factory.mktemp("static")
    (folder / "assets").mkdir()
    (folder / "index.html").write_text("<title>AgentFlow</title>")
    (folder / "assets" / "a-123.js").write_text("1")
    monkeypatch.setattr(app_module, "STATIC", folder)
    return folder


async def test_page_is_served_before_signing_in(connect, page):
    client = connect()
    home, script = await client.get("/"), await client.get("/assets/a-123.js")
    assert "<title>AgentFlow</title>" in home.text and "text/html" in home.headers["content-type"]
    assert home.headers["cache-control"] == "no-cache"  # So an upgrade is noticed
    assert "javascript" in script.headers["content-type"]
    assert "immutable" in script.headers["cache-control"]


@pytest.mark.parametrize("path", ["/nothing", "/assets/no.js", "/api/nothing", "/%2e%2e/secret.txt"])
async def test_unknown_addresses(connect, page, path):
    (page.parent / "secret.txt").write_text("secret")
    client = connect()
    await sign_in(client)
    response = await client.get(path)
    assert response.status_code == 404 and "secret" not in response.text
    if path.startswith("/api"):
        posted = await client.post(path, json={})
        assert posted.status_code == 404 and posted.json()["message"]


async def test_copy_without_the_page(connect, tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "STATIC", tmp_path / "missing")
    response = await connect().get("/")
    assert response.status_code == 503 and "pip install" in response.text

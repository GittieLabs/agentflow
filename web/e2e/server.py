"""Serves an example project whose model is pretend, for the browser tests."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from agentflow import cli
from agentflow.project import models, project
from agentflow.types import AgentResponse, ToolCall

sys.path.insert(0, str(Path(__file__).parents[2] / "tests"))
import asking_example  # noqa: E402

TOKEN = "browser-test-token"
AGENT = "---\nname: {name}\ndescription: {about}\ntools: [{tools}]\n---\n{name} {{{{topic}}}}"
FILES = {
    "agentflow.yaml": f"""name: Research helper
provider: anthropic
model: pretend
servers:
  files:
    command: {json.dumps(sys.executable)}
    args: [{json.dumps(str(Path(__file__).parents[2] / "tests/mcp_program.py"))}, good]
""",
    ".env": "ANTHROPIC_API_KEY=pretend-key-for-tests\nWEATHER_API_KEY=pretend-weather-key\n",
    ".agentflow/token": TOKEN,
    "tools/work.py": '''
from typing import Annotated
from agentflow import NodeOutput, handler, tool

@tool(label="Search documents")
def search(query: Annotated[str, "What to look for"]) -> str:
    """Search."""
    return f"Three documents mention {query}."

@tool(needs_approval=True)
def send_email(to: str, body: str) -> str:
    """Send an email."""
    return f"Sent to {to}"

@handler
def split(message, prior_outputs):
    return NodeOutput(node_id="split", agent_id="", text=message,
                      artifacts={"items": ["one", "two", "three"]})
''',
    "context/agents/writer.prompt.md":
        "---\nname: writer\ndescription: Writes a first draft\ntools: [search]\n---\nwriter",
    "context/agents/editor.prompt.md": "---\nname: editor\n---\neditor about {{topic}}",
    "context/agents/sender.prompt.md": "---\nname: sender\ntools: [send_email]\n---\nsender",
    "context/agents/poet.prompt.md": """---
name: poet
description: Writes poems  # Keep this short
tools: [search]
context_files: [shared/tone.context.md, shared/facts.context.md]
---
# Poems

Write a poem about {{topic}}.
""",
    "context/agents/forecaster.prompt.md":
        "---\nname: forecaster\ndescription: Plans a day out\ntools: [get_forecast, search]\n---\nforecaster",
    "context/tools/get_forecast.tool.md": """---
name: get_forecast
label: Weather forecast
method: GET
address: https://api.weather.example/v1/{city}/forecast
inputs:
  city:
    kind: text
    about: The town, in English
  days:
    kind: number
    optional: true
always:
  query:
    units: metric
keys:
  - variable: WEATHER_API_KEY
    header: X-Api-Key
take:
  temperature: current.temp_c
  summary: current.condition.text
approval: true
---
The forecast for a city, up to 7 days ahead.
""",
    "context/agents/outliner.prompt.md":
        "---\nname: outliner\nreturns: {title: text, points: list}\n---\noutliner",
    "context/agents/spare.prompt.md": "---\nname: spare\n---\nspare",
    "context/agents/namer.prompt.md": "---\nname: namer\n---\nnamer",
    "context/workflows/naming.workflow.md": "---\nname: Naming\nnodes:\n  - {id: only, agent: namer}  # Kept\n---\n",
    "context/shared/tone.context.md": "Be **kind**.\n",
    "context/shared/facts.context.md": "Check every fact.\n",
    "context/workflows/article.workflow.md": """---
name: Article
description: Drafts an article, then edits it
nodes:
  - {id: draft, agent: writer, next: edit}
  - {id: edit, agent: editor, inputs: {message: draft.text}}
---
""",
    "context/workflows/changing.workflow.md": """---
name: Changing
nodes:
  - {id: draft, agent: writer, next: edit}
  - {id: edit, agent: editor, inputs: {message: draft.text}}
---
""",
    "context/workflows/inserting.workflow.md": """---
name: Inserting
nodes:
  - {id: draft, agent: writer, next: edit}  # Keep this
  - {id: edit, agent: spare, inputs: {message: draft.text}}
---
""",
    "context/workflows/shared.workflow.md": """---
name: Shared
nodes:
  - {id: draft, agent: writer, next: edit}  # Keep this
  - {id: edit, agent: spare, inputs: {message: draft.text}}
---
""",
    "context/workflows/news.workflow.md": """---
name: Send the news
nodes:
  - {id: customers, agent: sender, mode: parallel}
  - {id: partners, agent: sender, mode: parallel}
---
""",
    "context/agents/sorter.prompt.md": """---
name: sorter
description: Decides who should answer
returns:
  team:
    kind: choice
    choices: [billing, technical, other]
  amount: number
---
sorter""",
    "context/agents/answerer.prompt.md": "---\nname: answerer\ndescription: Answers a customer\n---\nanswerer",
    "context/workflows/support.workflow.md": """---
name: Support
description: Answers a customer, by what the message is about
nodes:
  - {id: sort, agent: sorter, next: which}
  - id: which
    choose: first
    paths:
      # Money first
      - when: {value: sort.artifacts.team, is: [billing]}
        to: refund
      - name: Needs a fix
        when: {value: sort.artifacts.team, is: [technical]}
        to: fix
    otherwise: reply
  - {id: refund, agent: answerer, inputs: {message: __initial__.text}, next: reply}
  - {id: fix, agent: answerer, inputs: {message: __initial__.text}, next: reply}
  - {id: reply, agent: answerer, inputs: {money: refund.text, repair: fix.text, asked: __initial__.text}}
---
""",
    "context/workflows/repeat.workflow.md": """---
name: Each one
nodes:
  - {id: split, handler: split, next: write}
  - {id: write, agent: writer, foreach: split.artifacts.items, inputs: {message: __loop__.text}, next: finish}
  - {id: finish, agent: writer, inputs: {message: write.text}}
---
""",
}


# Two domains
SHOP = {
    **asking_example.EXAMPLE,
    "agentflow.yaml": "name: Shop\nprovider: anthropic\nmodel: pretend\n",
    **{name: FILES[name] for name in (".env", ".agentflow/token")},
}
EMPTY = {"context/.keep": "", **{name: text for name, text in SHOP.items() if not name.startswith("context/")}}
ABOUT = ["Plans", "Drafts", "Checks", "Shortens", "Translates", "Illustrates", "Summarises", "Publishes"]
TOPICS = ["news articles", "product pages", "release notes", "interviews and long features"]


def large() -> dict[str, str]:
    """A project with long lists, and two agents with the same name."""
    agents = {
        f"context/agents/{does.lower()}-{topic.split()[0]}.prompt.md": AGENT.format(
            name=f"{does.lower()}-{topic.split()[0]}", tools="",
            about=f"{does} {topic} for the website, in the style that the editors agreed on last year",
        ).replace(" {{topic}}", "")
        for does in ABOUT for topic in TOPICS
    }
    agents |= {
        f"context/agents/{name}.prompt.md": f"---\nname: {name}\n---\n{name}"
        for name in ("saved", "copied", "plain", "other")
    }
    agents |= {
        f"context/agents/{name}.prompt.md": f"---\nname: {name}\ntools: [nothing]\n---\n{name}"
        for name in ("mistaken", "wrong")
    }
    agents["context/agents/first-writer.prompt.md"] = "---\nname: Writer\ndescription: Writes the news\n---\nnews"
    agents["context/agents/second-writer.prompt.md"] = "---\nname: Writer\ndescription: Writes poems\n---\npoems"
    workflows = {
        f"context/workflows/{does.lower()}.workflow.md":
            f"---\nname: {does} everything\nnodes:\n  - {{id: only, agent: {does.lower()}-news}}\n---\n"
        for does in ABOUT
    }
    workflows["context/workflows/uses-writer.workflow.md"] = (
        "---\nname: Uses Writer\nnodes:\n  - {id: only, agent: Writer}\n---\n")
    texts = {f"context/shared/{name}.context.md": f"Be {name}.\n" for name in (
        "kind", "brief", "formal", "exact", "warm", "plain", "bold", "calm", "clear", "fair")}
    return {
        **{name: FILES[name] for name in (".env", ".agentflow/token", "tools/work.py")},
        "agentflow.yaml": "name: Large helper\nprovider: anthropic\nmodel: pretend\n",
        ".gitignore": ".env\n.agentflow/\n__pycache__/\n", **agents, **workflows, **texts,
    }


def commit(folder: Path) -> None:
    """Put the project in a repository, except for one changed file and one new one."""
    who = [f"-c user.{name}" for name in ("name=Someone", "email=someone@example.com")]
    for words in ("init -q -b main", "add -A", f"{' '.join(who)} -c commit.gpgsign=false commit -qm First"):
        subprocess.run(["git", *words.split()], cwd=folder, check=True)
    for name in ("user.name", "user.email"):
        subprocess.run(["git", "config", name, "someone@example.com"], cwd=folder, check=True)
    with open(folder / "context/agents/plain.prompt.md", "a") as file:
        file.write(" and more")
    (folder / "context/agents/new.prompt.md").write_text("---\nname: new\ndescription: Just made\n---\nnew")


def filled(form: dict, words: str):
    """An answer in a form, with the second item of each list as short as it can be."""
    can_be_null = "anyOf" in form or "null" in form.get("type", "")
    if can_be_null and words.startswith("second"):
        return None
    form = form.get("anyOf", [form])[0]
    kinds = form["type"]
    if "object" in kinds:
        return {name: filled(part, f"{words}{name}") for name, part in form["properties"].items()}
    if "array" in kinds:
        return [filled(form["items"], "first "), filled(form["items"], "second ")]
    if "string" in kinds:
        return form["enum"][0] if "enum" in form else f"The *{words}* <b>here</b>"
    return 120 if "number" in kinds else True


class News(BaseHTTPRequestHandler):
    """A service that answers with what it was asked for, for tools to call."""

    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        body = json.dumps({
            "found": 2, "asked": {"path": self.path, "key": self.headers.get("X-Api-Key")},
            "data": {"articles": [
                {"title": "Rain <b>today</b>", "link": {"url": "https://news.example/1"}},
                {"title": "Sun tomorrow", "link": {"url": "https://news.example/2"}},
            ]},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Catalog(BaseHTTPRequestHandler):
    """MCP servers, one for each address. A test says what its own one offers."""

    offers: dict[str, list] = {}

    def log_message(self, *args) -> None:
        pass

    def reply(self, status: int, answer=None) -> None:
        body = json.dumps(answer).encode() if answer else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read(self):
        return json.loads(self.rfile.read(int(self.headers["Content-Length"])))

    def do_PUT(self) -> None:
        self.offers[self.path] = self.read()
        self.reply(204)

    def do_GET(self) -> None:
        self.reply(405)

    def do_DELETE(self) -> None:
        self.reply(405)

    def do_POST(self) -> None:
        asked = self.read()
        key = self.headers.get("Authorization", "")
        if not key.startswith("Bearer "):
            return self.reply(401)
        if "id" not in asked:
            return self.reply(202)
        answer = {"error": {"code": -32601, "message": "Method not found"}}
        if asked["method"] == "initialize":
            answer = {"result": {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
                                 "serverInfo": {"name": "catalog", "version": "1"}}}
        elif asked["method"] == "tools/list":
            answer = {"result": {"tools": self.offers[self.path]}}
        elif asked["method"] == "tools/call":
            given = asked["params"]
            said = f"{given['name']} about {given['arguments']['topic']} with {key.removeprefix('Bearer ')}"
            answer = {"result": {"content": [{"type": "text", "text": said}]}}
        self.reply(200, {"jsonrpc": "2.0", "id": asked["id"], **answer})


def choice(places: list[str], asked: str) -> dict:
    """Where a message goes: the place whose word is in it."""
    words = {"cost": ("sales", "quote"), "broken": ("support", "repair"), "back": ("support", "refund"), "twice": ("support", "refund")}
    for word, names in words.items():
        found = [place for place in places if word in asked and place in names]
        if found:
            because = "It is about a payment that went wrong." if word == "twice" else f"It says <b>{word}</b>."
            return {"because": because, "goes_to": found[0]}
    return {"because": "It is about something else.", "goes_to": places[-1]}


class Pretend:
    """Does what the message says: "slow", "fail", "busy", or answers."""

    async def chat(self, messages, system="", answer_form=None, **options):
        asked = next(m.content for m in messages if m.role.value == "user")
        rounds = sum(m.role.value == "assistant" for m in messages)
        usage = {"input_tokens": 900, "output_tokens": 120}

        def reply(text, *calls, thinking=""):
            return AgentResponse(
                text=text, tool_calls=list(calls), usage=usage, metadata={"thinking": thinking},
                stop_reason="tool_use" if calls else "end_turn",
            )

        if "fail" in asked:
            raise RuntimeError("The model is overloaded")
        if "slow" in asked and not system.startswith("writer"):
            await asyncio.sleep(600)
        await asyncio.sleep(0.3 if "busy" not in asked else 0)
        if answer_form and "goes_to" in answer_form["properties"]:
            return reply(json.dumps(choice(answer_form["properties"]["goes_to"]["enum"], asked)))
        if answer_form:
            answer = filled(answer_form, "")
            if system.startswith("sorter"):
                answer["team"] = "technical" if "broken" in asked else "billing"
            return reply(json.dumps(answer))
        if system.startswith("sender") and rounds == 0:
            return reply("", ToolCall("same", "send_email", {
                "to": "team@example.com", "body": "Hello all,\nthe report is ready.\u202e"}))
        if system.startswith("reader"):
            if rounds == 0:
                return reply("", *(ToolCall("news", tool["name"], {"topic": asked}) for tool in options["tools"]))
            return reply("It said:\n\n```\n" + "\n".join(each.content for each in messages[-1].tool_results) + "\n```")
        if system.startswith("writer") and rounds == 0:
            calls = [ToolCall(str(n), "search", {"query": asked[:40]})
                     for n in range(1500 if "busy" in asked else 1)]
            return reply("I'll look this up first.", *calls, thinking="The person wants facts.")
        if system.startswith("editor"):
            return reply(f"Final article.\n\n<b>Not bold</b> ![](http://evil.example/x.png)\n\n{asked}")
        return reply(f"Finished: {asked}")


def main() -> int:
    projects = {"--large": large(), "--shop": SHOP, "--empty": EMPTY}
    which = next((word for word in sys.argv[1:] if word in projects), "")
    is_large = which == "--large"
    options = [word for word in sys.argv[1:] if word not in projects]
    folder = Path(os.environ.get(f"E2E_{which[2:].upper() or 'FOLDER'}") or tempfile.mkdtemp())
    for name, text in projects.get(which, FILES).items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    if is_large:
        commit(folder)
    else:
        for name, kind in (("news", News), ("catalog", Catalog)):
            service = ThreadingHTTPServer(("127.0.0.1", 0), kind)
            threading.Thread(target=service.serve_forever, daemon=True).start()
            (folder / ".agentflow" / name).write_text(f"http://127.0.0.1:{service.server_port}")
    models.is_installed = lambda provider_type: True
    project.create_provider = lambda *args: Pretend()
    return cli.main(["serve", "--project", str(folder), *options])


if __name__ == "__main__":
    sys.exit(main())

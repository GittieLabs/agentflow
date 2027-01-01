"""An example project, and a pretend model to run it with."""
from __future__ import annotations

import asyncio

from agentflow.types import AgentResponse, ToolCall

SECRET = "sk-very-secret-value"

FILES = {
    "agentflow.yaml": "name: Helper\nprovider: google\nmodel: gemini-x\n",
    "tools/work.py": '''
from agentflow import NodeOutput, handler, tool

SENT = []

@tool
def search(query: str) -> str:
    """Search."""
    return f"found {query}"

@tool(needs_approval=True)
def send(to: str) -> str:
    """Send."""
    SENT.append(to)
    return "sent"

@handler
def split(message, prior_outputs):
    return NodeOutput(node_id="split", agent_id="", text=message,
                      artifacts={"items": message.split(",")})

@handler
def broken(message, prior_outputs):
    raise RuntimeError("it broke")
''',
    "context/agents/writer.prompt.md":
        "---\nname: writer\ntools: [search]\ncontext_files: [shared/style.context.md]\n---\n"
        "WRITER on {{date}} about {{topic}}.",
    "context/agents/checker.prompt.md":
        "---\nname: checker\ncontext_files: [shared/when.context.md]\n---\nCHECKER",
    "context/agents/sender.prompt.md": "---\nname: sender\ntools: [send, search]\n---\nSENDER",
    "context/shared/style.context.md": "STYLE {{topic}} {{date}}",
    "context/shared/blog.context.md": "BLOG RULES",
    "context/shared/formal.context.md": "FORMAL RULES",
    "context/shared/when.context.md": "---\ntype: profile\nconditionalIncludes:\n"
        "  - {if: \"'blog' in message\", include: shared/blog.context.md}\n"
        "  - {if: \"tone == 'formal'\", include: shared/formal.context.md}\n---\n",
}


def workflow(name, *nodes):
    return {f"context/workflows/{name}.workflow.md":
            f"---\nname: {name}\nnodes:\n" + "".join(f"  - {{{n}}}\n" for n in nodes) + "---\n"}


REPORT = workflow(
    "report", "id: draft, agent: writer, next: check",
    "id: check, agent: checker, inputs: {message: draft.text}",
)


class FakeModel:
    """Answers with ``reply(system, message, round)``, and remembers what it was sent."""

    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    async def chat(self, messages, system="", tools=None, **options):
        asked = next(m.content for m in messages if m.role.value == "user")
        rounds = sum(m.role.value == "assistant" for m in messages)
        self.calls.append({"system": system, "message": asked, "messages": messages,
                           "tools": [t["name"] for t in tools or []]})
        answer = self.reply(system, asked, rounds)
        if asyncio.iscoroutine(answer):
            answer = await answer
        if isinstance(answer, ToolCall):
            answer = AgentResponse(text="", tool_calls=[answer], stop_reason="tool_use")
        elif isinstance(answer, str):
            answer = AgentResponse(text=answer, stop_reason="end_turn")
        answer.usage = {"input_tokens": 10, "output_tokens": 2, "thinking_tokens": 1}
        return answer

    def sent_to(self, name):
        return [call for call in self.calls if call["system"].startswith(name)]


def plainly(system, message, rounds):
    return f"{system.split()[0].lower()}({message})"

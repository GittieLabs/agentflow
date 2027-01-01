"""Stand-ins for the provider packages, and the requests that AgentFlow makes of them.

    python tests/pretend_clients.py > tests/data/requests-0.21.0.json

was run with the published 0.21.0. It needs no provider package, and no network.
"""
from __future__ import annotations

import asyncio
import importlib
import json
import sys
from types import SimpleNamespace as NS
from typing import Any

from agentflow.types import Message, Role, ToolCall, ToolResult

ADAPTERS = {
    "anthropic": ("anthropic", "AnthropicProvider"),
    "openai_compat": ("openai_compat", "OpenAICompatProvider"),
    "openai_responses": ("openai_responses", "OpenAIResponsesProvider"),
    "google_genai": ("google_genai", "GoogleGenAIProvider"),
}
TOOLS = [{"name": "look", "description": "Look.", "input_schema": {
    "type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]}}]
ASKED = [Message(role=Role.USER, content="Hi")]
WITH_A_RESULT = [
    *ASKED,
    Message(role=Role.ASSISTANT, content="Looking.", tool_calls=[ToolCall("c1", "look", {"q": "x"})]),
    Message(role=Role.TOOL_RESULT, content="", tool_results=[ToolResult("c1", "found", name="look")]),
]


class Refused(Exception):
    """An error with a status, as each package has in its own way."""

    def __init__(self, message: str, status: int = 400, param: str | None = None) -> None:
        super().__init__(message)
        self.status_code = self.code_of_status = status
        self.param = param
        self.code: Any = None
        self.body = {"error": {"message": message}}


class BadRequest(Refused):
    """A 400, which the adapters for Claude and OpenAI catch by its class."""


def answers(name: str, text: str = "Hello", *, ended: str | None = None, blocked: bool = False) -> Any:
    """Return an answer in a provider's own form. ``ended`` is its own word for why it stopped."""
    if name == "anthropic":
        return NS(content=[NS(type="text", text=text, model_dump=lambda **_: {})],
                  stop_reason=ended or "end_turn", usage=NS(input_tokens=1, output_tokens=2))
    if name == "openai_compat":
        refusal = text if ended == "refusal" else None
        message = NS(content=None if refusal else text, tool_calls=None, refusal=refusal)
        finish = "stop" if ended in (None, "refusal") else ended
        return NS(choices=[NS(message=message, finish_reason=finish)],
                  usage=NS(prompt_tokens=1, completion_tokens=2))
    if name == "openai_responses":
        part = NS(type="refusal", refusal=text) if ended == "refusal" else NS(
            type="output_text", text=text)
        reason = NS(reason=ended) if ended not in (None, "refusal") else None
        return NS(output=[NS(type="message", content=[part], model_dump=lambda **_: {})], error=None,
                  status="incomplete" if reason else "completed", incomplete_details=reason,
                  usage=NS(input_tokens=1, output_tokens=2))
    if blocked:
        return NS(candidates=[], prompt_feedback=NS(block_reason=NS(name="SAFETY")), usage_metadata=None)
    part = NS(text=text, function_call=None, thought=False)
    content = NS(parts=[part], model_dump=lambda **_: {})
    return NS(candidates=[NS(content=content, finish_reason=NS(name=ended or "STOP"))],
              prompt_feedback=None, usage_metadata=None)


def pretend(name: str, reply: Any = None, *, old: bool = False, **options: Any) -> tuple[Any, list[dict]]:
    """Return an adapter whose requests are kept in a list, and answered by ``reply``.

    Args:
        reply: Given the request. It returns an answer, or raises.
        old: Whether the package is from before it knew about forms.
    """
    module_name, class_name = ADAPTERS[name]
    module = importlib.import_module(f"agentflow.providers.{module_name}")
    sent: list[dict] = []

    async def respond(request: dict) -> Any:
        sent.append(json.loads(json.dumps(request, default=vars)))
        found = reply(sent[-1]) if reply else None
        return found or answers(name)

    async def create(**request: Any) -> Any:
        return await respond(request)

    async def old_create(*, model: Any, messages: Any = None, input: Any = None, max_tokens: Any = None,
                         system: Any = None, tools: Any = None, temperature: Any = None,
                         max_output_tokens: Any = None, instructions: Any = None, store: Any = None,
                         include: Any = None) -> Any:
        given = dict(locals())
        return await respond({key: value for key, value in given.items() if value is not None})

    made = old_create if old else create

    class Config(NS):
        model_fields = dict.fromkeys(
            ["tools"] if old else ["tools", "response_mime_type", "response_json_schema"])

    client = NS(
        messages=NS(create=made), responses=NS(create=made), chat=NS(completions=NS(create=made)),
        aio=NS(models=NS(generate_content=create)),
    )
    before = {key: getattr(module, key) for key in ("anthropic", "openai", "genai", "genai_types")
              if hasattr(module, key)}
    package = NS(BadRequestError=BadRequest, AsyncAnthropic=lambda **_: client,
                 AsyncOpenAI=lambda **_: client, Client=lambda **_: client)
    make = lambda **fields: NS(**fields)  # noqa: E731
    types = NS(GenerateContentConfig=Config, Tool=make, FunctionDeclaration=make)
    for key in before:
        setattr(module, key, types if key == "genai_types" else package)
    provider = getattr(module, class_name)(api_key="k", model="m", **options)
    provider.put_back = lambda: [setattr(module, key, value) for key, value in before.items()]
    return provider, sent


def _no_temperature(name: str):
    def reply(request: dict) -> None:
        if "temperature" in request:
            raise BadRequest("Unsupported parameter: temperature is deprecated", param="temperature")
    return reply


PARAMS = {
    "anthropic": {"output_config": {"effort": "high"}},
    "openai_compat": {"reasoning_effort": "high"},
    "openai_responses": {"text": {"verbosity": "low"}},
    "google_genai": {"top_k": 3},
}


async def requests_made() -> dict[str, list[dict]]:
    """Every kind of request that an agent without named results can make."""
    made = {}
    for name in ADAPTERS:
        cases: list[tuple[Any, dict]] = [
            (None, {"messages": ASKED}),
            (None, {"messages": ASKED, "system": "Be brief.", "tools": TOOLS}),
            (None, {"messages": WITH_A_RESULT, "tools": TOOLS, "max_tokens": 9, "temperature": 0.1}),
            (None, {"messages": ASKED, "params": PARAMS[name]}),
        ]
        if name != "google_genai":
            cases.append((_no_temperature(name), {"messages": ASKED}))
        made[name] = []
        for reply, options in cases:
            provider, sent = pretend(name, reply)
            try:
                await provider.chat(**options)
            finally:
                provider.put_back()
            made[name].append(sent)
    return made


if __name__ == "__main__":
    json.dump(asyncio.run(requests_made()), sys.stdout, indent=1)

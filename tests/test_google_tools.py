"""What each provider is sent for a tool from a server."""
from __future__ import annotations

import pytest

from agentflow.tools.mcp_server import ServerInputs
from tests.pretend_clients import ADAPTERS, ASKED, TOOLS, pretend

INPUTS = {
    "$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object",
    "properties": {"year": {"type": ["string", "null"]}, "book": {"$ref": "#/$defs/Book"}},
    "$defs": {"Book": {"type": "object"}},
}
FROM_SERVER = [{"name": "find", "description": "Find.", "input_schema": ServerInputs(INPUTS)}]


async def sent_for(name, tools):
    provider, sent = pretend(name)
    try:
        await provider.chat(messages=ASKED, tools=tools)
    finally:
        provider.put_back()
    tool = sent[0]["config"]["tools"][0]["function_declarations"] if name == "google_genai" else sent[0]["tools"]
    return [each.get("function", each) for each in tool]


@pytest.mark.parametrize("name", list(ADAPTERS))
async def test_inputs_are_sent_as_the_server_wrote_them(name):
    tool, = await sent_for(name, FROM_SERVER)
    where = {"anthropic": "input_schema", "google_genai": "parameters_json_schema"}.get(name, "parameters")
    assert tool[where] == INPUTS
    assert set(tool) <= {"name", "description", "type", "strict", where}


async def test_others_are_sent_to_gemini_as_before():
    first, second = await sent_for("google_genai", [*TOOLS, *FROM_SERVER])
    assert first["parameters"] == TOOLS[0]["input_schema"] and "parameters_json_schema" not in first
    assert "parameters" not in second


async def test_geminis_package_accepts_it():
    types = pytest.importorskip("google.genai.types")
    from agentflow.providers.google_genai import GoogleGenAIProvider
    tools = GoogleGenAIProvider._to_api_tools(None, FROM_SERVER)
    made = types.GenerateContentConfig(tools=[tools]).tools[0].function_declarations[0]
    assert made.parameters_json_schema == INPUTS

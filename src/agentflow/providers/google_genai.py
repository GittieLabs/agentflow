"""
Google Gemini LLM provider.

Wraps the google-genai SDK to implement the LLMProvider protocol.
Handles translation between agentflow types and Gemini's contents/parts format.

Gemini differences from Anthropic/OpenAI:
- Uses "model" role instead of "assistant"
- Content is structured as parts: [{text: "..."}, {functionCall: ...}]
- Tool definitions use "function_declarations" instead of tool schemas
- System instruction is a separate config parameter, not a message
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

from agentflow.providers._form import REFUSED, RefusedForms, beside
from agentflow.providers._params import merge_params
from agentflow.providers._replay import dump, make_replay, saved_content, thinking_metadata
from agentflow.tools.mcp_server import ServerInputs
from agentflow.types import AgentResponse, Message, Role, ToolCall

logger = logging.getLogger("agentflow.providers.google_genai")

_FORM = "response_json_schema"
_REFUSALS = ("SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII")

try:
    from google import genai
    from google.genai import types as genai_types
except ImportError:
    genai = None  # type: ignore[assignment]
    genai_types = None  # type: ignore[assignment]


class GoogleGenAIProvider:
    """
    LLMProvider implementation for Google Gemini models.

    Uses the google-genai SDK's async interface.
    """

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-flash-latest",
    ) -> None:
        if genai is None:
            raise ImportError("Install google-genai: pip install 'gittielabs-agentflow[google]'")

        self._client = genai.Client(api_key=api_key)
        self._model = model
        self._refused_forms = RefusedForms()

    async def chat(
        self,
        messages: list[Message],
        system: str = "",
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.7,
        params: dict[str, Any] | None = None,
        answer_form: dict[str, Any] | None = None,
    ) -> AgentResponse:
        """Send messages to Gemini and return an AgentResponse.

        `params` is forwarded verbatim into `GenerateContentConfig`, which is
        how thinking level reaches Gemini -- e.g.
        `params={"thinking_config": {"thinking_level": "high"}}` -- rather
        than by decorating the model name, which 0.11.0 removed.
        """
        contents = self._to_api_contents(messages)

        current_model = self._model

        config_kwargs: dict[str, Any] = {
            "max_output_tokens": max_tokens,
            "temperature": temperature,
        }
        # Thinking level and anything else vendor-specific arrives through
        # `params` and lands inside GenerateContentConfig, where Gemini's own
        # SDK expects it.
        merge_params(config_kwargs, params, provider="google_genai")
        if system:
            config_kwargs["system_instruction"] = system

        given_tools = {"tools": [self._to_api_tools(tools)]} if tools else {}

        form: dict[str, Any] = {}
        if answer_form:
            form = beside(
                config_kwargs, {"response_mime_type": "application/json", _FORM: answer_form},
                provider="google_genai", also=("response_schema",),
            )
            known = getattr(genai_types.GenerateContentConfig, "model_fields", {})
            if self._refused_forms.has(answer_form, tools) or _FORM not in known:
                form = {}

        def send(form: dict[str, Any]) -> Any:
            return self._client.aio.models.generate_content(
                model=current_model, contents=contents,
                config=genai_types.GenerateContentConfig(**config_kwargs, **given_tools, **form),
            )

        try:
            response = await send(form)
        except Exception as exc:
            # Models before Gemini 3 can't have a form and tools in one request
            if not form or not answer_form or getattr(exc, "code", None) != 400:
                raise
            response = await send({})
            self._refused_forms.add(answer_form, tools)
        return self._from_api_response(response)

    def _to_api_contents(self, messages: list[Message]) -> list[dict[str, Any]]:
        """Convert agentflow Messages to Gemini contents format."""
        contents: list[dict[str, Any]] = []
        names = {tc.id: tc.name for msg in messages for tc in msg.tool_calls}
        gemini_ids: set[str] = set()  # Call IDs Gemini wrote and expects back

        for msg in messages:
            if msg.role == Role.SYSTEM:
                continue  # System is passed via config

            if msg.role == Role.TOOL_RESULT:
                # Gemini expects function responses as user-role parts
                parts = []
                for tr in msg.tool_results:
                    call_id = tr.tool_call_id
                    function_response: dict[str, Any] = {
                        "name": tr.name or names.get(call_id, call_id),
                        "response": {"result": tr.content},
                    }
                    if call_id in gemini_ids:
                        function_response["id"] = call_id
                    parts.append({"function_response": function_response})
                contents.append({"role": "user", "parts": parts})

            elif msg.role == Role.ASSISTANT:
                # For Gemini thinking models, preserve the raw candidate content
                # to keep thought_signature intact. Without this, the API returns
                # 400 INVALID_ARGUMENT on subsequent turns.
                metadata = msg.metadata or {}
                saved = saved_content(msg, "google_genai", self._model)
                raw_response = metadata.get("_raw_response")
                if saved is not None:
                    contents.append(saved)
                    for part in saved.get("parts", []):
                        call = part.get("functionCall") or part.get("function_call") or {}
                        if call.get("id"):
                            gemini_ids.add(call["id"])
                elif (
                    # Written by another provider or model: rebuild it below
                    metadata.get("replay") is None
                    and raw_response is not None
                    and hasattr(raw_response, "candidates")
                    and raw_response.candidates
                    and raw_response.candidates[0].content
                ):
                    contents.append(raw_response.candidates[0].content)
                else:
                    # Fallback: reconstruct (works for non-thinking models)
                    parts: list[dict[str, Any]] = []
                    if msg.content:
                        parts.append({"text": msg.content})
                    for tc in msg.tool_calls:
                        parts.append({
                            "function_call": {
                                "name": tc.name,
                                "args": tc.input,
                            }
                        })
                    contents.append({"role": "model", "parts": parts})

            elif msg.role == Role.USER:
                contents.append({
                    "role": "user",
                    "parts": [{"text": msg.content}],
                })

        return contents

    def _to_api_tools(self, tools: list[dict[str, Any]]) -> dict[str, Any]:
        """Convert agentflow tool definitions to Gemini function_declarations."""
        declarations = []
        for tool in tools:
            decl: dict[str, Any] = {
                "name": tool["name"],
                "description": tool.get("description", ""),
            }
            schema = tool.get("input_schema", {})
            if isinstance(schema, ServerInputs):  # These use more than "parameters" accepts
                decl["parameters_json_schema"] = dict(schema)
            elif schema:
                decl["parameters"] = schema
            declarations.append(decl)

        return {"function_declarations": declarations}

    def _from_api_response(self, response: Any) -> AgentResponse:
        """Convert Gemini response to AgentResponse.

        Separates thinking parts (part.thought == True) from response parts
        so callers can surface reasoning independently (e.g. as trace events).
        Thinking text is stored in AgentResponse metadata["thinking"].
        """
        text_parts: list[str] = []
        thinking_parts: list[str] = []
        tool_calls: list[ToolCall] = []

        truncated = False
        blocked = getattr(getattr(response, "prompt_feedback", None), "block_reason", None)
        refused = not response.candidates and blocked is not None
        replay = None

        # Gemini response has candidates[0].content.parts
        if response.candidates:
            candidate = response.candidates[0]
            finish_reason = getattr(candidate, "finish_reason", None)
            truncated = getattr(finish_reason, "name", finish_reason) == "MAX_TOKENS"
            refused = getattr(finish_reason, "name", finish_reason) in _REFUSALS
            if candidate.content and candidate.content.parts:
                replay = make_replay("google_genai", self._model, dump(candidate.content))
                for part in candidate.content.parts:
                    # Thinking models emit thought parts with part.thought == True
                    is_thought = getattr(part, "thought", False)
                    if is_thought:
                        if hasattr(part, "text") and part.text:
                            thinking_parts.append(part.text)
                    elif hasattr(part, "text") and part.text:
                        text_parts.append(part.text)
                    elif hasattr(part, "function_call") and part.function_call:
                        fc = part.function_call
                        args = dict(fc.args) if fc.args else {}
                        call_id = getattr(fc, "id", None)
                        tool_calls.append(ToolCall(
                            # Not every model gives an ID. The tool's name won't do:
                            # it repeats, and other providers need unique IDs.
                            id=call_id if isinstance(call_id, str) and call_id
                            else f"call_{uuid.uuid4().hex}",
                            name=fc.name,
                            input=args,
                        ))

        if truncated:
            stop_reason = "max_tokens"
        else:
            stop_reason = "tool_use" if tool_calls else "end_turn"

        metadata = thinking_metadata("".join(thinking_parts))
        if refused:
            metadata["ended"] = REFUSED

        usage = {}
        if hasattr(response, "usage_metadata") and response.usage_metadata:
            um = response.usage_metadata
            usage = {
                "input_tokens": getattr(um, "prompt_token_count", 0),
                "output_tokens": getattr(um, "candidates_token_count", 0),
                "thinking_tokens": getattr(um, "thoughts_token_count", 0),
            }

        return AgentResponse(
            text="".join(text_parts),
            tool_calls=tool_calls,
            stop_reason=stop_reason,
            usage=usage,
            raw=response,
            metadata=metadata,
            replay=replay,
        )

"""
OpenAI Responses API provider.

For OpenAI models that can't call functions through Chat Completions. Use
OpenAICompatProvider for Ollama, Groq and other compatible servers.

The conversation stays with the caller: requests ask OpenAI not to store it,
and to return reasoning in encrypted form so it can be sent back.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from agentflow.providers._form import REFUSED, RefusedForms, beside, json_schema, takes
from agentflow.providers._openai import TemperatureSupport, parse_arguments
from agentflow.providers._params import merge_params
from agentflow.providers._replay import dump_all, make_replay, saved_content, thinking_metadata
from agentflow.types import AgentResponse, Message, Role, ToolCall

logger = logging.getLogger("agentflow.providers.openai_responses")

try:
    import openai
except ImportError:
    openai = None  # type: ignore[assignment]

_PROVIDER = "openai_responses"
_ENCRYPTED_REASONING = "reasoning.encrypted_content"


class OpenAIResponsesProvider:
    """LLMProvider implementation for OpenAI's Responses API."""

    def __init__(self, api_key: str, model: str, base_url: str | None = None) -> None:
        if openai is None:
            raise ImportError("Install openai: pip install 'gittielabs-agentflow[openai]'")
        self._model = model
        self._client = openai.AsyncOpenAI(api_key=api_key, base_url=base_url)
        self._temperature = TemperatureSupport(model, logger)
        self._encrypts_reasoning = True  # Until the model says otherwise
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
        """Send messages and return an AgentResponse.

        `params` is forwarded verbatim to `responses.create`, for example
        `params={"reasoning": {"effort": "high"}}`. Set `store` to True to
        let OpenAI keep the conversation, which it otherwise doesn't.
        """
        params = params or {}
        kwargs: dict[str, Any] = {
            "model": self._model,
            "input": self._to_api_input(messages),
            "max_output_tokens": max_tokens,
        }
        if system:
            kwargs["instructions"] = system
        if tools:
            kwargs["tools"] = self._to_api_tools(tools)

        effort = (params.get("reasoning") or {}).get("effort")
        if self._temperature.accepts(effort):
            kwargs["temperature"] = temperature

        merge_params(kwargs, params, provider=_PROVIDER)
        kwargs.setdefault("store", False)
        include = list(kwargs.get("include") or [])
        if (
            self._encrypts_reasoning
            and not kwargs["store"]
            and _ENCRYPTED_REASONING not in include
        ):
            kwargs["include"] = [*include, _ENCRYPTED_REASONING]

        form: dict[str, Any] = {}
        if answer_form:
            schema = {"format": {"type": "json_schema", **json_schema(answer_form)}}
            form = beside(kwargs, {"text": schema}, provider=_PROVIDER)
            if self._refused_forms.has(answer_form, tools) or not takes(
                self._client.responses.create, "text"
            ):
                form = {}

        form_refused = False
        while True:
            try:
                response = await self._client.responses.create(**{**kwargs, **form})
            except openai.BadRequestError as exc:
                # Each of these removes something, so the loop ends
                if (
                    self._temperature.drop_if_rejected(kwargs, exc, effort)
                    or self._drop_encrypted_reasoning(kwargs, exc)
                ):
                    continue
                if not form:
                    raise
                form, form_refused = {}, True
            except Exception as exc:
                # Servers that only copy OpenAI's interface can say 422 instead
                if not form or getattr(exc, "status_code", None) != 422:
                    raise
                form, form_refused = {}, True
            else:
                if form_refused and answer_form:
                    self._refused_forms.add(answer_form, tools)
                return self._from_api_response(response)

    def _drop_encrypted_reasoning(self, kwargs: dict[str, Any], exc: Any) -> bool:
        """Stop asking for encrypted reasoning if the model doesn't support it."""
        include = kwargs.get("include") or []
        if (
            _ENCRYPTED_REASONING not in include
            or "encrypted content is not supported" not in str(exc).lower()
        ):
            return False
        self._encrypts_reasoning = False
        kwargs["include"] = [item for item in include if item != _ENCRYPTED_REASONING]
        if not kwargs["include"]:
            del kwargs["include"]
        return True

    def _to_api_input(self, messages: list[Message]) -> list[dict[str, Any]]:
        """Convert agentflow Messages to Responses API input items."""
        items: list[dict[str, Any]] = []
        for msg in messages:
            if msg.role == Role.SYSTEM:
                continue  # Sent as instructions
            if msg.role == Role.TOOL_RESULT:
                items.extend(
                    {
                        "type": "function_call_output",
                        "call_id": tr.tool_call_id,
                        "output": tr.content,
                    }
                    for tr in msg.tool_results
                )
                continue
            saved = saved_content(msg, _PROVIDER, self._model)
            if saved is not None:
                items.extend(saved)
                continue
            if msg.content:
                items.append({"role": msg.role.value, "content": msg.content})
            items.extend(
                {
                    "type": "function_call",
                    "call_id": tc.id,
                    "name": tc.name,
                    "arguments": json.dumps(tc.input),
                }
                for tc in msg.tool_calls
            )
        return items

    def _to_api_tools(self, tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Convert tool definitions. Non-strict, so any JSON schema is accepted."""
        return [
            {
                "type": "function",
                "name": tool["name"],
                "description": tool.get("description", ""),
                "parameters": tool.get("input_schema") or {"type": "object", "properties": {}},
                "strict": False,
            }
            for tool in tools
        ]

    def _from_api_response(self, response: Any) -> AgentResponse:
        """Convert a Responses API response to AgentResponse."""
        if response.status == "failed":
            detail = response.error.message if response.error else "unknown error"
            raise RuntimeError(f"OpenAI response failed: {detail}")

        text_parts: list[str] = []
        thinking_parts: list[str] = []
        refusals: list[str] = []
        tool_calls: list[ToolCall] = []
        for item in response.output:
            if item.type == "message":
                for part in item.content:
                    if part.type == "output_text":
                        text_parts.append(part.text)
                    elif part.type == "refusal":
                        refusals.append(part.refusal)
            elif item.type == "reasoning":
                thinking_parts.extend(part.text for part in item.summary or [])
            elif item.type == "function_call":
                arguments, error = parse_arguments(item.arguments)
                if item.status == "incomplete":
                    error = "Invalid tool arguments: the call was cut off"
                tool_calls.append(
                    ToolCall(id=item.call_id, name=item.name, input=arguments, error=error)
                )

        metadata = thinking_metadata("\n\n".join(thinking_parts))
        if refusals:
            metadata["ended"] = REFUSED
        if response.status == "incomplete":
            details = response.incomplete_details
            filtered = details is not None and details.reason == "content_filter"
            stop_reason = "end_turn" if filtered else "max_tokens"
            if filtered:
                metadata["ended"] = REFUSED
        else:
            stop_reason = "tool_use" if tool_calls else "end_turn"

        usage: dict[str, int] = {}
        if response.usage:
            usage = {
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens,
            }

        return AgentResponse(
            text="".join(text_parts) or "".join(refusals),
            tool_calls=tool_calls,
            stop_reason=stop_reason,
            usage=usage,
            raw=response,
            metadata=metadata,
            replay=make_replay(_PROVIDER, self._model, dump_all(response.output)),
        )

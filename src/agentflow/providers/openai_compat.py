"""
OpenAI-compatible LLM provider.

Works with any API that implements the OpenAI /chat/completions format:
- OpenAI (GPT-4o, etc.)
- Perplexity Sonar
- Groq
- Together AI
- Ollama
- Any local model with OpenAI-compatible API

Uses the official openai SDK when available, falls back to httpx.
"""
from __future__ import annotations

import logging
from typing import Any

from agentflow.providers._params import merge_params
from agentflow.types import AgentResponse, Message, Role, ToolCall

logger = logging.getLogger("agentflow.providers.openai_compat")

try:
    import openai
except ImportError:
    openai = None  # type: ignore[assignment]


class OpenAICompatProvider:
    """
    LLMProvider for any OpenAI-compatible API.

    Uses the openai SDK if installed, which handles retries,
    streaming, and connection pooling.
    """

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4o",
        base_url: str | None = None,
    ) -> None:
        if openai is None:
            raise ImportError("Install openai: pip install 'gittielabs-agentflow[openai]'")

        self._model = model
        self._client = openai.AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
        )
        # What the API has rejected so far, so an agent making many calls
        # does not repeat a failed request each time. Temperature is tracked
        # per reasoning effort because some models accept it only at "none".
        self._use_max_completion_tokens = False
        self._no_temperature_efforts: set[str] = set()

    async def chat(
        self,
        messages: list[Message],
        system: str = "",
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.7,
        params: dict[str, Any] | None = None,
    ) -> AgentResponse:
        """Send messages and return an AgentResponse.

        `params` is forwarded verbatim to `chat.completions.create`, which is
        how reasoning effort reaches OpenAI -- e.g.
        `params={"reasoning_effort": "high"}`. Note this provider serves any
        OpenAI-compatible server, and a local Ollama or a Perplexity endpoint
        need not honour an OpenAI-specific parameter; a silently ignored
        parameter is the caller's business, per the module docstring in
        `_params`.

        OpenAI's reasoning models reject `max_tokens`, and often
        `temperature`. When the API says so, the request is retried with
        `max_completion_tokens`, or without `temperature`.
        """
        api_messages = self._to_api_messages(messages, system)

        kwargs: dict[str, Any] = {
            "model": self._model,
            "messages": api_messages,
        }
        effort = str((params or {}).get("reasoning_effort"))
        if effort not in self._no_temperature_efforts:
            kwargs["temperature"] = temperature
        if self._use_max_completion_tokens:
            token_key = "max_completion_tokens"
        else:
            token_key = "max_tokens"
        # A caller may set max_completion_tokens through params instead.
        if "max_completion_tokens" not in (params or {}):
            kwargs[token_key] = max_tokens

        if tools:
            kwargs["tools"] = self._to_api_tools(tools)

        merge_params(kwargs, params, provider="openai_compat")

        while True:
            try:
                response = await self._client.chat.completions.create(**kwargs)
                break
            except openai.BadRequestError as exc:
                # Each fix removes the rejected key, so this ends after at
                # most one retry per key.
                if not self._drop_rejected_param(kwargs, exc, effort):
                    raise
        return self._from_api_response(response)

    def _drop_rejected_param(self, kwargs: dict[str, Any], exc: Any, effort: str) -> bool:
        """Adjust `kwargs` for a parameter this model does not support.

        Decided from the API's error rather than a list of model names, which
        would need updating for every release. Returns False for any other
        error, including an out-of-range value the caller should hear about.
        """
        if exc.code not in ("unsupported_parameter", "unsupported_value"):
            return False
        if exc.param == "max_tokens" and "max_tokens" in kwargs:
            kwargs["max_completion_tokens"] = kwargs.pop("max_tokens")
            self._use_max_completion_tokens = True
            return True
        if exc.param == "temperature" and "temperature" in kwargs:
            dropped = kwargs.pop("temperature")
            self._no_temperature_efforts.add(effort)
            logger.warning(
                "%s does not support temperature=%s; using the model's default", self._model, dropped
            )
            return True
        return False

    def _to_api_messages(self, messages: list[Message], system: str) -> list[dict[str, Any]]:
        """Convert agentflow Messages to OpenAI format."""
        api_msgs: list[dict[str, Any]] = []

        if system:
            api_msgs.append({"role": "system", "content": system})

        for msg in messages:
            if msg.role == Role.SYSTEM:
                continue

            if msg.role == Role.TOOL_RESULT:
                for tr in msg.tool_results:
                    api_msgs.append({
                        "role": "tool",
                        "tool_call_id": tr.tool_call_id,
                        "content": tr.content,
                    })
            elif msg.tool_calls:
                # Assistant message with tool calls
                tool_calls = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": _json_dumps(tc.input),
                        },
                    }
                    for tc in msg.tool_calls
                ]
                api_msgs.append({
                    "role": "assistant",
                    "content": msg.content or None,
                    "tool_calls": tool_calls,
                })
            else:
                api_msgs.append({
                    "role": msg.role.value,
                    "content": msg.content,
                })

        return api_msgs

    def _to_api_tools(self, tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Convert agentflow tool definitions to OpenAI function-calling format."""
        api_tools = []
        for tool in tools:
            api_tools.append({
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": tool.get("description", ""),
                    "parameters": tool.get("input_schema", {}),
                },
            })
        return api_tools

    def _from_api_response(self, response: Any) -> AgentResponse:
        """Convert OpenAI response to AgentResponse."""
        choice = response.choices[0]
        msg = choice.message

        tool_calls: list[ToolCall] = []
        if msg.tool_calls:
            for tc in msg.tool_calls:
                arguments, error = _parse_arguments(tc.function.arguments)
                tool_calls.append(ToolCall(
                    id=tc.id,
                    name=tc.function.name,
                    input=arguments,
                    error=error,
                ))

        # Some compatible servers return tool calls labelled "stop", so the
        # calls themselves decide -- unless the response was cut off or
        # filtered, when they may be incomplete.
        if choice.finish_reason == "length":
            stop_reason = "max_tokens"
        elif tool_calls and choice.finish_reason != "content_filter":
            stop_reason = "tool_use"
        else:
            stop_reason = "end_turn"

        usage = {}
        if response.usage:
            usage = {
                "input_tokens": response.usage.prompt_tokens,
                "output_tokens": response.usage.completion_tokens,
            }

        return AgentResponse(
            text=msg.content or "",
            tool_calls=tool_calls,
            stop_reason=stop_reason,
            usage=usage,
            raw=response,
        )


def _json_dumps(obj: Any) -> str:
    import json
    return json.dumps(obj)


def _parse_arguments(raw: str | None) -> tuple[dict[str, Any], str | None]:
    """Parse tool-call arguments into (input, error).

    Empty or null arguments are a valid call to a tool that takes none.
    """
    import json

    if not raw:
        return {}, None
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        return {}, f"Invalid tool arguments, expected a JSON object: {exc}"
    if value is None:
        return {}, None
    if not isinstance(value, dict):
        return {}, f"Invalid tool arguments, expected a JSON object, got {type(value).__name__}"
    return value, None

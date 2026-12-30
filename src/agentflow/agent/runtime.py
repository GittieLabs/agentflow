"""
Agent executor — the core execution unit.

Loads agent config, assembles context, calls the LLM, handles tool-use loops,
and returns structured output. This replaces the per-agent execution logic
that was previously hardcoded in OpenClaw's runtime.py.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from agentflow.agent.context import ContextAssembler
from agentflow.config.schemas import AgentConfig
from agentflow.events import (
    ERROR,
    LLM_CALL_COMPLETED,
    LLM_CALL_STARTED,
    LOOP_LIMIT_REACHED,
    TOOL_CALLED,
    TOOL_RESULT,
    EventBus,
)
from agentflow.protocols import LLMProvider, ToolDispatcher
from agentflow.tools.http_dispatcher import last_raw_tool_result
from agentflow.types import AgentResponse, Message, NodeOutput, Role, ToolResult

logger = logging.getLogger("agentflow.agent")

_now = time.monotonic

_FINAL_REQUEST = (
    "You have reached the limit for this run. Do not call any more tools. Answer now using the "
    "results so far, and say what is incomplete."
)


@dataclass
class _Run:
    """State for one run, shared by its model calls."""

    system: str
    tool_defs: list[dict[str, Any]] | None
    node_id: str | None
    session_id: str | None
    started: float = field(default_factory=lambda: _now())
    calls: int = 0
    usage: dict[str, Any] = field(default_factory=dict)  # Last call
    total_usage: dict[str, int] = field(default_factory=lambda: {
        "input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0,
    })
    warned_no_usage: bool = False


class AgentExecutor:
    """
    Executes a single agent: assembles context, calls LLM, handles tool loops.

    This is the per-node execution unit used both for standalone agent calls
    and as part of workflow DAG execution.
    """

    def __init__(
        self,
        config: AgentConfig,
        prompt_body: str,
        llm: LLMProvider,
        tools: ToolDispatcher | None = None,
        context_assembler: ContextAssembler | None = None,
        event_bus: EventBus | None = None,
    ):
        self._config = config
        self._prompt_body = prompt_body
        self._llm = llm
        self._tools = tools
        self._context = context_assembler
        self._events = event_bus

    @property
    def config(self) -> AgentConfig:
        return self._config

    async def run(
        self,
        message: str,
        session_id: str | None = None,
        node_id: str | None = None,
        history: list[Message] | None = None,
        variables: dict[str, Any] | None = None,
    ) -> NodeOutput:
        """
        Execute the agent with the given message.

        Args:
            message: User/input message to process
            session_id: Optional session ID for context loading
            node_id: Optional node ID when running as part of a workflow
            history: Optional conversation history to continue
            variables: Template variables for prompt rendering

        Returns:
            NodeOutput with the agent's response text and metadata
        """
        # Assemble system prompt
        if self._context:
            system = await self._context.assemble(
                config=self._config,
                prompt_body=self._prompt_body,
                variables=variables,
                session_id=session_id,
                query=message,
            )
        else:
            from agentflow.agent.prompt import PromptTemplate
            system = PromptTemplate(self._prompt_body).render(variables)

        # Build messages
        messages = list(history) if history else []
        messages.append(Message(role=Role.USER, content=message))

        # Get tool definitions, filtered by agent config if specified
        if self._tools:
            all_tool_defs = self._tools.list_tools()
            if self._config.tools:
                allowed = set(self._config.tools)
                tool_defs = [t for t in all_tool_defs if t["name"] in allowed]
            else:
                tool_defs = all_tool_defs
        else:
            tool_defs = None

        run = _Run(system, tool_defs, node_id, session_id)
        tool_calls_log: list[dict[str, Any]] = []
        while (limit := self._limit_reached(run)) is None:
            response = await self._call_llm(run, messages)

            if response.stop_reason == "tool_use" and response.tool_calls and self._tools:
                # Add assistant message with tool calls to history.
                # Store raw response so providers (e.g. Gemini thinking models)
                # can preserve thought_signature when replaying history.
                metadata: dict[str, Any] = {"_raw_response": response.raw}
                if response.replay is not None:
                    metadata["replay"] = response.replay
                messages.append(Message(
                    role=Role.ASSISTANT,
                    content=response.text,
                    tool_calls=response.tool_calls,
                    metadata=metadata,
                ))

                # Dispatch each tool call
                results: list[ToolResult] = []
                for tc in response.tool_calls:
                    if self._events:
                        await self._events.emit(TOOL_CALLED, {
                            "tool": tc.name,
                            "input": tc.input,
                            "round": run.calls - 1,
                        })

                    try:
                        if tc.error:
                            raise ValueError(tc.error)
                        result_str = await self._tools.dispatch(tc.name, tc.input)
                        is_error = False
                    except Exception as exc:
                        result_str = f"Tool error: {exc}"
                        is_error = True
                        if self._events:
                            await self._events.emit(ERROR, {
                                "tool": tc.name,
                                "error": str(exc),
                            })

                    results.append(ToolResult(
                        tool_call_id=tc.id,
                        content=result_str,
                        is_error=is_error,
                        name=tc.name,
                    ))
                    tool_calls_log.append({
                        "name": tc.name,
                        "input": tc.input,
                        "result": result_str,
                        "is_error": is_error,
                    })

                    if self._events:
                        raw = last_raw_tool_result.get()
                        last_raw_tool_result.set(None)
                        await self._events.emit(TOOL_RESULT, {
                            "tool": tc.name,
                            "input": tc.input,
                            "result": result_str,
                            "raw_result": raw,
                            "result_length": len(result_str),
                            "is_error": is_error,
                        })

                # Add tool results to history
                messages.append(Message(
                    role=Role.TOOL_RESULT,
                    content="",
                    tool_results=results,
                ))
                continue

            # No tool use — we're done
            return self._output(run, response.text, response.stop_reason, tool_calls_log)

        text = await self._final_answer(run, messages, limit, tool_calls_log)
        return self._output(run, text, limit, tool_calls_log)

    def _limit_reached(self, run: _Run) -> str | None:
        """Name the limit this run has reached, if any."""
        if run.calls >= self._config.max_tool_rounds:
            return "max_tool_rounds"
        if run.calls == 0:
            return None
        max_tokens = self._config.max_total_tokens
        if max_tokens is not None and sum(run.total_usage.values()) >= max_tokens:
            return "max_total_tokens"
        max_seconds = self._config.max_seconds
        if max_seconds is not None and _now() - run.started >= max_seconds:
            return "max_seconds"
        return None

    async def _final_answer(
        self,
        run: _Run,
        messages: list[Message],
        limit: str,
        tool_calls: list[dict[str, Any]],
    ) -> str:
        """Ask for an answer from the results so far, or fall back to the results.

        The system prompt and tools stay the same because some providers tie
        their saved reasoning to both. Any further tool calls are ignored.
        """
        logger.warning("Agent %s reached %s", self._config.name, limit)
        if self._events:
            await self._events.emit(LOOP_LIMIT_REACHED, {
                "agent": self._config.name,
                "node": run.node_id,
                "session_id": run.session_id,
                "limit": limit,
                "rounds": run.calls,
            })

        messages.append(Message(role=Role.USER, content=_FINAL_REQUEST))
        try:
            response = await self._call_llm(run, messages)
            if response.text.strip():
                return response.text
        except Exception as exc:
            logger.warning("Agent %s could not get a final answer", self._config.name, exc_info=True)
            if self._events:
                await self._events.emit(ERROR, {"agent": self._config.name, "error": str(exc)})
        results = [c["result"] for c in tool_calls if c["result"] and not c["is_error"]]
        return "\n\n".join(results) if results else "No results found."

    def _output(
        self, run: _Run, text: str, stop_reason: str, tool_calls: list[dict[str, Any]]
    ) -> NodeOutput:
        metadata: dict[str, Any] = {
            "usage": run.usage,
            "total_usage": run.total_usage,
            "rounds": run.calls,
            "tool_calls": tool_calls,
            "stop_reason": stop_reason,
        }
        if stop_reason == "max_tool_rounds":
            metadata["exhausted_rounds"] = True
        return NodeOutput(
            node_id=run.node_id or "default",
            agent_id=self._config.name,
            text=text,
            metadata=metadata,
        )

    async def _call_llm(self, run: _Run, messages: list[Message]) -> AgentResponse:
        """Make one model call, emitting its events and counting its tokens."""
        t0 = time.monotonic()
        if self._events:
            await self._events.emit(LLM_CALL_STARTED, {
                "agent": self._config.name,
                "model": self._config.model,
                "node": run.node_id,
                "session_id": run.session_id,
                "round": run.calls,
            })

        response = await self._llm.chat(
            messages=messages,
            system=run.system,
            tools=run.tool_defs,
            max_tokens=self._config.max_tokens,
            temperature=self._config.temperature,
            params=self._config.params or None,
        )

        elapsed_ms = int((time.monotonic() - t0) * 1000)
        if self._events:
            await self._events.emit(LLM_CALL_COMPLETED, {
                "agent": self._config.name,
                "model": self._config.model,
                "node": run.node_id,
                "session_id": run.session_id,
                "round": run.calls,
                "stop_reason": response.stop_reason,
                "input_tokens": response.usage.get("input_tokens", 0) if response.usage else 0,
                "output_tokens": response.usage.get("output_tokens", 0) if response.usage else 0,
                "elapsed_ms": elapsed_ms,
                "tool_calls": len(response.tool_calls),
            })

        # Emit thinking text as a trace event (Gemini thinking models only).
        # This is separated from response text in the provider's _from_api_response.
        # Checks the raw response directly since AgentResponse doesn't carry metadata yet.
        if self._events and hasattr(response, "raw") and response.raw:
            raw = response.raw
            if hasattr(raw, "candidates") and raw.candidates:
                candidate = raw.candidates[0]
                if candidate.content and candidate.content.parts:
                    thought_parts = [
                        getattr(p, "text", "") or ""
                        for p in candidate.content.parts
                        if getattr(p, "thought", False)
                    ]
                    if thought_parts:
                        await self._events.emit("thinking", {
                            "agent": self._config.name,
                            "round": run.calls,
                            "thinking": "".join(thought_parts)[:1000],  # cap for WS
                        })

        run.calls += 1
        run.usage = response.usage
        for key in run.total_usage:
            run.total_usage[key] += (response.usage or {}).get(key) or 0
        if self._config.max_total_tokens and not response.usage and not run.warned_no_usage:
            run.warned_no_usage = True
            logger.warning(
                "Agent %s: the provider reports no token usage, so max_total_tokens has no effect",
                self._config.name,
            )
        return response

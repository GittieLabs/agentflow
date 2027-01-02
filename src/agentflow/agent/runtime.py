"""
Agent executor — the core execution unit.

Loads agent config, assembles context, calls the LLM, handles tool-use loops,
and returns structured output. This replaces the per-agent execution logic
that was previously hardcoded in OpenClaw's runtime.py.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from agentflow.agent.context import ContextAssembler
from agentflow.agent.tool_runner import ToolApprover, ToolRunner
from agentflow.config.schemas import AgentConfig
from agentflow.events import (
    ERROR,
    LLM_CALL_COMPLETED,
    LLM_CALL_STARTED,
    LOOP_LIMIT_REACHED,
    EventBus,
)
from agentflow.protocols import LLMProvider, ToolDispatcher
from agentflow.providers._form import REFUSED, WRONG_FORM, accepts_form
from agentflow.providers._replay import CONTINUES_TURN
from agentflow.results import (
    NOT_IN_THE_FORM,
    ResultError,
    Results,
    form_of,
    read_answer,
    readable,
    words_for,
)
from agentflow.types import AgentResponse, Message, NodeOutput, Role

logger = logging.getLogger("agentflow.agent")

_now = time.monotonic

# Counted separately by providers, so they add up without overlapping
_USAGE_KEYS = (
    "input_tokens",
    "output_tokens",
    "thinking_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
)

_FINAL_REQUEST = (
    "You have reached the limit for this run. Do not call any more tools. Answer now using the "
    "results so far, and say what is incomplete."
)
_FINAL_REQUEST_IN_THE_FORM = (
    "You have reached the limit for this run. Do not call any more tools. Answer now in the form "
    "that was described, using the results so far."
)
_ANSWER_AGAIN = (
    "That answer can't be used. {} Answer again, with only the JSON object that was described. "
    "Do not call any tools."
)
_CUT_OFF = 'The answer was cut off. Raise "Longest reply", which is max_tokens in the file.'


@dataclass
class _Run:
    """State for one run, shared by its model calls."""

    system: str
    tool_defs: list[dict[str, Any]] | None
    node_id: str | None
    session_id: str | None
    started: float = field(default_factory=lambda: _now())
    waited: float = 0.0  # Seconds spent waiting for approvals
    calls: int = 0
    usage: dict[str, Any] = field(default_factory=dict)  # Last call
    total_usage: dict[str, int] = field(default_factory=lambda: {
        "input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0,
    })
    warned_no_usage: bool = False

    def add_wait(self, seconds: float) -> None:
        self.waited += seconds


def _assistant_message(response: AgentResponse) -> Message:
    # The raw response is kept for custom providers that read it; `replay` is
    # what the built-in ones use to send a turn back.
    metadata: dict[str, Any] = {"_raw_response": response.raw}
    if response.replay is not None:
        metadata["replay"] = response.replay
    return Message(
        role=Role.ASSISTANT,
        content=response.text,
        tool_calls=response.tool_calls,
        metadata=metadata,
    )


def _append_answer(messages: list[Message], answer: Message, stop_reason: str) -> None:
    """Add a run's final answer so the conversation can be continued.

    A cut-off turn, or one with calls that never ran, can't be sent back as it
    was: providers reject a tool call with no result. Only its text is kept.
    """
    if not (answer.content or "").strip():
        return
    if answer.tool_calls or stop_reason == "max_tokens":
        answer = Message(role=Role.ASSISTANT, content=answer.content)
    messages.append(answer)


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
        approve_tool: ToolApprover | None = None,
        read: Callable[[Results, str], dict[str, Any]] = read_answer,
    ):
        self._config = config
        self._prompt_body = prompt_body
        self._llm = llm
        self._tools = tools
        self._context = context_assembler
        self._events = event_bus
        self._read = read  # Turns an answer into named results
        self._runner = ToolRunner(tools, config, event_bus, approve_tool)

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
        tool_defs = self._runner.definitions()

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
        if self._config.returns:
            system = "\n\n".join(filter(None, [system, words_for(self._config.returns)]))

        # Build messages
        messages = list(history) if history else []
        messages.append(Message(role=Role.USER, content=message))

        run = _Run(system, tool_defs, node_id, session_id)
        tool_calls_log: list[dict[str, Any]] = []
        while (limit := self._limit_reached(run)) is None:
            response = await self._call_llm(run, messages)
            assistant = _assistant_message(response)

            if response.stop_reason == "tool_use" and response.tool_calls and self._tools:
                messages.append(assistant)
                results = await self._runner.run_all(
                    response.tool_calls, tool_defs, run.calls - 1, node_id, session_id,
                    on_waited=run.add_wait,
                )
                tool_calls_log.extend(
                    {
                        "name": call.name,
                        "input": call.input,
                        "result": result.content,
                        "is_error": result.is_error,
                    }
                    for call, result in zip(response.tool_calls, results)
                )

                # Add tool results to history
                messages.append(Message(
                    role=Role.TOOL_RESULT,
                    content="",
                    tool_results=results,
                ))
                continue

            # No tool use — we're done
            if self._config.returns:
                values = await self._named(run, messages, response)
                return self._output(
                    run, messages[-1].content, "end_turn", tool_calls_log, messages, values)
            _append_answer(messages, assistant, response.stop_reason)
            return self._output(run, response.text, response.stop_reason, tool_calls_log, messages)

        await self._say_limit(run, limit)
        if self._config.returns:
            # Sent but not kept, as in `_final_answer`
            request = Message(role=Role.USER, content=_FINAL_REQUEST_IN_THE_FORM,
                              metadata={CONTINUES_TURN: True})
            asked = [*messages, request]
            values = await self._named(run, asked, await self._call_llm(run, asked))
            messages.append(Message(role=Role.ASSISTANT, content=asked[-1].content))
            return self._output(run, asked[-1].content, limit, tool_calls_log, messages, values)
        text = await self._final_answer(run, messages, tool_calls_log)
        return self._output(run, text, limit, tool_calls_log, messages)

    async def _named(
        self, run: _Run, messages: list[Message], response: AgentResponse
    ) -> dict[str, Any]:
        """Return an answer's named results, asking once more if it isn't in their form.

        The answer is added to ``messages``, after any earlier one and what was wrong
        with it.

        Raises:
            ResultError: if there is no answer that can be used.
        """
        for last in (False, True):
            ended = response.metadata.get("ended")
            if response.stop_reason == "max_tokens":
                raise ResultError(_CUT_OFF)
            if ended == REFUSED:
                raise ResultError("The model refused to answer.")
            answer, wrong = _assistant_message(response), NOT_IN_THE_FORM
            text = "" if ended == WRONG_FORM else (response.text or "").strip()
            if text and not response.tool_calls:
                try:
                    values = self._read(self._config.returns, text)
                except ResultError as exc:
                    wrong = str(exc)
                else:
                    messages.append(answer)
                    return values
            if last:
                break
            if text or (response.tool_calls and ended != WRONG_FORM):
                _append_answer(messages, answer, response.stop_reason)
                messages.append(Message(  # Part of the same turn, so that Claude's thinking stays
                    role=Role.USER, content=_ANSWER_AGAIN.format(wrong),
                    metadata={CONTINUES_TURN: True},
                ))
            response = await self._call_llm(run, messages)
        raise ResultError(wrong)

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
        if max_seconds is not None and _now() - run.started - run.waited >= max_seconds:
            return "max_seconds"
        return None

    async def _say_limit(self, run: _Run, limit: str) -> None:
        logger.warning("Agent %s reached %s", self._config.name, limit)
        if self._events:
            await self._events.emit(LOOP_LIMIT_REACHED, {
                "agent": self._config.name,
                "node": run.node_id,
                "session_id": run.session_id,
                "limit": limit,
                "rounds": run.calls,
            })

    async def _final_answer(
        self,
        run: _Run,
        messages: list[Message],
        tool_calls: list[dict[str, Any]],
    ) -> str:
        """Ask for an answer from the results so far, or fall back to the results.

        The system prompt and tools stay the same because some providers tie
        their saved reasoning to both. Any further tool calls are ignored.
        """
        # Sent but not kept: continuing later must not repeat "no more tools".
        # The answer is kept as text, since its reasoning refers to the request.
        request = Message(
            role=Role.USER, content=_FINAL_REQUEST, metadata={CONTINUES_TURN: True}
        )
        try:
            response = await self._call_llm(run, [*messages, request])
            if (response.text or "").strip():
                messages.append(Message(role=Role.ASSISTANT, content=response.text))
                return response.text
        except Exception as exc:
            logger.warning("Agent %s could not get a final answer", self._config.name, exc_info=True)
            if self._events:
                await self._events.emit(ERROR, {"agent": self._config.name, "error": str(exc)})
        results = [c["result"] for c in tool_calls if c["result"] and not c["is_error"]]
        text = "\n\n".join(results) if results else "No results found."
        messages.append(Message(role=Role.ASSISTANT, content=text))
        return text

    def _output(
        self,
        run: _Run,
        text: str,
        stop_reason: str,
        tool_calls: list[dict[str, Any]],
        messages: list[Message],
        values: dict[str, Any] | None = None,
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
            text=text if values is None else readable(self._config.returns, values),
            artifacts=values or {},
            metadata=metadata,
            returns=None if values is None else tuple(values),
            # Without live SDK objects, so the output can be stored
            messages=[
                replace(m, metadata={k: v for k, v in m.metadata.items() if k[:1] != "_"})
                for m in messages
            ],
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
            messages=list(messages),  # A copy: this list keeps growing
            system=run.system,
            tools=run.tool_defs,
            max_tokens=self._config.max_tokens,
            temperature=self._config.temperature,
            params=self._config.params or None,
            **({"answer_form": form_of(self._config.returns)}
               if self._config.returns and accepts_form(self._llm) else {}),
        )

        used = {key: (response.usage or {}).get(key) or 0 for key in _USAGE_KEYS}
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
                "usage": {key: count for key, count in used.items() if count},
                "elapsed_ms": elapsed_ms,
                "tool_calls": len(response.tool_calls),
                "text": response.text,
                "thinking": response.metadata.get("thinking") or "",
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
        for key, count in used.items():
            if count:
                run.total_usage[key] = run.total_usage.get(key, 0) + count
        if self._config.max_total_tokens and not any(used.values()) and not run.warned_no_usage:
            run.warned_no_usage = True
            logger.warning(
                "Agent %s: the provider reports no token usage, so max_total_tokens has no effect",
                self._config.name,
            )
        return response

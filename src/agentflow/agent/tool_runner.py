"""Runs the tool calls a model asks for, after checking they are allowed."""
from __future__ import annotations

import asyncio
import copy
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from agentflow.config.schemas import AgentConfig
from agentflow.events import ERROR, TOOL_APPROVAL, TOOL_CALLED, TOOL_RESULT, EventBus
from agentflow.protocols import ToolDispatcher
from agentflow.tools.http_dispatcher import last_raw_tool_result
from agentflow.types import ToolCall, ToolResult

logger = logging.getLogger("agentflow.agent.tools")


@dataclass(frozen=True)
class ToolApprovalRequest:
    """What an approver is asked to decide on."""

    call: ToolCall
    agent: str
    node_id: str | None = None
    session_id: str | None = None
    label: str = ""  # What people call the tool, if it has another name
    calls: str | None = None  # What a web service tool calls


@dataclass(frozen=True)
class ToolApproval:
    """An approver's decision. The reason for a denial is shown to the model."""

    approved: bool
    reason: str = ""


ToolApprover = Callable[[ToolApprovalRequest], Awaitable[bool | ToolApproval]]


def tool_name(definition: Any) -> str | None:
    """Read a tool's name, including from OpenAI-style definitions."""
    if not isinstance(definition, dict):
        return None
    function = definition.get("function")
    return definition.get("name") or (
        function.get("name") if isinstance(function, dict) else None
    )


class ToolRunner:
    """Runs tool calls for one agent."""

    def __init__(
        self,
        tools: ToolDispatcher | None,
        config: AgentConfig,
        events: EventBus | None = None,
        approve: ToolApprover | None = None,
    ) -> None:
        if config.require_approval and approve is None:
            raise ValueError(
                f"Agent '{config.name}' sets require_approval but has no approve_tool function"
            )
        self._tools = tools
        self._config = config
        self._events = events
        self._approve = approve

    def definitions(self) -> list[dict[str, Any]] | None:
        """Return the tools to offer the model.

        Raises:
            ValueError: if require_approval names an unknown tool. A misspelled
                name would otherwise let the real tool run without approval.
        """
        available = list(self._tools.list_tools() or []) if self._tools else []
        unknown = set(self._config.require_approval) - {tool_name(tool) for tool in available}
        if unknown:
            raise ValueError(
                f"Agent '{self._config.name}': require_approval names unknown tools: "
                f"{', '.join(sorted(unknown))}"
            )
        if self._tools is None:
            return None
        if self._config.tools:
            return [tool for tool in available if tool_name(tool) in self._config.tools]
        return available

    def _offered(self, definitions: list[dict[str, Any]] | None) -> set[str] | None:
        """Return the names a model may call, or None if they can't be known.

        Custom dispatchers may define tools in a form whose names can't be
        read. Those can run, unless this agent restricts what may.
        """
        names = {tool_name(tool) for tool in definitions or []}
        if None in names and not self._config.require_approval and not self._config.tools:
            return None
        return {name for name in names if name is not None}

    async def run_all(
        self,
        calls: list[ToolCall],
        definitions: list[dict[str, Any]] | None,
        round_num: int,
        node_id: str | None,
        session_id: str | None,
        on_waited: Callable[[float], None] = lambda seconds: None,
    ) -> list[ToolResult]:
        """Run every call and return their results in the same order.

        `definitions` are the tools the model was offered. `on_waited` is told
        how long each approval took.
        """
        # Approvers and event handlers get copies, so what was approved is what runs
        # Models choose the ids, and can use one twice, so events carry our own too
        numbered = [(uuid.uuid4().hex, call) for call in copy.deepcopy(calls)]
        offered = self._offered(definitions)
        if self._config.parallel_tool_calls:
            # Ask one at a time, so a person never sees overlapping requests
            refusals = [
                await self._refusal(key, call, offered, node_id, session_id, on_waited)
                for key, call in numbered
            ]
            tasks = [
                asyncio.create_task(self._run(key, call, refusal, round_num, node_id, session_id))
                for (key, call), refusal in zip(numbered, refusals)
            ]
            try:
                return list(await asyncio.gather(*tasks))
            finally:
                # If one was cancelled, don't leave the others running
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
        return [
            await self._run(
                key, call,
                await self._refusal(key, call, offered, node_id, session_id, on_waited),
                round_num, node_id, session_id,
            )
            for key, call in numbered
        ]

    async def _refusal(
        self,
        key: str,
        call: ToolCall,
        offered: set[str] | None,
        node_id: str | None,
        session_id: str | None,
        on_waited: Callable[[float], None],
    ) -> str | None:
        """Return why a call must not run, or None if it may."""
        if call.error:
            return call.error
        if offered is not None and call.name not in offered:
            return f"{call.name} is not available to this agent"
        if call.name not in self._config.require_approval:
            return None

        request = ToolApprovalRequest(
            copy.deepcopy(call), self._config.name, node_id, session_id
        )
        reason = ""
        asked = time.monotonic()
        try:
            answer = await self._approve(request)  # type: ignore[misc]
        except Exception:
            logger.exception("Approval for %s failed; denying it", call.name)
            answer, reason = False, "the approval request failed"
        waited = time.monotonic() - asked
        on_waited(waited)
        if isinstance(answer, ToolApproval):
            answer, reason = answer.approved, answer.reason
        approved = answer is True  # Anything unclear is a denial
        if self._events:
            await self._events.emit(TOOL_APPROVAL, {
                "id": call.id,
                "call": key,
                "tool": call.name,
                "input": copy.deepcopy(call.input),
                "approved": approved,
                "waited": round(waited, 3),  # Seconds
                "reason": reason,
                "agent": self._config.name,
                "node": node_id,
                "session_id": session_id,
            })
        if approved:
            return None
        return f"Denied: {reason}" if reason else "Denied"

    async def _run(
        self,
        key: str,
        call: ToolCall,
        refusal: str | None,
        round_num: int,
        node_id: str | None,
        session_id: str | None,
    ) -> ToolResult:
        source = {"agent": self._config.name, "node": node_id, "session_id": session_id}
        if self._events and refusal is None:
            await self._events.emit(TOOL_CALLED, {
                "id": call.id,
                "call": key,
                "tool": call.name,
                "input": copy.deepcopy(call.input),
                "round": round_num,
                **source,
            })

        # Set and read here, inside one task, so parallel calls can't mix results
        last_raw_tool_result.set(None)
        try:
            if refusal is not None:
                raise PermissionError(refusal)
            content = await self._tools.dispatch(  # type: ignore[union-attr]
                call.name, copy.deepcopy(call.input)
            )
            if not isinstance(content, str):
                content = str(content)
            is_error = False
        except Exception as exc:
            content, is_error = f"Tool error: {exc}", True
            if self._events:
                # Names no node: listeners take that to mean the whole node failed
                await self._events.emit(ERROR, {"tool": call.name, "error": str(exc)})
        raw = last_raw_tool_result.get()
        last_raw_tool_result.set(None)

        if self._events:
            await self._events.emit(TOOL_RESULT, {
                "id": call.id,
                "call": key,
                "tool": call.name,
                "input": copy.deepcopy(call.input),
                "result": content,
                "raw_result": raw,
                "result_length": len(content),
                "is_error": is_error,
                **source,
            })
        return ToolResult(
            tool_call_id=call.id, content=content, is_error=is_error, name=call.name
        )

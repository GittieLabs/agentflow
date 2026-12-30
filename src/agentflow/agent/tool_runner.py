"""Runs the tool calls a model asks for, after checking they are allowed."""
from __future__ import annotations

import asyncio
import logging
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


@dataclass(frozen=True)
class ToolApproval:
    """An approver's decision. The reason for a denial is shown to the model."""

    approved: bool
    reason: str = ""


ToolApprover = Callable[[ToolApprovalRequest], Awaitable[bool | ToolApproval]]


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
        available = self._tools.list_tools() if self._tools else []
        unknown = set(self._config.require_approval) - {tool["name"] for tool in available}
        if unknown:
            raise ValueError(
                f"Agent '{self._config.name}': require_approval names unknown tools: "
                f"{', '.join(sorted(unknown))}"
            )
        if self._tools is None:
            return None
        if self._config.tools:
            return [tool for tool in available if tool["name"] in self._config.tools]
        return available

    async def run_all(
        self, calls: list[ToolCall], round_num: int, node_id: str | None, session_id: str | None
    ) -> list[ToolResult]:
        """Run every call and return their results in the same order."""
        if self._config.parallel_tool_calls:
            # Ask one at a time, so a person never sees overlapping requests
            refusals = [await self._refusal(call, node_id, session_id) for call in calls]
            return list(await asyncio.gather(*(
                self._run(call, refusal, round_num) for call, refusal in zip(calls, refusals)
            )))
        return [
            await self._run(call, await self._refusal(call, node_id, session_id), round_num)
            for call in calls
        ]

    async def _refusal(
        self, call: ToolCall, node_id: str | None, session_id: str | None
    ) -> str | None:
        """Return why a call must not run, or None if it may."""
        if call.error:
            return call.error
        if self._config.tools and call.name not in self._config.tools:
            return f"{call.name} is not available to this agent"
        if call.name not in self._config.require_approval:
            return None

        request = ToolApprovalRequest(call, self._config.name, node_id, session_id)
        reason = ""
        try:
            answer = await self._approve(request)  # type: ignore[misc]
        except Exception:
            logger.exception("Approval for %s failed; denying it", call.name)
            answer, reason = False, "the approval request failed"
        if isinstance(answer, ToolApproval):
            answer, reason = answer.approved, answer.reason
        approved = answer is True  # Anything unclear is a denial
        if self._events:
            await self._events.emit(TOOL_APPROVAL, {
                "tool": call.name,
                "input": call.input,
                "approved": approved,
                "reason": reason,
            })
        if approved:
            return None
        return f"Denied: {reason}" if reason else "Denied"

    async def _run(self, call: ToolCall, refusal: str | None, round_num: int) -> ToolResult:
        if self._events and refusal is None:
            await self._events.emit(TOOL_CALLED, {
                "id": call.id,
                "tool": call.name,
                "input": call.input,
                "round": round_num,
            })

        # Set and read here, inside one task, so parallel calls can't mix results
        last_raw_tool_result.set(None)
        try:
            if refusal is not None:
                raise PermissionError(refusal)
            content = await self._tools.dispatch(call.name, call.input)  # type: ignore[union-attr]
            is_error = False
        except Exception as exc:
            content, is_error = f"Tool error: {exc}", True
            if self._events:
                await self._events.emit(ERROR, {"tool": call.name, "error": str(exc)})
        raw = last_raw_tool_result.get()
        last_raw_tool_result.set(None)

        if self._events:
            await self._events.emit(TOOL_RESULT, {
                "id": call.id,
                "tool": call.name,
                "input": call.input,
                "result": content,
                "raw_result": raw,
                "result_length": len(content),
                "is_error": is_error,
            })
        return ToolResult(
            tool_call_id=call.id, content=content, is_error=is_error, name=call.name
        )

"""
AgentFlow core types.

Canonical data structures shared across all modules. These are provider-agnostic —
each LLM provider adapter translates to/from these types.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Role(str, Enum):
    """Message role in a conversation."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL_RESULT = "tool_result"


class NodeMode(str, Enum):
    """Execution mode for workflow nodes."""

    SYNC = "sync"
    PARALLEL = "parallel"
    ASYNC = "async"


@dataclass
class ToolCall:
    """A request from the LLM to invoke a tool."""

    id: str
    name: str
    input: dict[str, Any]
    # Set when the model's arguments could not be parsed. The executor returns
    # this to the model as a tool error instead of running the tool.
    error: str | None = None


@dataclass
class ToolResult:
    """The result of executing a tool call."""

    tool_call_id: str
    content: str
    is_error: bool = False
    name: str | None = None  # Tool name, for providers that match results by name


@dataclass
class Message:
    """A single message in a conversation."""

    role: Role
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_results: list[ToolResult] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentResponse:
    """Unified response from any LLM provider."""

    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = "end_turn"  # "end_turn" | "tool_use" | "max_tokens"
    usage: dict[str, int] = field(default_factory=dict)
    raw: Any = None  # Original provider response for debugging
    metadata: dict[str, Any] = field(default_factory=dict)  # Provider-specific metadata (e.g. thinking text)
    # "ended" in it says that the model wouldn't answer ("refused"), or that the provider couldn't
    # keep the answer to the form it was given ("wrong form")
    # JSON-safe data this provider needs to send the turn back. See providers/_replay.py.
    replay: dict[str, Any] | None = None


@dataclass
class NodeOutput:
    """Output from a single workflow node execution."""

    node_id: str
    agent_id: str
    text: str
    artifacts: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    # The conversation behind an agent's answer, to pass as `history` later.
    messages: list[Message] = field(default_factory=list)
    # For a ``foreach`` step, each repetition's own output, in order.
    iterations: list[NodeOutput] = field(default_factory=list)
    # The named results that were promised, which are in ``artifacts`` unless the
    # step failed. None if nothing was promised.
    returns: tuple[str, ...] | None = None

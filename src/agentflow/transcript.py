"""Saving a conversation as JSON, to continue it later or elsewhere."""
from __future__ import annotations

import json
from dataclasses import asdict

from agentflow.types import Message, Role, ToolCall, ToolResult

_VERSION = 1


def messages_to_json(messages: list[Message]) -> str:
    """Convert messages, such as ``NodeOutput.metadata["messages"]``, to JSON.

    Metadata keys starting with ``_`` hold live SDK objects and are left out.
    """
    return json.dumps({
        "version": _VERSION,
        "messages": [
            {
                "role": msg.role.value,
                "content": msg.content,
                "tool_calls": [asdict(call) for call in msg.tool_calls],
                "tool_results": [asdict(result) for result in msg.tool_results],
                "metadata": {k: v for k, v in msg.metadata.items() if not k.startswith("_")},
            }
            for msg in messages
        ],
    })


def messages_from_json(text: str) -> list[Message]:
    """Restore messages to pass as ``history`` to ``AgentExecutor.run()``.

    Raises:
        ValueError: if the text wasn't written by a compatible version.
    """
    data = json.loads(text)
    version = data.get("version") if isinstance(data, dict) else None
    if version != _VERSION:
        raise ValueError(f"Unsupported transcript version: {version!r}")
    return [
        Message(
            role=Role(msg["role"]),
            content=msg["content"],
            tool_calls=[ToolCall(**call) for call in msg["tool_calls"]],
            tool_results=[ToolResult(**result) for result in msg["tool_results"]],
            metadata=msg["metadata"],
        )
        for msg in data["messages"]
    ]

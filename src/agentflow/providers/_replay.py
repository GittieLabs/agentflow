"""Saving what a provider needs to send one of its own turns back.

Reasoning models sign or encrypt their reasoning and expect it back with the
tool results. The format is private to each vendor, so a provider stores it in
`AgentResponse.replay`, the executor carries it on the message without reading
it, and only the same provider and model use it again. Everything stored is
plain JSON, so it survives saving a conversation.
"""
from __future__ import annotations

from typing import Any

from agentflow.types import Message

# Marks a user message the executor adds partway through a run. It doesn't start
# a new turn, so reasoning from before it is still sent.
CONTINUES_TURN = "_continues_turn"


def dump(item: Any) -> dict[str, Any] | None:
    """Return an SDK object as a JSON-safe dict, or None if it can't be."""
    model_dump = getattr(item, "model_dump", None)
    if model_dump is None:
        return None
    # by_alias: the API's own field names, which can differ from the SDK's
    data = model_dump(mode="json", exclude_none=True, by_alias=True)
    return data if isinstance(data, dict) else None


def dump_all(items: list[Any]) -> list[dict[str, Any]] | None:
    """Dump every item, or None if any can't be: a partial turn is not valid."""
    dumped = [dump(item) for item in items]
    return None if not dumped or None in dumped else dumped


def make_replay(provider: str, model: str, content: Any) -> dict[str, Any] | None:
    if content is None:
        return None
    return {"provider": provider, "model": model, "content": content}


def saved_content(message: Message, provider: str, model: str) -> Any | None:
    """Return the saved content if this provider and model wrote it."""
    replay = (message.metadata or {}).get("replay")
    if not replay or replay.get("provider") != provider or replay.get("model") != model:
        return None
    return replay.get("content")


def thinking_metadata(text: Any) -> dict[str, Any]:
    """Return response metadata holding a model's readable thinking, if it sent any."""
    return {"thinking": text} if isinstance(text, str) and text else {}

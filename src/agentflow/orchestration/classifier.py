"""
Complexity classifier for multi-step request detection.

Determines whether a user message requires a multi-step orchestration plan
(COMPLEX) or can be handled by a single workflow (SIMPLE).

Uses a two-stage approach:
1. Fast bypass: messages under _FAST_BYPASS_LIMIT words with no multi-step
   language markers return SIMPLE immediately (no LLM call).
2. LLM fallback: a call to the configured provider classifies ambiguous messages.

Defaults to SIMPLE on any failure to ensure graceful degradation.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from agentflow.types import Message, Role

if TYPE_CHECKING:
    from agentflow.protocols import LLMProvider

logger = logging.getLogger("agentflow.orchestration")

_DEFAULT_ANTHROPIC_MODEL = "claude-haiku-5-5"
# Room for models that think before giving a one-word answer.
_MAX_TOKENS = 1024
_SYSTEM_PROMPT = (
    "Classify the user request as SIMPLE (single task, one workflow) or "
    "COMPLEX (multiple distinct tasks each requiring their own workflow). "
    "Reply with exactly one word: SIMPLE or COMPLEX."
)

_FAST_BYPASS_LIMIT = 20
_MULTI_STEP_MARKERS = (
    "and then",
    "after that",
    "followed by",
    "then write",
    "then create",
    "then send",
    "then research",
)


class ComplexityClassifier:
    """Classifies a message as SIMPLE or COMPLEX via fast pre-check + LLM call.

    Args:
        api_key: Anthropic API key. Shortcut for ``llm=AnthropicProvider(...)``.
        model:   Anthropic model to use with the shortcut.
        llm:     Any LLMProvider. Cannot be combined with ``api_key`` or ``model``.

    Example:
        classifier = ComplexityClassifier(llm=provider)
        result = await classifier.classify("Research AI agents and then write a LinkedIn post")
        # result == "COMPLEX"
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        *,
        llm: LLMProvider | None = None,
    ) -> None:
        if llm is not None and (api_key is not None or model is not None):
            raise ValueError("Pass either llm or api_key/model, not both")
        self._llm = llm
        self._api_key = api_key
        self._model = model or _DEFAULT_ANTHROPIC_MODEL

    def _provider(self) -> LLMProvider:
        """Return the supplied provider, or build the Anthropic one on first use."""
        if self._llm is None:
            from agentflow.providers.anthropic import AnthropicProvider

            self._llm = AnthropicProvider(api_key=self._api_key, model=self._model)
        return self._llm

    async def classify(self, message: str) -> str:
        """Return 'SIMPLE' or 'COMPLEX'. Defaults to 'SIMPLE' on any failure.

        Args:
            message: The user message to classify.

        Returns:
            'COMPLEX' if the message requires multiple distinct workflow steps,
            'SIMPLE' otherwise.
        """
        # Fast path: short messages with no multi-step markers skip the LLM call
        if len(message.split()) < _FAST_BYPASS_LIMIT and not any(
            m in message.lower() for m in _MULTI_STEP_MARKERS
        ):
            return "SIMPLE"

        try:
            response = await self._provider().chat(
                messages=[Message(role=Role.USER, content=message)],
                system=_SYSTEM_PROMPT,
                max_tokens=_MAX_TOKENS,
                temperature=0.0,
            )
        except ImportError:
            logger.warning(
                "anthropic package not installed; ComplexityClassifier defaulting to SIMPLE. "
                "Pass llm= to use another provider."
            )
            return "SIMPLE"
        except Exception:
            logger.warning("ComplexityClassifier failed, defaulting to SIMPLE", exc_info=True)
            return "SIMPLE"

        text = response.text.upper()
        if "COMPLEX" in text:
            return "COMPLEX"
        if "SIMPLE" not in text:
            logger.warning(
                "ComplexityClassifier got an unusable reply %r, defaulting to SIMPLE",
                response.text[:100],
            )
        return "SIMPLE"

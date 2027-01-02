"""
Workflow node runner.

Wraps an AgentExecutor as a DAG node, resolving input mappings from
prior node outputs and writing results to session scratchpads.
"""
from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from typing import Any

from agentflow.agent.runtime import AgentExecutor
from agentflow.config.schemas import WorkflowNode
from agentflow.results import ResultError, as_text, joined
from agentflow.session.scratchpad import Scratchpad
from agentflow.types import NodeOutput

logger = logging.getLogger("agentflow.workflow.node")


def is_plain_text(value: str) -> bool:
    """Whether an input is text for the agent, not a reference to a step's output.

    A value with a full stop is still text if it has several words or ends at the
    full stop, unless ``text`` or ``artifacts`` follows the first full stop. Those
    are always references, because step names and artifact keys may contain spaces.
    """
    parts = value.split(".")
    if len(parts) < 2:
        return True
    field = parts[1].strip()
    if field in ("text", "artifacts"):
        return False
    return not field or len(value.split()) > 1


class NotChosen(ValueError):
    """Everything that a step takes is from steps that weren't on a chosen path."""


class Outputs(dict[str, NodeOutput]):
    """What the steps of a run gave back, and which steps weren't on a chosen path.

    Those are kept apart, so that code which goes through the outputs finds only
    steps that ran.
    """

    def __init__(
        self, outputs: Mapping[str, NodeOutput] | None = None, skipped: Iterable[str] = ()
    ) -> None:
        super().__init__(outputs or {})
        self.skipped = frozenset(skipped) | getattr(outputs, "skipped", frozenset())


def _was_skipped(ref: str, outputs: Mapping[str, NodeOutput]) -> bool:
    return not is_plain_text(ref) and ref.split(".")[0] in getattr(outputs, "skipped", ())


class NodeRunner:
    """
    Executes a single node within a workflow.

    Resolves input mappings from prior node outputs, runs the agent, and
    writes the result to the scratchpad.

    **How inputs reach the agent**

    The ``inputs`` field in a node's YAML config controls what the agent
    receives as its user-facing message.  There are three distinct patterns:

    1. **Single message** (``message`` key) — the most common case.  One
       upstream output is routed directly as the message::

           inputs:
             message: "research.text"

    2. **Named inputs** (any keys except ``message``) — for nodes that need
       output from multiple upstream nodes.  Each key becomes a labeled
       section delivered to the agent in YAML-definition order::

           inputs:
             outline: "outline.text"
             sections: "write.text"

       The agent receives::

           [outline]
           <outline content>

           [sections]
           <sections content>

       Write the agent's system prompt to reference these labeled sections
       by name.

    3. **No inputs defined** — the node is treated as an entry node and
       receives the workflow's initial message.  Use this only for the
       first node in a pipeline.
    """

    def __init__(
        self,
        node: WorkflowNode,
        executor: AgentExecutor,
        scratchpad: Scratchpad | None = None,
    ) -> None:
        self._node = node
        self._executor = executor
        self._scratchpad = scratchpad

    @property
    def node_id(self) -> str:
        return self._node.id

    @property
    def mode(self) -> str:
        return self._node.mode

    @property
    def returns(self) -> tuple[str, ...] | None:
        """The named results that this node's agent promises, if any."""
        return tuple(self._executor.config.returns) or None

    async def run(
        self,
        prior_outputs: dict[str, NodeOutput],
        session_id: str | None = None,
        variables: dict[str, Any] | None = None,
    ) -> NodeOutput:
        """
        Execute this node.

        Args:
            prior_outputs: Outputs from upstream nodes, keyed by node_id
            session_id: Current session ID
            variables: Template variables for prompt rendering

        Returns:
            NodeOutput from the agent execution
        """
        # Resolve input message from prior node outputs
        message = self._resolve_message(prior_outputs)

        # Write incoming context to scratchpad
        if self._scratchpad and prior_outputs:
            context_parts = []
            for nid, output in prior_outputs.items():
                if nid in self._input_node_ids():
                    context_parts.append(f"## From {nid}\n{output.text}")
            if context_parts:
                await self._scratchpad.write_scratch("\n\n".join(context_parts))

        # Run the agent
        result = await self._executor.run(
            message=message,
            session_id=session_id,
            node_id=self._node.id,
            variables=variables,
        )

        # Write output summary to scratchpad
        if self._scratchpad:
            await self._scratchpad.write_summary(result.text)

        return result

    def _resolve_message(self, prior_outputs: dict[str, NodeOutput]) -> str:
        return NodeRunner.resolve_message(self._node.inputs, prior_outputs)

    def _resolve_ref(self, ref: str, prior_outputs: dict[str, NodeOutput]) -> str:
        return NodeRunner.resolve_ref(ref, prior_outputs)

    # ------------------------------------------------------------------
    # Static helpers — used by the executor for handler / foreach nodes
    # ------------------------------------------------------------------

    @staticmethod
    def resolve_message(inputs: dict[str, str], prior_outputs: dict[str, NodeOutput]) -> str:
        """
        Build the message for a node from input mappings or prior outputs.

        Resolution rules (applied in order):

        **Rule 1 — explicit ``message`` key:**
        Route a single upstream output directly as the message.

            inputs:
              message: "research.text"

        **Rule 2 — named inputs (no ``message`` key):**
        Resolve each key in YAML-definition order, without those of steps
        that weren't on a chosen path.  Deliver as labeled
        sections so the agent's system prompt can reference each input by
        name.  The format is::

            [key1]
            <resolved value>

            [key2]
            <resolved value>

        **Rule 3 — no inputs defined:**
        Entry-node path.  The workflow's initial message is passed through
        via the ``__initial__`` sentinel injected by the executor.  For
        non-entry nodes with no ``inputs`` key, the message will be empty —
        always use Rule 1 or Rule 2 to wire data between pipeline stages.
        """
        # Rule 1: single explicit message
        if "message" in inputs:
            return NodeRunner.resolve_ref(inputs["message"], prior_outputs)

        # Rule 2: named inputs — labeled sections in definition order
        if inputs:
            parts = []
            for key, ref in inputs.items():
                if _was_skipped(ref, prior_outputs):
                    continue
                value = NodeRunner.resolve_ref(ref, prior_outputs)
                parts.append(f"[{key}]\n{value}")
            return "\n\n".join(parts)

        # Rule 3: no inputs — entry node receives initial message
        initial = prior_outputs.get("__initial__")
        return initial.text if initial else ""

    @staticmethod
    def resolve_ref(ref: str, prior_outputs: dict[str, NodeOutput]) -> str:
        """
        Resolve a dotted reference to a prior node's output.

        Supported forms:
        - ``"node_id.text"``             — the node's full text response
        - ``"node_id.artifacts.key"``    — a named artifact from the node

        Plain text, such as an instruction, is returned unchanged. A reference
        to a step that hasn't run gives an empty string.
        """
        if is_plain_text(ref):
            return ref

        parts = ref.split(".")
        node_id = parts[0]
        output = prior_outputs.get(node_id)
        if not output:
            return ""

        if parts[1] == "text":
            return output.text
        elif parts[1] == "artifacts" and len(parts) >= 3:
            value = output.artifacts.get(parts[2], "")
            # Anything that wasn't promised is given as Python writes it, as ever
            return as_text(value) if parts[2] in (output.returns or ()) else str(value)

        return output.text

    @staticmethod
    def resolve_ref_raw(ref: str, prior_outputs: dict[str, NodeOutput]) -> Any:
        """
        Resolve a dotted reference and return the raw Python object.

        Unlike :meth:`resolve_ref`, this does **not** stringify the result.
        Used by foreach expansion to obtain the actual list from an
        ``artifacts`` reference.  A reference to a step that hasn't run gives
        ``None``.
        """
        if is_plain_text(ref):
            return ref

        parts = ref.split(".")
        node_id = parts[0]
        output = prior_outputs.get(node_id)
        if not output:
            return None

        if parts[1] == "text":
            return output.text
        elif parts[1] == "artifacts" and len(parts) >= 3:
            return output.artifacts.get(parts[2])

        return output.text

    @staticmethod
    def check_ran(node: WorkflowNode, outputs: Mapping[str, NodeOutput]) -> None:
        """Check that this node has something to work with.

        Named parts from steps that weren't chosen are left out, if another is there.

        Raises:
            NotChosen: if none of the steps it takes from was on a chosen path.
        """
        inputs = node.inputs
        refs = [inputs["message"]] if "message" in inputs else list(inputs.values())
        for needed in (refs, [node.foreach] if node.foreach else []):
            taken = [ref for ref in needed if not is_plain_text(ref)]
            if taken and all(_was_skipped(ref, outputs) for ref in taken):
                names = list(dict.fromkeys(f"'{ref.split('.')[0]}'" for ref in taken))
                was, have = ("wasn't", "it has") if len(names) == 1 else ("weren't", "they have")
                raise NotChosen(f"{joined(names)} {was} on the chosen path, so {have} no output.")

    @staticmethod
    def check_promised(node: WorkflowNode, prior_outputs: dict[str, NodeOutput]) -> None:
        """Check that every named result this node takes was made.

        Raises:
            ResultError: if the step that promised one failed.
        """
        inputs = node.inputs
        refs = [inputs["message"]] if "message" in inputs else list(inputs.values())
        for ref in [*refs, *([node.foreach] if node.foreach else [])]:
            if is_plain_text(ref):
                continue
            step, field, *rest = ref.split(".")
            output = prior_outputs.get(step)
            if field != "artifacts" or not rest or output is None:
                continue
            if rest[0] in (output.returns or ()) and rest[0] not in output.artifacts:
                raise ResultError(f"The step '{step}' failed, so it has no '{rest[0]}'.")

    def _input_node_ids(self) -> list[str]:
        """
        Return the node IDs referenced by this node's inputs.

        Used to filter prior_outputs for scratchpad context writes.
        """
        node_ids = []
        seen: set[str] = set()
        for ref in self._node.inputs.values():
            nid = ref.split(".")[0]
            if nid not in seen:
                seen.add(nid)
                node_ids.append(nid)
        return node_ids

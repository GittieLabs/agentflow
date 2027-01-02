"""Runs in progress, and the tools they are waiting to use."""
from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from agentflow.agent.tool_runner import ToolApproval, ToolApprovalRequest
from agentflow.project import Problem, Project, ProjectError, Run
from agentflow.project.editing import Edit
from agentflow.project.runs import RecordKind, now

logger = logging.getLogger("agentflow.server")


class TooManyRuns(Exception):
    """No more runs can start for now. The message says why."""


@dataclass
class Approval:
    """A tool call waiting for a person to allow or deny it."""

    id: str  # Ours, because models may use one of theirs twice
    tool: str
    label: str
    agent: str
    node: str | None
    input: Any  # With secrets hidden
    asked_at: str
    calls: str | None  # The service that it calls, if it is one
    answer: asyncio.Future[ToolApproval] = field(repr=False)

    def shown(self) -> dict[str, Any]:
        """Return what the page needs."""
        names = ("id", "tool", "label", "agent", "node", "input", "asked_at", "calls")
        return {name: getattr(self, name) for name in names}


class LiveRun:
    """A run started by this server."""

    run: Run

    def __init__(self, project: Project) -> None:
        self._project = project
        self._waiting: dict[str, Approval] = {}
        self._changes = 0

    @property
    def version(self) -> int:
        """A number that rises with every change."""
        return self.run.version + self._changes

    @property
    def is_running(self) -> bool:
        return self.run.record.status == "running"

    @property
    def approvals(self) -> list[Approval]:
        return list(self._waiting.values())

    async def ask(self, request: ToolApprovalRequest) -> ToolApproval:
        """Wait for a person to decide on a tool call."""
        name = request.call.name
        approval = Approval(
            id=secrets.token_hex(8), tool=name, label=request.label or name,
            agent=request.agent, node=request.node_id,
            input=self._project.runs.clean(request.call.input), asked_at=now(),
            calls=request.calls and self._project.runs.hide(request.calls),
            answer=asyncio.get_running_loop().create_future(),
        )
        self._waiting[approval.id] = approval
        self._changes += 1
        try:
            return await approval.answer
        finally:  # Answered, or the run was stopped
            self._waiting.pop(approval.id, None)
            self._changes += 1

    def answer(self, approval_id: str, approved: bool, reason: str = "") -> bool:
        """Answer an approval, or return False if it is no longer waiting."""
        approval = self._waiting.pop(approval_id, None)
        if approval is None or approval.answer.done():
            return False
        approval.answer.set_result(ToolApproval(approved, reason))
        self._changes += 1
        return True


class LiveRuns:
    """The runs this server has started and that haven't ended."""

    def __init__(self, project: Project, limit: int = 10) -> None:
        self._project = project
        self._limit = limit
        self._starting = 0
        self._closed = False
        self._runs: dict[str, LiveRun] = {}
        self._watchers: set[asyncio.Task[None]] = set()

    def get(self, run_id: str) -> LiveRun | None:
        return self._runs.get(run_id)

    async def start(
        self, kind: RecordKind, target: str, message: str, variables: Mapping[str, str],
        edit: Edit | None = None,
    ) -> Run:
        """Start a run. With "ask" as its kind, it chooses its target itself.

        Raises:
            TooManyRuns: if the limit is reached, or the server is stopping.
            ProjectError: if the project can't run this.
            NotThere, Changed: if ``edit`` doesn't fit the files as they are now.
        """
        if self._closed:
            raise TooManyRuns("The server is stopping.")
        if len(self._runs) + self._starting >= self._limit:
            raise TooManyRuns(
                f"{self._limit} runs are already going. Stop one, or wait for one to finish."
            )
        live = LiveRun(self._project)
        self._starting += 1
        try:
            if kind == "ask":
                live.run = await self._project.ask(message, variables=variables, approve=live.ask)
            else:
                live.run = await self._project.start(
                    target, message, kind=kind, variables=variables, approve=live.ask, edit=edit
                )
        except OSError as exc:
            raise ProjectError([Problem(
                "error", f"The run's files couldn't be written: {exc.strerror}.", ".agentflow",
                fix="Check that the folder can be written to, and that the disk isn't full.",
            )]) from exc
        finally:
            self._starting -= 1
        self._runs[live.run.id] = live
        watcher = asyncio.create_task(self._forget_when_ended(live.run))
        self._watchers.add(watcher)
        watcher.add_done_callback(self._watchers.discard)
        return live.run

    async def _forget_when_ended(self, run: Run) -> None:
        try:
            await run.wait()
        except Exception:
            logger.exception("Run %s couldn't be saved", run.id)
        finally:
            self._runs.pop(run.id, None)

    async def close(self) -> None:
        """End every run, because the server is stopping."""
        self._closed = True
        runs = [live.run for live in self._runs.values()]
        ended = await asyncio.gather(
            *(run.cancel(as_status="interrupted") for run in runs), return_exceptions=True
        )
        for run, result in zip(runs, ended):
            if isinstance(result, Exception):
                logger.error("Run %s couldn't be ended", run.id, exc_info=result)

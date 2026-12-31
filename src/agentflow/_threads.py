"""Running ordinary functions without blocking."""
from __future__ import annotations

import asyncio
import contextvars
import threading
from collections.abc import Callable
from typing import Any


async def in_thread(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Like ``asyncio.to_thread``, but never holds up the program's exit.

    Python waits for ``to_thread`` functions before exiting, so one stuck on a
    slow request, or on a question nobody answers, would stop Ctrl-C working.
    """
    loop = asyncio.get_running_loop()
    future: asyncio.Future[Any] = loop.create_future()
    context = contextvars.copy_context()

    def deliver(result: Any, error: BaseException | None) -> None:
        if future.done():  # Nobody is waiting any more
            return
        if isinstance(error, StopIteration):  # Futures refuse to hold one
            error = RuntimeError("The function raised StopIteration")
        if error is not None:
            future.set_exception(error)
        else:
            future.set_result(result)

    def work() -> None:
        result, error = None, None
        try:
            result = context.run(fn, *args, **kwargs)
        except BaseException as exc:
            error = exc
        try:
            loop.call_soon_threadsafe(deliver, result, error)
        except RuntimeError:
            pass  # The loop has closed

    threading.Thread(target=work, daemon=True, name="agentflow-tool").start()
    return await future

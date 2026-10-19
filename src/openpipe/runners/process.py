"""Subprocess helper: own process group, line streaming, graceful termination."""

import asyncio
import contextlib
import logging
import os
import signal
from collections.abc import Callable
from pathlib import Path

from openpipe.models import Stream


logger = logging.getLogger(__name__)

STREAM_LIMIT = 16 * 1024 * 1024
TERMINATE_GRACE_SECONDS = 10.0
OnLine = Callable[[Stream, str], None]


async def terminate(proc: asyncio.subprocess.Process, grace: float = TERMINATE_GRACE_SECONDS) -> None:
    """SIGTERM the process group, wait ``grace`` seconds, then SIGKILL it."""
    if proc.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGTERM)
    try:
        await asyncio.wait_for(asyncio.shield(proc.wait()), grace)
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        await proc.wait()


async def _pump(reader: asyncio.StreamReader, stream: Stream, on_line: OnLine) -> None:
    while True:
        raw = await reader.readline()
        if not raw:
            return
        on_line(stream, raw.decode(errors="replace").rstrip("\r\n"))


async def stream_process(argv: list[str], cwd: Path, env: dict[str, str], on_line: OnLine) -> int:
    """
    Run ``argv`` in its own process group, feeding every output line to ``on_line``.

    Returns the exit code. On cancellation the whole group is terminated before ``CancelledError`` propagates.
    """
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=cwd,
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
            limit=STREAM_LIMIT,
        )
    except FileNotFoundError as error:
        message = f"cannot start `{argv[0]}`: not on the PATH of the OpenPipe server, or {cwd} is gone"
        raise RuntimeError(message) from error
    if proc.stdout is None or proc.stderr is None:  # pragma: no cover - PIPE was requested
        message = "subprocess pipes unavailable"
        raise RuntimeError(message)
    try:
        await asyncio.gather(_pump(proc.stdout, "stdout", on_line), _pump(proc.stderr, "stderr", on_line))
        return await proc.wait()
    except asyncio.CancelledError:
        await asyncio.shield(terminate(proc))
        raise

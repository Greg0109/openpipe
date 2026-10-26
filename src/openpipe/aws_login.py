"""
Device-code AWS SSO login, triggered from the Settings page instead of SSHing into the host/container.

A single, host-wide :class:`AwsLoginSession` runs ``aws sso login --use-device-code`` as a background task and
streams its output through an ``asyncio.Queue`` of small JSON-able events (``log``, ``device_code``, ``done``),
consumed by a dedicated SSE endpoint (see ``api/aws_login.py``). This is deliberately not routed through
``events.EventBus``: that bus delivers by ``run_id``, and a login is not a :class:`~openpipe.models.Run`.
"""

import asyncio
import contextlib
import logging
import os
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Literal

from openpipe.aws_token import AwsTokenChecker
from openpipe.env_commands import detect_aws_profile, sync_aws_config
from openpipe.errors import ConflictError
from openpipe.models import Stream
from openpipe.runners.process import stream_process
from openpipe.settings_store import SettingsStore


logger = logging.getLogger(__name__)

LoginState = Literal["idle", "running", "ok", "failed", "cancelled", "timed_out"]

VERIFICATION_URL_RE = re.compile(r"https://\S+")
DEVICE_CODE_RE = re.compile(r"\b[A-Z0-9]{3,4}-[A-Z0-9]{3,4}\b")

TIMEOUT_SECONDS = 15 * 60.0
"""AWS's own device-code grant expires on a similar order; don't let an abandoned tab leave a process running."""

LoginEvent = dict[str, object]
StreamProcess = Callable[[list[str], Path, dict[str, str], Callable[[Stream, str], None]], Awaitable[int]]


class _DeviceCodeWatcher:
    """Scans output lines for the verification URL and device code, emitting once both have been seen."""

    def __init__(self) -> None:
        self.url: str | None = None
        self.code: str | None = None
        self._emitted = False

    def scan(self, line: str) -> LoginEvent | None:
        """Record ``line``; return a ``device_code`` event the first time both pieces have been seen."""
        if self._emitted:
            return None
        if self.url is None and (match := VERIFICATION_URL_RE.search(line)):
            self.url = match.group(0).rstrip(".,)")
        if self.code is None and (match := DEVICE_CODE_RE.search(line)):
            self.code = match.group(0)
        if self.url and self.code:
            self._emitted = True
            return {"kind": "device_code", "data": {"url": self.url, "code": self.code}}
        return None


class AwsLoginSession:
    """
    Runs ``aws sso login --profile <p> --use-device-code`` on the host, one login at a time.

    ``stream`` is injectable so tests control the subprocess without depending on a real ``aws`` binary; it defaults
    to :func:`openpipe.runners.process.stream_process`, which already does process-group spawn, line streaming and
    clean cancellation.
    """

    def __init__(
        self,
        settings: SettingsStore,
        home: Path | None = None,
        stream: StreamProcess = stream_process,
        token: AwsTokenChecker | None = None,
    ) -> None:
        """Share ``settings`` (for the default profile and the AWS config mount) and ``home`` (defaults to ``~``)."""
        self._settings = settings
        self._home = home or Path.home()
        self._stream = stream
        self._token = token
        self.state: LoginState = "idle"
        self.profile = ""
        self.device_code: dict[str, str] | None = None
        self.queue: asyncio.Queue[LoginEvent] | None = None
        self._task: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        """Whether a login is currently in flight."""
        return self.state == "running"

    def start(self, profile: str | None = None) -> asyncio.Queue[LoginEvent]:
        """
        Start the login as a background task and return its (fresh) event queue.

        Raises:
            ConflictError: a login is already running (host-wide: only one at a time).
        """
        if self.running:
            message = f"an AWS login for '{self.profile}' is already running"
            raise ConflictError(message)
        self.profile = (profile or "").strip() or self._settings.get_str("cloud.aws_profile")
        self.device_code = None
        self.state = "running"
        queue: asyncio.Queue[LoginEvent] = asyncio.Queue()
        self.queue = queue
        self._task = asyncio.create_task(self._run(self.profile, queue), name="aws-login")
        return queue

    async def cancel(self) -> None:
        """Cancel the in-flight login and wait for it to actually stop (idempotent)."""
        if self._task and not self._task.done():
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    def _emit(self, queue: asyncio.Queue[LoginEvent], stream: Stream, line: str, watcher: _DeviceCodeWatcher) -> None:
        queue.put_nowait({"kind": "log", "data": {"stream": stream, "line": line}})
        if event := watcher.scan(line):
            self.device_code = event["data"]  # type: ignore[assignment]
            queue.put_nowait(event)

    async def _run(self, profile: str, queue: asyncio.Queue[LoginEvent]) -> None:
        watcher = _DeviceCodeWatcher()

        def on_line(stream: Stream, line: str) -> None:
            self._emit(queue, stream, line, watcher)

        try:
            if source := self._settings.get_str("cloud.aws_source_dir"):
                try:
                    sync_aws_config(Path(source), self._home)
                except OSError as error:
                    on_line("system", f"warning: could not copy the AWS config from {source}: {error}")
            if not profile:
                detected = await detect_aws_profile()
                if detected:
                    profile = self.profile = detected
                    on_line("system", f"Using AWS profile '{detected}' (detected)")
            argv = ["aws", "sso", "login", "--use-device-code", *(["--profile", profile] if profile else [])]
            on_line("system", f"$ {' '.join(argv)}")
            code = await asyncio.wait_for(self._stream(argv, self._home, dict(os.environ), on_line), TIMEOUT_SECONDS)
            self.state = "ok" if code == 0 else "failed"
            if self._token is not None:
                await self._token.state(force=True)  # flip /api/system's aws_token_state now, not after the cache TTL
        except RuntimeError as error:  # stream_process: the `aws` binary is not on PATH
            on_line("system", str(error))
            self.state = "failed"
        except TimeoutError:
            self.state = "timed_out"
        except asyncio.CancelledError:
            self.state = "cancelled"
            raise
        finally:
            queue.put_nowait({"kind": "done", "data": {"state": self.state}})
            logger.info("aws_login_finished", extra={"profile": profile, "state": self.state})

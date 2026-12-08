"""
Reuse the GitHub login that already exists on the host when ``git.token`` is not set.

Sources, first hit wins: the ``GH_TOKEN`` / ``GITHUB_TOKEN`` environment variables, the GitHub CLI
(``gh auth token``, i.e. a previous ``gh auth login``), then git's own credential helpers
(``git credential fill`` for ``https://github.com``: libsecret, osxkeychain, store, gh as helper, ...).
Nothing ever prompts: no terminal, no askpass. The answer (also "none") is cached for a short while, so the
host tools are not spawned for every git call. Tokens are never logged; only the source that provided one is.
"""

import asyncio
import logging
import os
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Protocol


logger = logging.getLogger(__name__)

HOST = "github.com"
FOUND_TTL = 300.0
MISSING_TTL = 60.0
COMMAND_TIMEOUT = 10.0
ENV_VARS = ("GH_TOKEN", "GITHUB_TOKEN")

Exec = Callable[[list[str], bytes | None, dict[str, str]], Awaitable[tuple[int, bytes]]]


class TokenSettings(Protocol):
    """The settings the resolver reads (satisfied by ``SettingsStore``)."""

    def get_str(self, key: str) -> str:
        """Return a string setting."""
        ...

    def get_bool(self, key: str) -> bool:
        """Return a boolean setting."""
        ...


async def _exec(argv: list[str], stdin: bytes | None, env: dict[str, str]) -> tuple[int, bytes]:
    """Run ``argv`` without a terminal and return ``(exit code, stdout)``; 127 when it is not installed."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            env=env,
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except (FileNotFoundError, PermissionError):
        return 127, b""
    try:
        out, _ = await asyncio.wait_for(proc.communicate(stdin), COMMAND_TIMEOUT)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        return 124, b""
    return proc.returncode or 0, out


def _quiet_env(environ: Mapping[str, str]) -> dict[str, str]:
    env = {k: v for k, v in environ.items() if k not in {"GIT_ASKPASS", "SSH_ASKPASS"}}
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GH_PROMPT_DISABLED"] = "1"
    return env


class HostGithubToken:
    """``git.token`` when set, otherwise (``git.use_host_credentials``) the host's own GitHub login."""

    def __init__(
        self,
        settings: TokenSettings,
        environ: Mapping[str, str] | None = None,
        run: Exec = _exec,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Read ``settings`` at use time; ``environ``, ``run`` and ``clock`` are injectable for tests."""
        self._settings = settings
        self._environ = os.environ if environ is None else environ
        self._run = run
        self._clock = clock
        self._cached: tuple[float, str, str] | None = None  # (expires at, token, source)
        self._lock = asyncio.Lock()
        self.source = ""

    async def token(self) -> str:
        """Return the GitHub token to use ("" when there is none)."""
        if configured := self._settings.get_str("git.token"):
            self.source = "git.token"
            return configured
        if not self._settings.get_bool("git.use_host_credentials"):
            self.source = ""
            return ""
        async with self._lock:
            now = self._clock()
            if self._cached is None or self._cached[0] <= now:
                token, source = await self._lookup()
                self._cached = (now + (FOUND_TTL if token else MISSING_TTL), token, source)
                if source != self.source:
                    logger.info("github_host_credentials", extra={"source": source or "none"})
            _, token, self.source = self._cached
            return token

    def forget(self) -> None:
        """Drop the cached answer (e.g. after the host logged in or out)."""
        self._cached = None

    async def _lookup(self) -> tuple[str, str]:
        for name in ENV_VARS:
            if value := self._environ.get(name, "").strip():
                return value, name
        env = _quiet_env(self._environ)
        code, out = await self._run(["gh", "auth", "token", "--hostname", HOST], None, env)
        if code == 0 and (token := out.decode(errors="replace").strip()):
            return token, "gh"
        code, out = await self._run(["git", "credential", "fill"], f"protocol=https\nhost={HOST}\n\n".encode(), env)
        if code == 0:
            for line in out.decode(errors="replace").splitlines():
                if line.startswith("password=") and (token := line.removeprefix("password=").strip()):
                    return token, "git credential"
        return "", ""

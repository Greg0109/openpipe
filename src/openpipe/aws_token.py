"""
Cached AWS SSO session health, mirroring stackd's ``token_state`` field on ``GET /api/host``.

Unlike stackd (always deployed with a configured CodeArtifact profile), openpipe may have no AWS integration
configured at all, so :class:`AwsTokenChecker` reports ``unknown`` rather than a false ``needs_login`` in that
case -- a merger badge wired to this field must only light up for a host that actually uses AWS and whose
session has expired, never for an unrelated host.
"""

import logging
import time
from pathlib import Path
from typing import Literal

from openpipe.docker_engine import run_capture
from openpipe.env_commands import detect_aws_profile, sync_aws_config
from openpipe.settings_store import SettingsStore


logger = logging.getLogger(__name__)

AwsTokenState = Literal["ok", "needs_login", "unknown"]

DEFAULT_TTL = 60.0
"""Same order as stackd's ``TokenChecker``: merger polls every ~15s, which must not spawn ``aws`` each tick."""


class AwsTokenChecker:
    """
    Checks whether the host has a live AWS SSO session, caching the answer for ``ttl`` seconds.

    Mirrors stackd's ``TokenChecker._sso_alive()``: runs ``aws sts get-caller-identity`` and treats a non-zero
    exit code (expired/missing SSO session) or the ``aws`` binary being absent as ``needs_login``. The profile
    comes from the ``cloud.aws_profile`` setting, falling back to :func:`detect_aws_profile`'s auto-detection
    (the same one ``run_manager``/``aws_login`` already use) when that setting is blank. If the profile is still
    blank *and* the AWS CLI has no profiles configured at all, there is nothing to check -- that's reported as
    ``unknown`` instead of ``needs_login`` so a host with no AWS integration doesn't light up a login badge.
    """

    def __init__(self, settings: SettingsStore, *, home: Path | None = None, ttl: float = DEFAULT_TTL) -> None:
        """Check the profile from ``settings`` (``cloud.aws_profile``), caching the answer for ``ttl`` seconds."""
        self._settings = settings
        self._home = home or Path.home()
        self._ttl = ttl
        self._cached: tuple[float, AwsTokenState] | None = None

    async def state(self, *, force: bool = False) -> AwsTokenState:
        """Return ``ok``, ``needs_login`` or ``unknown``, from cache unless ``force`` or the cache has expired."""
        now = time.monotonic()
        if not force and self._cached and now - self._cached[0] < self._ttl:
            return self._cached[1]
        result = await self._check()
        self._cached = (now, result)
        return result

    async def _check(self) -> AwsTokenState:
        if source := self._settings.get_str("cloud.aws_source_dir"):
            # In the container the real ~/.aws is a read-only mount: pick up a fresh host-side login first.
            try:
                sync_aws_config(Path(source), self._home)
            except OSError as error:
                logger.warning("aws_config_sync_failed", extra={"source": source, "error": str(error)})
        profile = self._settings.get_str("cloud.aws_profile").strip()
        if not profile:
            profile = await detect_aws_profile()
            if not profile and not await self._any_profile_configured():
                return "unknown"
        argv = ["aws", "sts", "get-caller-identity", *(["--profile", profile] if profile else [])]
        code, _out, err = await run_capture(argv)
        if code != 0:
            logger.info("aws_token_needs_login", extra={"profile": profile, "returncode": code, "stderr": err[-500:]})
        return "ok" if code == 0 else "needs_login"

    async def _any_profile_configured(self) -> bool:
        """Whether the AWS CLI is installed and has at least one profile (incl. ``default``) to fall back to."""
        code, out, _err = await run_capture(["aws", "configure", "list-profiles"])
        return code == 0 and bool(out.strip())

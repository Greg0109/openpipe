"""
Optional client for kstack (per-branch Kronis dev stacks, ``kronis/local-dev``) used as a pipeline dependency.

A repository that declares ``kstack: {app: pmo|financial}`` gets a running stack before its jobs start; the stack's
URLs reach the jobs as ``KSTACK_<APP>_URL`` (the frontend) and ``KSTACK_<APP>_<NAME>_URL`` variables, and OpenPipe
deletes the stack afterwards (no purge) when it created it. Everything is best effort and never fails a run:

* the feature is off while ``kstack.endpoints`` / ``kstack.url`` (or ``KSTACK_URL``) are empty; the first endpoint
  answering ``GET /health`` is used;
* a connection error or a 5xx means "kstack unavailable": logged once, the run continues without the stack;
* plain HTTP against the published contract, no kstack code is imported, unknown response fields are ignored.
"""

import logging
import os
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx


logger = logging.getLogger(__name__)

WAIT_SECONDS = 11 * 60  # kstack gives up waiting after 10 minutes and returns the current state
CONNECT_SECONDS = 5.0
PROBE_SECONDS = 3.0
DEFAULT_CONTAINER_HOST = "host.docker.internal"


@dataclass
class KstackLease:
    """A stack OpenPipe asked kstack for; ``created`` is False when it already existed (then it is left running)."""

    instance: dict[str, Any]
    created: bool
    app: str = ""
    env: dict[str, str] = field(default_factory=dict)
    endpoint: str = ""


class KstackClient:
    """Minimal HTTP client for kstack's ``/instances`` API (contract v1 plus the repo_url additions)."""

    def __init__(
        self,
        endpoints: str | list[str],
        token: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
        container_host: str = DEFAULT_CONTAINER_HOST,
    ) -> None:
        """Remember the candidate base URLs (none = disabled), an optional bearer ``token`` and a test ``transport``."""
        raw = [endpoints] if isinstance(endpoints, str) else endpoints
        self.endpoints = [item.strip().rstrip("/") for item in raw if item and item.strip()]
        self.url = self.endpoints[0] if self.endpoints else ""  # the active one once ``resolve`` ran
        self.token = token
        self.container_host = container_host.strip() or DEFAULT_CONTAINER_HOST
        self._transport = transport
        self._unavailable_logged = False

    @classmethod
    def from_settings(cls, settings: Any, transport: httpx.AsyncBaseTransport | None = None) -> "KstackClient":  # noqa: ANN401
        """Build the client from ``kstack.endpoints`` (or the legacy ``kstack.url`` / ``KSTACK_URL``) and the token."""
        endpoints = settings.get_list("kstack.endpoints") or [
            settings.get_str("kstack.url") or os.environ.get("KSTACK_URL", "")
        ]
        return cls(
            endpoints,
            settings.get_str("kstack.token"),
            transport,
            settings.get_str("kstack.container_host") or DEFAULT_CONTAINER_HOST,
        )

    @property
    def enabled(self) -> bool:
        """Whether at least one kstack endpoint is configured."""
        return bool(self.endpoints)

    async def resolve(self) -> str | None:
        """Return the first endpoint whose ``GET /health`` answers 200 (and becomes the active one), else None."""
        for endpoint in self.endpoints:
            self.url = endpoint
            health = await self._request("GET", "/health", read_timeout=PROBE_SECONDS)
            if isinstance(health, dict):
                return endpoint
        return None

    async def acquire(  # noqa: PLR0913
        self,
        app: str,
        *,
        repo_path: str | None = None,
        repo_url: str | None = None,
        branch: str | None = None,
        sha: str | None = None,
        patch: str | None = None,
        run_id: str = "",
    ) -> KstackLease | None:
        """
        Get a running stack for ``app`` (starting it and waiting if needed); None when kstack is unavailable.

        ``repo_url`` (kstack clones it) wins over ``repo_path``. ``created`` comes from the instance ``meta``: the
        idempotent ``POST /instances`` returns the first creator's meta, so only the caller whose ``run`` id is echoed
        owns (and later deletes) the stack. A kstack that does not echo ``meta`` is treated as "not ours".
        """
        if not self.enabled or await self.resolve() is None:
            return None
        meta = {"source": "openpipe", "run": run_id}
        body: dict[str, Any] = {"app": app, "wait": True, "meta": meta}
        if repo_url:
            body["repo_url"] = repo_url
            if sha:
                body["sha"] = sha
            if patch:
                body["patch"] = patch
        elif repo_path:
            body["repo_path"] = repo_path
        else:
            return None
        if branch:
            body["branch"] = branch
        instance = await self._request("POST", "/instances", json=body, read_timeout=WAIT_SECONDS)
        if not isinstance(instance, dict) or "id" not in instance:
            return None
        echoed = instance.get("meta")
        created = bool(run_id) and isinstance(echoed, dict) and echoed.get("run") == run_id
        env = instance_env(app, instance, self.container_host)
        return KstackLease(instance=instance, created=created, app=app, env=env, endpoint=self.url)

    async def release(self, lease: KstackLease) -> None:
        """Delete (without purge) a stack OpenPipe created; stacks that already existed are left alone."""
        if not lease.created or not self.enabled:
            return
        self.url = lease.endpoint or self.url
        await self._request("DELETE", f"/instances/{lease.instance['id']}", params={"purge": "false"})

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        read_timeout: float = 15.0,
    ) -> Any:  # noqa: ANN401
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        timeout = httpx.Timeout(read_timeout, connect=CONNECT_SECONDS)
        try:
            async with httpx.AsyncClient(
                base_url=self.url, timeout=timeout, headers=headers, transport=self._transport
            ) as client:
                response = await client.request(method, path, params=params, json=json)
        except httpx.HTTPError as error:
            self._note_unavailable(str(error) or type(error).__name__)
            return None
        if response.status_code >= httpx.codes.INTERNAL_SERVER_ERROR:
            self._note_unavailable(f"HTTP {response.status_code}")
            return None
        if response.status_code >= httpx.codes.BAD_REQUEST:
            logger.warning(
                "kstack_request_rejected",
                extra={"path": path, "status": response.status_code, "body": response.text[:300]},
            )
            return None
        self._unavailable_logged = False
        if response.status_code == httpx.codes.NO_CONTENT or not response.content:
            return {}
        try:
            return response.json()
        except ValueError:
            return None

    def _note_unavailable(self, reason: str) -> None:
        if not self._unavailable_logged:
            logger.warning("kstack_unavailable", extra={"url": self.url, "reason": reason})
            self._unavailable_logged = True


def container_url(value: str, container_host: str) -> tuple[str, str | None]:
    """
    Rewrite a ``localhost`` / ``*.localhost`` host to ``container_host`` (port kept) for use inside containers.

    Returns ``(url, original_host)``; ``original_host`` is the replaced name (for a ``Host`` header) or None.
    """
    parts = urlsplit(value)
    host = parts.hostname or ""
    if host != "localhost" and not host.endswith(".localhost"):
        return value, None
    netloc = f"{container_host}:{parts.port}" if parts.port else container_host
    return urlunsplit(parts._replace(netloc=netloc)), host


def instance_env(app: str, instance: dict[str, Any], container_host: str = DEFAULT_CONTAINER_HOST) -> dict[str, str]:
    """
    Environment variables for the jobs: ``KSTACK_<APP>_URL`` (frontend), ``KSTACK_<APP>_<NAME>_URL`` per URL.

    Hosts are rewritten to ``container_host``; the original host of ``*.localhost`` URLs is kept in
    ``KSTACK_<APP>_<NAME>_HOST`` (``KSTACK_<APP>_HOST`` for the frontend) so jobs can send it as the ``Host`` header.
    """
    prefix = f"KSTACK_{app.upper()}"
    urls = instance.get("urls")
    env: dict[str, str] = {f"{prefix}_ID": str(instance.get("id", ""))}
    if isinstance(urls, dict):
        for name, value in urls.items():
            if isinstance(value, str) and value:
                key = "".join(ch if ch.isalnum() else "_" for ch in str(name)).upper()
                rewritten, original = container_url(value, container_host)
                env[f"{prefix}_{key}_URL"] = rewritten
                if original and original.endswith(".localhost"):
                    env[f"{prefix}_{key}_HOST"] = original
                if name == "frontend":
                    env[f"{prefix}_URL"] = rewritten
                    if original and original.endswith(".localhost"):
                        env[f"{prefix}_HOST"] = original
    return env

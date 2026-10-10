"""
Optional client for kstack (per-branch Kronis dev stacks, ``kronis/local-dev``) used as a pipeline dependency.

A repository that declares ``kstack: {app: pmo|financial}`` gets a running stack before its jobs start; the stack's
URLs reach the jobs as ``KSTACK_<APP>_URL`` (the frontend) and ``KSTACK_<APP>_<NAME>_URL`` variables, and OpenPipe
deletes the stack afterwards (no purge) when it created it. Everything is best effort and never fails a run:

* the feature is off while ``kstack.url`` (or ``KSTACK_URL``) is empty;
* a connection error or a 5xx means "kstack unavailable": logged once, the run continues without the stack;
* plain HTTP against the published contract, no kstack code is imported, unknown response fields are ignored.
"""

import logging
import os
from dataclasses import dataclass, field
from typing import Any

import httpx


logger = logging.getLogger(__name__)

WAIT_SECONDS = 11 * 60  # kstack gives up waiting after 10 minutes and returns the current state
CONNECT_SECONDS = 5.0


@dataclass
class KstackLease:
    """A stack OpenPipe asked kstack for; ``created`` is False when it already existed (then it is left running)."""

    instance: dict[str, Any]
    created: bool
    app: str = ""
    env: dict[str, str] = field(default_factory=dict)


class KstackClient:
    """Minimal HTTP client for kstack's ``/instances`` API (contract v1)."""

    def __init__(self, url: str, token: str = "", transport: httpx.AsyncBaseTransport | None = None) -> None:
        """Remember the base ``url`` (empty = disabled), an optional bearer ``token`` and a test ``transport``."""
        self.url = url.strip().rstrip("/")
        self.token = token
        self._transport = transport
        self._unavailable_logged = False

    @classmethod
    def from_settings(cls, settings: Any, transport: httpx.AsyncBaseTransport | None = None) -> "KstackClient":  # noqa: ANN401
        """Build the client from ``kstack.url`` / ``kstack.token``; ``KSTACK_URL`` is the fallback for the URL."""
        url = settings.get_str("kstack.url") or os.environ.get("KSTACK_URL", "")
        return cls(url, settings.get_str("kstack.token"), transport)

    @property
    def enabled(self) -> bool:
        """Whether a kstack URL is configured."""
        return bool(self.url)

    async def acquire(self, app: str, repo_path: str, branch: str | None) -> KstackLease | None:
        """Get a running stack for ``app`` (starting it and waiting if needed); None when kstack is unavailable."""
        if not self.enabled:
            return None
        existing = await self._request("GET", "/instances", params={"app": app})
        if existing is None:
            return None
        known = {
            (item.get("repo_path"), item.get("branch"))
            for item in existing
            if isinstance(item, dict) and item.get("app") == app
        }
        body: dict[str, Any] = {"app": app, "repo_path": repo_path, "wait": True}
        if branch:
            body["branch"] = branch
        instance = await self._request("POST", "/instances", json=body, read_timeout=WAIT_SECONDS)
        if not isinstance(instance, dict) or "id" not in instance:
            return None
        created = (instance.get("repo_path"), instance.get("branch")) not in known
        return KstackLease(instance=instance, created=created, app=app, env=instance_env(app, instance))

    async def release(self, lease: KstackLease) -> None:
        """Delete (without purge) a stack OpenPipe created; stacks that already existed are left alone."""
        if not lease.created or not self.enabled:
            return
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


def instance_env(app: str, instance: dict[str, Any]) -> dict[str, str]:
    """Environment variables for the jobs: ``KSTACK_<APP>_URL`` (frontend), ``KSTACK_<APP>_<NAME>_URL`` per URL."""
    prefix = f"KSTACK_{app.upper()}"
    urls = instance.get("urls")
    env: dict[str, str] = {f"{prefix}_ID": str(instance.get("id", ""))}
    if isinstance(urls, dict):
        for name, value in urls.items():
            if isinstance(value, str) and value:
                key = "".join(ch if ch.isalnum() else "_" for ch in str(name)).upper()
                env[f"{prefix}_{key}_URL"] = value
                if name == "frontend":
                    env[f"{prefix}_URL"] = value
    return env

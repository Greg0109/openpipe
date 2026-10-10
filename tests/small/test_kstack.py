"""kstack client: off without a URL, never raises on outages, creator-only release, env variable naming."""

import json
from pathlib import Path

import httpx
import pytest

from openpipe.kstack import KstackClient, instance_env
from openpipe.settings_store import DictSource, SettingsStore


INSTANCE = {
    "id": "pmo-feature-login",
    "app": "pmo",
    "repo_path": "/p/kronis-pmo",
    "branch": "feature/login",
    "status": "running",
    "urls": {"frontend": "http://pmo-feature-login.localhost:3002", "cognito_ui": "http://localhost:9229"},
    "unknown_future_field": {"x": 1},
}


def mock(handler) -> tuple[KstackClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return KstackClient("http://kstack.test/", token="tok", transport=httpx.MockTransport(wrapped)), seen


def test_instance_env_names() -> None:
    assert instance_env("pmo", INSTANCE) == {
        "KSTACK_PMO_ID": "pmo-feature-login",
        "KSTACK_PMO_FRONTEND_URL": "http://pmo-feature-login.localhost:3002",
        "KSTACK_PMO_URL": "http://pmo-feature-login.localhost:3002",
        "KSTACK_PMO_COGNITO_UI_URL": "http://localhost:9229",
    }


@pytest.mark.asyncio
async def test_disabled_without_url(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("KSTACK_URL", raising=False)
    client = KstackClient.from_settings(SettingsStore(DictSource({}), tmp_path / "o.json", {}))
    assert not client.enabled
    assert await client.acquire("pmo", "/p/kronis-pmo", "main") is None


def test_url_from_settings_then_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("KSTACK_URL", "http://env:5200")
    empty = SettingsStore(DictSource({}), tmp_path / "o.json", {})
    assert KstackClient.from_settings(empty).url == "http://env:5200"
    configured = SettingsStore(DictSource({"kstack.url": "http://cfg:5200/"}), tmp_path / "o.json", {})
    assert KstackClient.from_settings(configured).url == "http://cfg:5200"


@pytest.mark.asyncio
async def test_acquire_creates_then_release_deletes() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[])
        if request.method == "POST":
            return httpx.Response(201, json=INSTANCE)
        return httpx.Response(204)

    client, seen = mock(handler)
    lease = await client.acquire("pmo", "/p/kronis-pmo", "feature/login")
    assert lease is not None
    assert lease.created
    post = seen[1]
    assert json.loads(post.content) == {
        "app": "pmo",
        "repo_path": "/p/kronis-pmo",
        "branch": "feature/login",
        "wait": True,
    }
    assert post.headers["authorization"] == "Bearer tok"
    await client.release(lease)
    assert (seen[-1].method, seen[-1].url.path, seen[-1].url.params["purge"]) == (
        "DELETE",
        "/instances/pmo-feature-login",
        "false",
    )


@pytest.mark.asyncio
async def test_existing_instance_is_not_ours_to_delete() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            raise AssertionError("must not delete")
        return httpx.Response(200 if request.method == "GET" else 201, json=[INSTANCE] if request.method == "GET" else INSTANCE)

    client, seen = mock(handler)
    lease = await client.acquire("pmo", "/p/kronis-pmo", "feature/login")
    assert lease is not None
    assert not lease.created
    await client.release(lease)
    assert [r.method for r in seen] == ["GET", "POST"]


@pytest.mark.asyncio
async def test_outages_return_none_and_log_once(caplog: pytest.LogCaptureFixture) -> None:
    for failure in ("connect", "5xx", "4xx"):
        caplog.clear()

        def handler(request: httpx.Request, failure: str = failure) -> httpx.Response:
            if failure == "connect":
                raise httpx.ConnectError("down", request=request)
            return httpx.Response(503 if failure == "5xx" else 422, json={"error": {"code": "invalid_repo"}})

        client, _ = mock(handler)
        assert await client.acquire("pmo", "/p", None) is None
        assert await client.acquire("pmo", "/p", None) is None
        if failure != "4xx":
            assert sum(r.message == "kstack_unavailable" for r in caplog.records) == 1

"""kstack client: off without a URL, never raises on outages, creator-only release, env variable naming."""

import asyncio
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
        "KSTACK_PMO_FRONTEND_URL": "http://host.docker.internal:3002",
        "KSTACK_PMO_FRONTEND_HOST": "pmo-feature-login.localhost",
        "KSTACK_PMO_URL": "http://host.docker.internal:3002",
        "KSTACK_PMO_HOST": "pmo-feature-login.localhost",
        "KSTACK_PMO_COGNITO_UI_URL": "http://host.docker.internal:9229",
    }
    assert instance_env("pmo", INSTANCE, "gw.test")["KSTACK_PMO_URL"] == "http://gw.test:3002"
    assert instance_env("pmo", {"id": "x", "urls": {"backend": "http://10.0.0.5:80/a"}}) == {
        "KSTACK_PMO_ID": "x",
        "KSTACK_PMO_BACKEND_URL": "http://10.0.0.5:80/a",
    }


@pytest.mark.asyncio
async def test_disabled_without_url(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("KSTACK_URL", raising=False)
    client = KstackClient.from_settings(SettingsStore(DictSource({}), tmp_path / "o.json", {}))
    assert not client.enabled
    assert await client.acquire("pmo", repo_path="/p/kronis-pmo", branch="main") is None


def test_url_from_settings_then_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("KSTACK_URL", "http://env:5200")
    empty = SettingsStore(DictSource({}), tmp_path / "o.json", {})
    assert KstackClient.from_settings(empty).url == "http://env:5200"
    configured = SettingsStore(DictSource({"kstack.url": "http://cfg:5200/"}), tmp_path / "o.json", {})
    assert KstackClient.from_settings(configured).url == "http://cfg:5200"


def health_or(handler):
    def wrapped(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return handler(request)

    return wrapped


def echo_meta(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    return httpx.Response(201, json={**INSTANCE, "meta": body["meta"]})


@pytest.mark.asyncio
async def test_acquire_local_path_creates_then_release_deletes() -> None:
    client, seen = mock(health_or(lambda r: echo_meta(r) if r.method == "POST" else httpx.Response(204)))
    lease = await client.acquire("pmo", repo_path="/p/kronis-pmo", branch="feature/login", run_id="r1")
    assert lease is not None
    assert lease.created
    post = seen[1]
    assert json.loads(post.content) == {
        "app": "pmo",
        "repo_path": "/p/kronis-pmo",
        "branch": "feature/login",
        "wait": True,
        "meta": {"source": "openpipe", "run": "r1"},
    }
    assert post.headers["authorization"] == "Bearer tok"
    await client.release(lease)
    assert (seen[-1].method, seen[-1].url.path, seen[-1].url.params["purge"]) == (
        "DELETE",
        "/instances/pmo-feature-login",
        "false",
    )


@pytest.mark.asyncio
async def test_acquire_url_sends_repo_url_sha_and_no_repo_path() -> None:
    client, seen = mock(health_or(echo_meta))
    lease = await client.acquire(
        "pmo", repo_url="https://github.com/o/kronis-pmo.git", branch="b", sha="abc", patch="diff", run_id="r1"
    )
    assert lease is not None
    body = json.loads(seen[1].content)
    assert body["repo_url"] == "https://github.com/o/kronis-pmo.git"
    assert (body["branch"], body["sha"], body["patch"]) == ("b", "abc", "diff")
    assert "repo_path" not in body


@pytest.mark.asyncio
async def test_existing_instance_is_not_ours_to_delete() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            raise AssertionError("must not delete")
        return httpx.Response(201, json={**INSTANCE, "meta": {"source": "merger", "run": "other"}})

    client, seen = mock(health_or(handler))
    lease = await client.acquire("pmo", repo_path="/p/kronis-pmo", branch="feature/login", run_id="r1")
    assert lease is not None
    assert not lease.created
    await client.release(lease)
    assert [r.method for r in seen] == ["GET", "POST"]


@pytest.mark.asyncio
async def test_simultaneous_runs_only_first_creator_owns_the_stack() -> None:
    first = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        first.setdefault("meta", body["meta"])
        return httpx.Response(201, json={**INSTANCE, "meta": first["meta"]})

    client, _ = mock(health_or(handler))
    one, two = await asyncio.gather(
        client.acquire("pmo", repo_path="/p", run_id="r1"), client.acquire("pmo", repo_path="/p", run_id="r2")
    )
    assert one is not None
    assert two is not None
    assert sorted([one.created, two.created]) == [False, True]


@pytest.mark.asyncio
async def test_endpoints_first_healthy_wins_and_release_uses_it() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "dead.test":
            raise httpx.ConnectError("down", request=request)
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return echo_meta(request) if request.method == "POST" else httpx.Response(204)

    client = KstackClient(["http://dead.test", "http://b.test/", "http://c.test"], transport=httpx.MockTransport(handler))
    lease = await client.acquire("pmo", repo_path="/p", run_id="r1")
    assert lease is not None
    assert lease.endpoint == "http://b.test"
    await client.release(lease)
    assert {r.url.host for r in seen[2:]} == {"b.test"}
    assert all(r.url.host != "c.test" for r in seen)


@pytest.mark.asyncio
async def test_all_endpoints_down_returns_none() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    client = KstackClient(["http://a.test", "http://b.test"], transport=httpx.MockTransport(handler))
    assert await client.acquire("pmo", repo_path="/p", run_id="r1") is None


def test_endpoints_and_container_host_from_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("KSTACK_URL", raising=False)
    store = SettingsStore(
        DictSource({"kstack.endpoints": ["http://a:1/", "http://b:2"], "kstack.url": "http://legacy:3"}),
        tmp_path / "o.json",
        {},
    )
    client = KstackClient.from_settings(store)
    assert client.endpoints == ["http://a:1", "http://b:2"]
    assert client.container_host == "host.docker.internal"
    custom = SettingsStore(DictSource({"kstack.container_host": "gw.test"}), tmp_path / "o.json", {})
    assert KstackClient.from_settings(custom).container_host == "gw.test"


@pytest.mark.asyncio
async def test_outages_return_none_and_log_once(caplog: pytest.LogCaptureFixture) -> None:
    for failure in ("connect", "5xx", "4xx"):
        caplog.clear()

        def handler(request: httpx.Request, failure: str = failure) -> httpx.Response:
            if failure == "connect":
                raise httpx.ConnectError("down", request=request)
            return httpx.Response(503 if failure == "5xx" else 422, json={"error": {"code": "invalid_repo"}})

        client, _ = mock(handler)
        assert await client.acquire("pmo", repo_path="/p", run_id="r") is None
        assert await client.acquire("pmo", repo_path="/p", run_id="r") is None
        if failure != "4xx":
            assert sum(r.message == "kstack_unavailable" for r in caplog.records) == 1

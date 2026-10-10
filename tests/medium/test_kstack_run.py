"""A repository declaring ``kstack: {app}`` gets a stack before the jobs and loses it afterwards (mocked kstack)."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from openpipe.models import Repository, RunSource
from openpipe.run_manager import RunSpec
from openpipe.services import Services
from tests.fakes import FakeRunner
from tests.medium.conftest import GITHUB_WORKFLOW


@pytest.fixture
def project(projects: Path) -> Path:
    root = projects / "kronis-pmo"
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yml").write_text(GITHUB_WORKFLOW)
    return root


def repo(project: Path, **kwargs: object) -> Repository:
    return Repository(id="pmo", name="pmo", kind="local", path=str(project), kstack={"app": "pmo"}, **kwargs)  # type: ignore[arg-type]


async def finished(services: Services, run_id: str) -> None:
    for _ in range(400):
        run = services.db.get_run(run_id)
        if run and run.status in {"success", "failed", "error", "cancelled"}:
            return
        await asyncio.sleep(0.05)
    message = "run did not finish"
    raise AssertionError(message)


def kstack_mock(calls: list[tuple[str, str]], *, existing: bool = False, status: str = "running", down: bool = False):
    instance = {
        "id": "pmo-main",
        "app": "pmo",
        "repo_path": "x",
        "branch": "main",
        "status": status,
        "urls": {"frontend": "http://pmo-main.localhost:3002", "backend": "http://localhost:8002"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if down:
            raise httpx.ConnectError("down", request=request)
        if request.method == "GET":
            return httpx.Response(200, json=[instance] if existing else [])
        if request.method == "POST":
            body = json.loads(request.content)
            instance.update(repo_path=body["repo_path"], branch=body.get("branch"))
            return httpx.Response(201, json=instance)
        return httpx.Response(204)

    return httpx.MockTransport(handler)


async def run_once(services: Services, project: Path, transport: httpx.MockTransport | None, url: str = "http://k:5200"):
    fake = FakeRunner("github")
    services.runners["github"] = fake
    services.settings._source._values["kstack.url"] = url  # noqa: SLF001
    services.run_manager.kstack_transport = transport
    await services.run_manager.start()
    spec = RunSpec(source=RunSource(kind="local", path=str(project)), repository=repo(project))
    run = await services.run_manager.enqueue(spec)
    await finished(services, run.id)
    await services.run_manager.stop()
    return fake


async def test_stack_env_reaches_jobs_and_stack_is_deleted(services: Services, project: Path) -> None:
    calls: list[tuple[str, str]] = []
    fake = await run_once(services, project, kstack_mock(calls))
    env = fake.requests[0].env
    assert env["KSTACK_PMO_URL"] == "http://pmo-main.localhost:3002"
    assert env["KSTACK_PMO_BACKEND_URL"] == "http://localhost:8002"
    assert calls == [("GET", "/instances"), ("POST", "/instances"), ("DELETE", "/instances/pmo-main")]


async def test_preexisting_stack_is_kept(services: Services, project: Path) -> None:
    calls: list[tuple[str, str]] = []
    # the mock reports an instance for the same repo_path/branch only after POST, so mark it as already known
    transport = kstack_mock(calls, existing=True)
    original = project
    fake = FakeRunner("github")
    services.runners["github"] = fake
    services.settings._source._values["kstack.url"] = "http://k:5200"  # noqa: SLF001
    services.run_manager.kstack_transport = httpx.MockTransport(lambda request: _existing(request, transport, original, calls))
    await services.run_manager.start()
    run = await services.run_manager.enqueue(RunSpec(source=RunSource(kind="local", path=str(project)), repository=repo(project)))
    await finished(services, run.id)
    await services.run_manager.stop()
    assert ("DELETE", "/instances/pmo-main") not in calls
    assert "KSTACK_PMO_URL" in fake.requests[0].env


def _existing(request: httpx.Request, _transport, project: Path, calls: list[tuple[str, str]]) -> httpx.Response:
    calls.append((request.method, request.url.path))
    instance = {
        "id": "pmo-main",
        "app": "pmo",
        "repo_path": str(project),
        "branch": None,
        "status": "running",
        "urls": {"frontend": "http://pmo-main.localhost:3002"},
    }
    if request.method == "GET":
        return httpx.Response(200, json=[instance])
    return httpx.Response(201, json=instance)


async def test_kstack_down_never_fails_the_run(services: Services, project: Path) -> None:
    calls: list[tuple[str, str]] = []
    fake = await run_once(services, project, kstack_mock(calls, down=True))
    assert not any(key.startswith("KSTACK_") for key in fake.requests[0].env)
    assert all(method == "GET" for method, _ in calls)
    assert [run.status for run in services.db.all_runs()] == ["success"]


async def test_feature_off_without_url(services: Services, project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KSTACK_URL", raising=False)
    calls: list[tuple[str, str]] = []
    fake = await run_once(services, project, kstack_mock(calls), url="")
    assert calls == []
    assert not any(key.startswith("KSTACK_") for key in fake.requests[0].env)


async def test_failed_stack_exposes_no_env_but_is_cleaned_up(services: Services, project: Path) -> None:
    calls: list[tuple[str, str]] = []
    fake = await run_once(services, project, kstack_mock(calls, status="failed"))
    assert not any(key.startswith("KSTACK_") for key in fake.requests[0].env)
    assert calls[-1] == ("DELETE", "/instances/pmo-main")

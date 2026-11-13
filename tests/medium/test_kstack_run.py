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
from tests.git_helpers import git, make_repo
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


def kstack_mock(
    calls: list[tuple[str, str]],
    *,
    existing: bool = False,
    status: str = "running",
    down: bool = False,
    bodies: list[dict] | None = None,
):
    """``existing`` = another caller created the instance first (its meta is echoed, not ours)."""
    instance = {
        "id": "pmo-main",
        "app": "pmo",
        "branch": "main",
        "status": status,
        "urls": {"frontend": "http://pmo-main.localhost:3002", "backend": "http://localhost:8002"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if down:
            raise httpx.ConnectError("down", request=request)
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.method == "POST":
            body = json.loads(request.content)
            if bodies is not None:
                bodies.append(body)
            meta = {"source": "merger", "run": "x"} if existing else body["meta"]
            return httpx.Response(201, json={**instance, "meta": meta})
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
    bodies: list[dict] = []
    fake = await run_once(services, project, kstack_mock(calls, bodies=bodies))
    env = fake.requests[0].env
    assert env["KSTACK_PMO_URL"] == "http://host.docker.internal:3002"
    assert env["KSTACK_PMO_HOST"] == "pmo-main.localhost"
    assert env["KSTACK_PMO_BACKEND_URL"] == "http://host.docker.internal:8002"
    assert calls == [("GET", "/health"), ("POST", "/instances"), ("DELETE", "/instances/pmo-main")]
    assert bodies[0]["repo_path"] == str(project)
    assert "repo_url" not in bodies[0]
    assert bodies[0]["meta"]["source"] == "openpipe"
    assert bodies[0]["meta"]["run"]


async def test_preexisting_stack_is_kept(services: Services, project: Path) -> None:
    calls: list[tuple[str, str]] = []
    fake = await run_once(services, project, kstack_mock(calls, existing=True))
    assert ("DELETE", "/instances/pmo-main") not in calls
    assert "KSTACK_PMO_URL" in fake.requests[0].env


async def test_url_source_sends_repo_url_branch_and_sha(services: Services, tmp_path: Path) -> None:
    origin = make_repo(tmp_path / "origin", {".github/workflows/ci.yml": GITHUB_WORKFLOW})
    sha = git(origin, "rev-parse", "HEAD")
    fake = FakeRunner("github")
    services.runners["github"] = fake
    services.settings._source._values["kstack.url"] = "http://k:5200"  # noqa: SLF001
    services.settings._source._values["kstack.container_host"] = "gw.test"  # noqa: SLF001
    bodies: list[dict] = []
    services.run_manager.kstack_transport = kstack_mock([], bodies=bodies)
    await services.run_manager.start()
    repository = Repository(id="o", name="o", kind="git", url=str(origin), kstack={"app": "pmo"})
    spec = RunSpec(source=RunSource(kind="git", url=str(origin), ref="main"), repository=repository)
    run = await services.run_manager.enqueue(spec)
    await finished(services, run.id)
    await services.run_manager.stop()
    assert bodies[0]["repo_url"] == str(origin)
    assert (bodies[0]["branch"], bodies[0]["sha"]) == ("main", sha)
    assert "repo_path" not in bodies[0]
    assert fake.requests[0].env["KSTACK_PMO_URL"] == "http://gw.test:3002"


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

"""API behaviour not covered by the feature files: fs browser, SSE, git-backed endpoints, app lifespan."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openpipe import app as app_module
from openpipe.api.events import _global_stream, _run_stream
from openpipe.api.stats import compute_stats
from openpipe.events import BusEvent
from openpipe.models import Run, RunSource
from openpipe.services import Services
from tests.fakes import FakeRunner
from tests.git_helpers import commit, make_repo
from tests.medium.conftest import GITHUB_WORKFLOW, wait_for_run
from tests.medium.test_sources_git import WORKFLOW


def test_fs_browse_lists_directories_below_the_root(client: TestClient, projects: Path) -> None:
    (projects / "a" / ".github" / "workflows").mkdir(parents=True)
    (projects / "a" / ".github" / "workflows" / "ci.yml").write_text(GITHUB_WORKFLOW)
    (projects / "b").mkdir()
    (projects / ".hidden").mkdir()
    (projects / "file.txt").write_text("x")
    outside = projects.parent / "outside"
    outside.mkdir()
    (projects / "escape").symlink_to(outside)
    body = client.get("/api/fs/browse").json()
    assert body["path"] == str(projects)
    assert body["parent"] is None
    assert [(e["name"], e["has_pipeline"]) for e in body["entries"]] == [("a", True), ("b", False)]
    child = client.get("/api/fs/browse", params={"path": str(projects / "a")}).json()
    assert child["parent"] == str(projects)
    assert client.get("/api/fs/browse", params={"path": "/etc"}).status_code == 403


def test_fs_browse_with_several_roots(client: TestClient, services: Services, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    roots = [*services.settings.get_list("paths.local_roots"), str(other), str(tmp_path / "missing")]
    services.settings.patch({"paths.local_roots": roots})
    body = client.get("/api/fs/browse").json()
    assert body["path"] == ""
    assert len(body["entries"]) == 2


def test_stats_are_aggregated() -> None:
    today = datetime(2026, 1, 15, tzinfo=UTC)
    runs = [
        Run(
            id="1",
            number=1,
            source=RunSource(kind="local"),
            provider="github",
            status="success",
            duration_seconds=10,
            created_at="2026-01-15T10:00:00.000Z",
        ),
        Run(
            id="2",
            number=2,
            source=RunSource(kind="local"),
            provider="github",
            status="failed",
            duration_seconds=20,
            created_at="2026-01-14T10:00:00.000Z",
        ),
        Run(
            id="3",
            number=3,
            source=RunSource(kind="local"),
            provider="github",
            status="error",
            created_at="2026-01-14T11:00:00.000Z",
        ),
        Run(
            id="4",
            number=4,
            source=RunSource(kind="local"),
            provider="github",
            status="running",
            created_at="2026-01-01T00:00:00.000Z",
        ),
        Run(id="5", number=5, source=RunSource(kind="local"), provider="github", status="queued"),
    ]
    stats = compute_stats(runs, today)
    assert stats.total_runs == 5
    assert stats.success_rate == pytest.approx(1 / 3)
    assert stats.avg_duration_seconds == 15
    assert (stats.running, stats.queued) == (1, 1)
    assert len(stats.by_day) == 14
    assert [(d.date, d.success, d.failed) for d in stats.by_day[-2:]] == [("2026-01-14", 0, 2), ("2026-01-15", 1, 0)]
    assert compute_stats([], today).avg_duration_seconds is None


async def test_global_and_run_streams(services: Services) -> None:
    await services.run_manager.start()
    stream = _global_stream(services)
    assert await anext(stream) == ": connected\n\n"
    waiter = asyncio.create_task(anext(stream))
    await asyncio.sleep(0.05)
    services.run_manager.bus.publish(BusEvent("run", "r1", {"id": "r1"}))
    assert "event: run" in await waiter
    await stream.aclose()
    assert services.run_manager.bus.subscriber_count == 0

    run = Run(id="live", number=1, source=RunSource(kind="local"), provider="github", status="running")
    services.db.save_run(run)
    live = _run_stream(services, "live", 0)
    assert "event: run" in await anext(live)
    waiter = asyncio.create_task(anext(live))
    await asyncio.sleep(0.05)
    bus = services.run_manager.bus
    bus.publish(BusEvent("log", "live", {"seq": 1, "text": "a"}))
    assert "event: log" in await waiter
    bus.publish(BusEvent("log", "live", {"seq": 1, "text": "dup"}))  # replayed seq is skipped
    bus.publish(BusEvent("end", "live", {"status": "success"}))
    assert "event: end" in await anext(live)
    with pytest.raises(StopAsyncIteration):
        await anext(live)


def test_git_backed_repository_endpoints(client: TestClient, tmp_path: Path) -> None:
    origin = make_repo(tmp_path / "origin", WORKFLOW)
    created = client.post("/api/repositories", json={"url": f"file://{origin}", "branches": ["main"]})
    assert created.status_code == 201, created.text
    repo_id = created.json()["id"]
    sync = client.post(f"/api/repositories/{repo_id}/sync").json()
    assert sync["branches"] == ["main"]
    branches = client.get(f"/api/repositories/{repo_id}/branches").json()
    assert branches[0]["commit"]["author"] == "Ada"
    commit(origin, "x.txt")
    pipeline = client.get(f"/api/repositories/{repo_id}/pipeline", params={"ref": "main"}).json()
    assert pipeline["workflows"][0]["name"] == "CI"
    detected = client.post("/api/detect", json={"url": f"file://{origin}"}).json()
    assert detected["provider"] == "github"
    assert client.post("/api/detect", json={}).status_code == 422
    assert client.post("/api/detect", json={"url": "x", "path": "y"}).status_code == 422
    patched = client.patch(f"/api/repositories/{repo_id}", json={"branches": ["dev"]}).json()
    assert patched["branches"] == ["dev"]
    assert client.patch("/api/repositories/none", json={}).status_code == 404
    assert client.patch(f"/api/repositories/{repo_id}", json={"url": "nope"}).status_code == 422


def test_run_via_git_url_end_to_end_with_fake_runner(client: TestClient, services: Services, tmp_path: Path) -> None:
    services.runners["github"] = FakeRunner("github")
    origin = make_repo(tmp_path / "origin", WORKFLOW)
    created = client.post("/api/runs", json={"url": f"file://{origin}", "ref": "main"})
    assert created.status_code == 202
    run_id = created.json()["id"]
    run = wait_for_run(client, run_id)
    assert run["status"] == "success", run
    assert run["commit"]["email"] == "ada@example.com"
    assert run["source"]["branch"] == "main"  # a branch ref is the run's branch
    assert not services.sources.run_dir(run_id).exists()  # checkout cleaned up

    sha = run["commit"]["sha"]
    by_sha = client.post("/api/runs", json={"url": f"file://{origin}", "ref": sha, "branch": "feature/x"})
    assert by_sha.json()["source"]["branch"] == "feature/x"  # a sha run says which branch it is about
    assert wait_for_run(client, by_sha.json()["id"])["status"] == "success"


def test_validation_errors_are_plain_detail_strings(client: TestClient) -> None:
    response = client.post("/api/repositories", json={"branches": "oops"})
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)


def test_lifespan_builds_services_when_none_given(services: Services, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_module, "build_services", lambda *_a, **_k: services)
    with TestClient(app_module.create_app(enable_watcher=True)) as client:
        assert client.get("/alive").status_code == 204
        assert client.get("/api/setup/status").json()["steps"]["git"] is True
        assert json.dumps(client.get("/api/system").json())


def test_frontend_serves_index_for_client_routes(services: Services, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>spa</html>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    monkeypatch.setattr(app_module, "FRONTEND_DIR", dist)
    with TestClient(app_module.create_app(services=services, enable_watcher=False)) as spa:
        assert spa.get("/").text == "<html>spa</html>"
        assert spa.get("/runs/abc").text == "<html>spa</html>"  # deep link / reload
        assert spa.get("/assets/app.js").text == "console.log(1)"
        assert spa.get("/assets/missing.js").status_code == 404
        assert spa.get("/api/nope").status_code == 404
        assert spa.get("/alive").status_code == 204


def test_debug_endpoint_and_run_resources(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_docker(*_args: object, **_kwargs: object) -> list[object]:
        return []

    monkeypatch.setattr("openpipe.api.debug.container_stats", no_docker)
    monkeypatch.setattr("openpipe.api.debug.disk_usage", no_docker)
    body = client.get("/api/debug").json()
    assert set(body) == {"engine", "disk", "containers", "host", "runs", "totals"}
    assert body["host"]["cpu_count"] >= 1
    assert body["totals"]["runs"] == 0
    assert client.get("/api/runs/missing/resources").status_code == 404


STEP_PLAN_WORKFLOW = """\
on: [push]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Install
        run: echo install
      - name: Unit tests
        run: pytest
      - name: Coverage
        run: echo coverage
"""


def _step_plan_project(projects: Path) -> Path:
    root = projects / "plans"
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yml").write_text(STEP_PLAN_WORKFLOW)
    return root


def test_a_run_can_replace_and_skip_steps_of_a_job(
    client: TestClient, projects: Path, fake_runners: dict[str, FakeRunner]
) -> None:
    root = _step_plan_project(projects)
    plan = {"job": "ci.yml/test", "skip": ["Coverage"], "commands": {"Unit tests": "pytest tests/small/test_x.py"}}

    created = client.post("/api/runs", json={"path": str(root), "job": "test", "step_plans": [plan]})

    assert created.status_code == 202
    run = wait_for_run(client, created.json()["id"])
    assert run["status"] == "success"
    logs = " ".join(line["text"] for line in client.get(f"/api/runs/{run['id']}/logs").json())
    assert "Step plan for ci.yml/test" in logs
    assert "pytest tests/small/test_x.py" in logs


def test_a_step_plan_naming_an_unknown_step_fails_the_run_and_lists_the_real_steps(
    client: TestClient, projects: Path, fake_runners: dict[str, FakeRunner]
) -> None:
    root = _step_plan_project(projects)
    plan = {"job": "ci.yml/test", "commands": {"Typo": "echo x"}}

    created = client.post("/api/runs", json={"path": str(root), "job": "test", "step_plans": [plan]})

    run = wait_for_run(client, created.json()["id"])
    assert run["status"] == "error"
    assert "no step named 'Typo'" in run["error"]
    assert "Install, Unit tests, Coverage" in run["error"]
    assert fake_runners["github"].requests == []


def test_step_plans_are_refused_for_gitlab_pipelines(
    client: TestClient, projects: Path, fake_runners: dict[str, FakeRunner]
) -> None:
    root = projects / "gl"
    root.mkdir()
    (root / ".gitlab-ci.yml").write_text("stages: [build]\nbuild-job:\n  stage: build\n  script: [echo hi]\n")

    created = client.post("/api/runs", json={"path": str(root), "step_plans": [{"job": "build-job", "skip": ["x"]}]})

    run = wait_for_run(client, created.json()["id"])
    assert run["status"] == "error"
    assert "only supported for GitHub" in run["error"]


def test_an_upload_run_rejects_malformed_step_plans(client: TestClient, projects: Path) -> None:
    root = _step_plan_project(projects)
    from openpipe.uploads import pack_tree

    response = client.post(
        "/api/runs/upload",
        data={"step_plans": "{not json"},
        files={"archive": ("tree.tar.gz", pack_tree(root), "application/gzip")},
    )

    assert response.status_code == 422
    assert "step_plans" in response.json()["detail"]


def test_system_reports_the_host_and_its_load(client: TestClient, services: Services) -> None:
    for number, status in enumerate(("running", "preparing", "queued", "queued", "success"), start=1):
        services.db.save_run(
            Run(
                id=str(number),
                number=number,
                source=RunSource(kind="local"),
                provider="github",
                status=status,
                created_at=f"2026-01-15T10:00:0{number}.000Z",
            )
        )
    body = client.get("/api/system").json()
    assert body["host"]["hostname"]
    assert body["host"]["cpu_count"] >= 1
    assert body["load"]["running"] == 2
    assert body["load"]["queued"] == 2
    assert body["load"]["max_concurrent_runs"] >= 1


def test_branch_of_prefers_the_given_branch_and_never_takes_a_sha() -> None:
    from openpipe.api.runs import branch_of  # noqa: PLC0415

    assert branch_of("feature/x", "abc1234") == "feature/x"
    assert branch_of(None, "refs/heads/main") == "main"
    assert branch_of(None, "abc1234def") is None
    assert branch_of(None, None) is None

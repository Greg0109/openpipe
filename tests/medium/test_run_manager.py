"""Run manager edge cases: timeout, recovery, pruning, cancellation of queued runs, job selection."""

import asyncio
from pathlib import Path

import pytest

from openpipe.errors import ConflictError, NotFoundError
from openpipe.models import (
    Repository,
    PipelineDefinition,
    PipelineJob,
    ResourceSample,
    ResourceSummary,
    Run,
    RunSource,
    WorkflowInfo,
)
from openpipe.runners.base import Emit, RunRequest, RunResult
from openpipe.run_manager import RunSpec, duration_between, fallback_event, scoped_workflows, select_jobs
from openpipe.services import Services
from tests.fakes import FakeRunner
from tests.medium.conftest import GITHUB_WORKFLOW


@pytest.fixture
def project(projects: Path) -> Path:
    root = projects / "demo"
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yml").write_text(GITHUB_WORKFLOW)
    return root


def spec(project: Path, **kwargs: object) -> RunSpec:
    return RunSpec(source=RunSource(kind="local", path=str(project)), **kwargs)  # type: ignore[arg-type]


async def finished(services: Services, run_id: str) -> Run:
    for _ in range(400):
        run = services.db.get_run(run_id)
        if run and run.status in {"success", "failed", "skipped", "error", "cancelled"}:
            return run
        await asyncio.sleep(0.05)
    message = "run did not finish"
    raise AssertionError(message)


async def test_timeout_marks_error_and_cancels_runner(
    services: Services, settings_values: dict[str, object], project: Path
) -> None:
    fake = FakeRunner("github", outcome="hang")
    services.runners["github"] = fake
    services.settings._source._values["runner.run_timeout_minutes"] = 0  # noqa: SLF001
    await services.run_manager.start()
    run = await services.run_manager.enqueue(spec(project))
    done = await finished(services, run.id)
    assert done.status == "error"
    assert "timed out" in (done.error or "")
    await services.run_manager.stop()


async def test_a_skipped_no_deps_run_records_both_warnings_on_the_run_itself(services: Services, project: Path) -> None:
    """
    `Run.warnings` must carry the same "warning: ..." lines the log stream gets, not only the log - so a caller
    (e.g. merger) can show the real reason a run was skipped without parsing log text for it. ``test`` needs
    ``build`` in the fixture workflow (GITHUB_WORKFLOW), so selecting it alone with ``no_deps`` leaves that need
    unmet (the "no_deps runs only the selected jobs..." warning); the FakeRunner's "skipped" outcome then settles
    the run as skipped without any job ever running (the "no job ran for event..." warning).
    """
    services.runners["github"] = FakeRunner("github", outcome="skipped")
    await services.run_manager.start()
    run = await services.run_manager.enqueue(spec(project, job="test", no_deps=True))
    done = await finished(services, run.id)
    assert done.status == "skipped"
    assert len(done.warnings) == 2
    assert "no_deps runs only the selected jobs" in done.warnings[0]
    assert "build" in done.warnings[0]
    assert "no job ran for event" in done.warnings[1]
    await services.run_manager.stop()


async def test_cancelling_a_queued_run_and_concurrency_limit(services: Services, project: Path) -> None:
    services.runners["github"] = FakeRunner("github", outcome="hang")
    services.settings._source._values["runner.max_concurrent_runs"] = 1  # noqa: SLF001
    await services.run_manager.start()
    first = await services.run_manager.enqueue(spec(project))
    second = await services.run_manager.enqueue(spec(project))
    await asyncio.sleep(0.5)
    assert services.db.get_run(second.id).status == "queued"  # type: ignore[union-attr]
    cancelled = await services.run_manager.cancel(second.id)
    assert cancelled.status == "cancelled"
    await services.run_manager.cancel(first.id)
    assert (await finished(services, first.id)).status == "cancelled"
    with pytest.raises(NotFoundError):
        await services.run_manager.cancel("missing")
    with pytest.raises(NotFoundError):
        await services.run_manager.retry("missing")
    with pytest.raises(NotFoundError):
        services.run_manager.delete("missing")
    await services.run_manager.stop()


async def test_active_runs_cannot_be_deleted_and_stop_interrupts(services: Services, project: Path) -> None:
    services.runners["github"] = FakeRunner("github", outcome="hang")
    await services.run_manager.start()
    run = await services.run_manager.enqueue(spec(project))
    await asyncio.sleep(0.5)
    with pytest.raises(ConflictError):
        services.run_manager.delete(run.id)
    await services.run_manager.stop()
    stopped = services.db.get_run(run.id)
    assert stopped is not None
    assert (stopped.status, stopped.error) == ("error", "interrupted")


async def test_startup_recovers_interrupted_runs(services: Services, project: Path) -> None:
    ghost = Run(id="ghost", number=1, source=RunSource(kind="local", path="/x"), provider="github", status="running")
    services.db.save_run(ghost)
    leftover = services.sources.run_dir("old")
    leftover.mkdir(parents=True)
    await services.run_manager.start()
    recovered = services.db.get_run("ghost")
    assert recovered is not None
    assert (recovered.status, recovered.error) == ("error", "interrupted")
    assert not leftover.exists()
    await services.run_manager.start(recover=False)  # leaves other processes' runs alone


async def test_pruning_keeps_the_newest_runs(services: Services, project: Path) -> None:
    services.runners["github"] = FakeRunner("github")
    services.settings._source._values["runner.keep_runs"] = 2  # noqa: SLF001
    await services.run_manager.start()
    ids = []
    for _ in range(4):
        run = await services.run_manager.enqueue(spec(project))
        await finished(services, run.id)
        ids.append(run.id)
    await asyncio.sleep(0.2)
    remaining = {r.id for r in services.db.all_runs()}
    assert remaining == set(ids[-2:])
    assert not services.logs.path(ids[0]).exists()
    await services.run_manager.stop()


async def test_workflow_and_job_selection_reach_the_runner(services: Services, project: Path) -> None:
    fake = FakeRunner("github")
    services.runners["github"] = fake
    await services.run_manager.start()
    run = await services.run_manager.enqueue(spec(project, workflow="ci.yml", job="test", event="push"))
    done = await finished(services, run.id)
    assert [j.id for j in done.jobs] == ["ci.yml/test"]
    assert fake.requests[0].workflows == ["ci.yml"]
    assert fake.requests[0].job == "test"
    assert fake.requests[0].platform_image == "alpine:3.20"
    await services.run_manager.stop()


async def test_env_commands_feed_the_runner_environment(services: Services, project: Path) -> None:
    fake = FakeRunner("github")
    services.runners["github"] = fake
    await services.run_manager.start()
    repo = Repository(
        id="demo",
        name="demo",
        kind="local",
        path=str(project),
        env={"B": "static"},
        env_commands=["echo export A=from-command; echo B=from-command", "exit 1"],
    )
    run = await services.run_manager.enqueue(spec(project, repository=repo))
    await finished(services, run.id)
    assert fake.requests[0].env == {"A": "from-command", "B": "static"}
    await services.run_manager.stop()


async def test_missing_runner_is_an_error(services: Services, project: Path) -> None:
    services.runners.clear()
    await services.run_manager.start()
    run = await services.run_manager.enqueue(spec(project))
    done = await finished(services, run.id)
    assert done.status == "error"
    assert "no runner" in (done.error or "")
    await services.run_manager.stop()


def test_fallback_event_when_nothing_matches() -> None:
    github = PipelineDefinition(
        provider="github",
        workflows=[
            WorkflowInfo(name="A", file=".github/workflows/a.yml", events=["workflow_dispatch", "pull_request"]),
            WorkflowInfo(name="B", file=".github/workflows/b.yml", events=["schedule"]),
        ],
    )
    assert fallback_event(github, [], "push") == "pull_request"
    assert fallback_event(github, ["b.yml"], "push") == "schedule"
    assert fallback_event(github, [], "pull_request") is None
    assert fallback_event(PipelineDefinition(provider="gitlab"), [], "push") is None


def test_an_explicit_job_scopes_the_event_to_its_own_workflow() -> None:
    github = PipelineDefinition(
        provider="github",
        workflows=[
            WorkflowInfo(name="B", file=".github/workflows/build.yml", events=["push"]),
            WorkflowInfo(name="CI", file=".github/workflows/ci.yml", events=["pull_request"]),
        ],
        jobs=[PipelineJob(id="build.yml/x", name="x", stage="B"), PipelineJob(id="ci.yml/lint", name="lint", stage="CI")],
    )
    assert scoped_workflows(github, [], "ci.yml/lint") == ["ci.yml"]
    assert scoped_workflows(github, [], "lint") == ["ci.yml"]
    assert scoped_workflows(github, ["b.yml"], "lint") == ["b.yml"]
    assert scoped_workflows(github, [], None) == []
    assert fallback_event(github, ["ci.yml"], "push") == "pull_request"
    assert fallback_event(github, [], "push") is None  # why the scope is needed


def test_select_jobs_and_durations() -> None:
    github = PipelineDefinition(
        provider="github",
        workflows=[
            WorkflowInfo(name="CI", file=".github/workflows/ci.yml", events=["push"]),
            WorkflowInfo(name="Nightly", file=".github/workflows/n.yml", events=["schedule"]),
        ],
        jobs=[
            PipelineJob(id="ci.yml/a", name="a", stage="CI"),
            PipelineJob(id="n.yml/b", name="b", stage="Nightly"),
        ],
    )
    assert [j.id for j in select_jobs(github, [], None, "push")] == ["ci.yml/a"]
    assert [j.id for j in select_jobs(github, ["n.yml"], None, "push")] == ["n.yml/b"]
    assert select_jobs(github, [], "zzz", "push") == []
    gitlab = PipelineDefinition(
        provider="gitlab",
        jobs=[
            PipelineJob(id="build", name="build", stage="build"),
            PipelineJob(id="test", name="test", stage="test", needs=["build"]),
            PipelineJob(id="lint", name="lint", stage="test"),
            PipelineJob(id="never", name="never", stage="test", when="never"),
        ],
    )
    assert [j.id for j in select_jobs(gitlab, [], None, "push")] == ["build", "test", "lint"]
    assert [j.id for j in select_jobs(gitlab, [], "test", "push")] == ["build", "test"]
    assert [j.id for j in select_jobs(gitlab, ["lint"], None, "push")] == ["lint"]
    assert [j.id for j in select_jobs(gitlab, [], "test", "push", with_needs=False)] == ["test"]
    assert duration_between(None, "x") is None
    assert duration_between("2026-01-01T00:00:00.000Z", "2026-01-01T00:00:02.500Z") == 2.5


async def test_run_where_every_job_is_skipped_explains_why(services: Services, project: Path) -> None:
    services.runners["github"] = FakeRunner("github", outcome="skipped")
    await services.run_manager.start()
    run = await services.run_manager.enqueue(spec(project, event="push"))
    done = await finished(services, run.id)
    assert done.status == "skipped"
    logs = " ".join(line.text for line in services.logs.read(run.id))
    assert "no job ran for event 'push'" in logs
    await services.run_manager.stop()


async def test_no_deps_warns_about_needs_that_do_not_run(services: Services, project: Path) -> None:
    (project / ".github" / "workflows" / "ci.yml").write_text(
        "on: push\njobs:\n  changes:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        "  test:\n    needs: changes\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
    )
    services.runners["github"] = FakeRunner("github")
    await services.run_manager.start()
    run = await services.run_manager.enqueue(spec(project, job="test", no_deps=True))
    await finished(services, run.id)
    logs = " ".join(line.text for line in services.logs.read(run.id))
    assert "ci.yml/test needs ci.yml/changes" in logs
    await services.run_manager.stop()


async def test_event_no_workflow_declares_falls_back(services: Services, project: Path) -> None:
    services.runners["github"] = FakeRunner("github")
    await services.run_manager.start()
    run = await services.run_manager.enqueue(spec(project, event="pull_request"))
    done = await finished(services, run.id)
    assert done.event == "push"
    logs = " ".join(line.text for line in services.logs.read(run.id))
    assert "no workflow is triggered by event 'pull_request'" in logs
    await services.run_manager.stop()


class StubSampler:
    """Deterministic stand-in for the docker stats sampler."""

    def __init__(self, host: str, label: str | None) -> None:
        self.label = label
        self.samples = [ResourceSample(t=0, cpu_percent=40, memory_bytes=5_000_000, containers=1)]

    async def run(self) -> None:
        await asyncio.sleep(3600)

    def summary(self) -> ResourceSummary:
        return ResourceSummary(peak_memory_bytes=5_000_000, peak_cpu_percent=40, avg_cpu_percent=40, samples=1)


async def test_run_records_resource_usage(services: Services, project: Path) -> None:
    services.runners["github"] = FakeRunner("github")
    services.run_manager.sampler_factory = StubSampler  # type: ignore[assignment]
    await services.run_manager.start()
    run = await services.run_manager.enqueue(spec(project))
    done = await finished(services, run.id)
    assert done.resources is not None
    assert done.resources.peak_memory_bytes == 5_000_000
    stored = services.run_manager.resources(run.id)
    assert stored.live is False
    assert stored.samples[0].cpu_percent == 40
    services.run_manager.delete(run.id)
    assert services.run_manager.resources(run.id).samples == []
    await services.run_manager.stop()


class WorkflowSpy(FakeRunner):
    """Remembers the workflow text the runner is about to execute."""

    seen = ""

    async def execute(self, request: RunRequest, emit: Emit) -> RunResult:
        self.seen = (request.checkout / ".github" / "workflows" / "ci.yml").read_text()
        return await super().execute(request, emit)


async def test_node_is_mounted_for_container_jobs(services: Services, project: Path, tmp_path: Path) -> None:
    (project / ".github" / "workflows" / "ci.yml").write_text(
        "name: CI\non: push\njobs:\n  lint:\n    container: python:3.13\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - run: echo hi\n"
    )
    spy = WorkflowSpy("github")
    services.runners["github"] = spy
    node = tmp_path / "node"

    async def provider(_directory: Path, _version: str) -> Path:
        return node

    services.run_manager.node_provider = provider
    await services.run_manager.start()
    run = await services.run_manager.enqueue(spec(project))
    await finished(services, run.id)
    assert f"-v {node}:/usr/local/bin/node:ro" in spy.seen
    assert "node" not in (project / ".github" / "workflows" / "ci.yml").read_text()
    await services.run_manager.stop()


async def test_node_is_skipped_without_container_jobs(services: Services, project: Path) -> None:
    spy = WorkflowSpy("github")
    services.runners["github"] = spy
    await services.run_manager.start()
    run = await services.run_manager.enqueue(spec(project))
    await finished(services, run.id)
    assert "/usr/local/bin/node" not in spy.seen
    await services.run_manager.stop()


def test_several_chosen_jobs_scope_and_select_together() -> None:
    github = PipelineDefinition(
        provider="github",
        workflows=[WorkflowInfo(name="CI", file=".github/workflows/ci.yml", events=["push"])],
        jobs=[
            PipelineJob(id="ci.yml/lint", name="lint", stage="CI"),
            PipelineJob(id="ci.yml/test", name="test", stage="CI"),
            PipelineJob(id="ci.yml/deploy", name="deploy", stage="CI"),
        ],
    )
    chosen = ["ci.yml/lint", "ci.yml/test"]
    assert scoped_workflows(github, [], chosen) == ["ci.yml"]
    assert [j.id for j in select_jobs(github, ["ci.yml"], chosen, "push")] == chosen  # `deploy` is not part of it


async def test_a_run_with_several_jobs_is_one_run_and_retry_keeps_the_selection(services: Services, project: Path) -> None:
    services.runners["github"] = FakeRunner("github", outcome="success")
    await services.run_manager.start()
    run = await services.run_manager.enqueue(spec(project, jobs=["ci.yml/lint", "ci.yml/test"]))
    assert run.selected_jobs == ["ci.yml/lint", "ci.yml/test"] and run.job is None
    await finished(services, run.id)
    again = await services.run_manager.retry(run.id)
    assert again.selected_jobs == run.selected_jobs
    single = await services.run_manager.enqueue(spec(project, jobs=["ci.yml/lint"]))
    assert single.job == "ci.yml/lint" and single.selected_jobs == []  # one job keeps the existing single-job path
    await services.run_manager.stop()


async def test_runs_of_one_origin_never_overlap_even_below_the_concurrency_limit(services: Services, project: Path) -> None:
    services.runners["github"] = FakeRunner("github", outcome="hang")
    services.settings._source._values["runner.max_concurrent_runs"] = 2  # noqa: SLF001
    await services.run_manager.start()
    first = await services.run_manager.enqueue(spec(project))
    second = await services.run_manager.enqueue(spec(project))
    await asyncio.sleep(0.5)
    assert services.db.get_run(first.id).status == "running"  # type: ignore[union-attr]
    assert services.db.get_run(second.id).status == "queued"  # type: ignore[union-attr]
    await services.run_manager.cancel(first.id)
    await asyncio.sleep(0.5)
    assert services.db.get_run(second.id).status == "running"  # type: ignore[union-attr]
    await services.run_manager.stop()


class FlakyRunner(FakeRunner):
    """Fails the first ``failures`` executions, then succeeds."""

    def __init__(self, provider: str, failures: int, outcome: str = "failed") -> None:
        super().__init__(provider, outcome=outcome)  # type: ignore[arg-type]
        self.failures = failures
        self.flaky_outcome = outcome

    async def execute(self, request, emit):  # noqa: ANN001, ANN201
        self.outcome = self.flaky_outcome if len(self.requests) < self.failures else "success"
        return await super().execute(request, emit)


async def test_failed_run_is_retried_inside_the_same_run(services: Services, project: Path) -> None:
    fake = FlakyRunner("github", failures=2)
    services.runners["github"] = fake
    services.settings._source._values["runner.retries"] = 2  # noqa: SLF001
    await services.run_manager.start()
    run = await services.run_manager.enqueue(spec(project))
    done = await finished(services, run.id)
    assert done.status == "success"
    assert done.attempt == 3
    assert len(fake.requests) == 3
    await services.run_manager.stop()


async def test_retries_are_capped_and_error_status_is_retried(services: Services, project: Path) -> None:
    fake = FlakyRunner("github", failures=99, outcome="error")
    services.runners["github"] = fake
    services.settings._source._values["runner.retries"] = 1  # noqa: SLF001
    await services.run_manager.start()
    run = await services.run_manager.enqueue(spec(project))
    done = await finished(services, run.id)
    assert done.status == "error"
    assert done.attempt == 2
    assert len(fake.requests) == 2
    await services.run_manager.stop()


async def test_timeout_and_default_settings_do_not_retry(services: Services, project: Path) -> None:
    hang = FakeRunner("github", outcome="hang")
    services.runners["github"] = hang
    services.settings._source._values["runner.retries"] = 3  # noqa: SLF001
    services.settings._source._values["runner.run_timeout_minutes"] = 0  # noqa: SLF001
    await services.run_manager.start()
    timed_out = await finished(services, (await services.run_manager.enqueue(spec(project))).id)
    assert timed_out.status == "error"
    assert timed_out.attempt == 1
    services.settings._source._values["runner.retries"] = 0  # noqa: SLF001
    services.settings._source._values["runner.run_timeout_minutes"] = 5  # noqa: SLF001
    failing = FakeRunner("github", outcome="failed")
    services.runners["github"] = failing
    done = await finished(services, (await services.run_manager.enqueue(spec(project))).id)
    assert done.status == "failed"
    assert len(failing.requests) == 1
    await services.run_manager.stop()


async def test_fail_fast_cancels_the_rest_of_the_run_when_a_job_fails(services: Services, project: Path) -> None:
    fake = FakeRunner("github", outcome="failed_continue")
    services.runners["github"] = fake
    services.settings._source._values["runner.fail_fast"] = True  # noqa: SLF001
    await services.run_manager.start()
    run = await services.run_manager.enqueue(spec(project))
    done = await finished(services, run.id)
    assert done.status == "failed"
    assert fake.cancelled
    assert done.jobs[0].status == "failed"
    assert all(job.status == "cancelled" for job in done.jobs[1:])
    await services.run_manager.stop()


async def test_without_fail_fast_the_runner_is_left_running_after_a_job_fails(services: Services, project: Path) -> None:
    fake = FakeRunner("github", outcome="failed_continue")
    services.runners["github"] = fake
    services.settings._source._values["runner.run_timeout_minutes"] = 0  # noqa: SLF001
    await services.run_manager.start()
    run = await services.run_manager.enqueue(spec(project))
    done = await finished(services, run.id)
    assert done.status == "error"  # ended by the timeout, not by fail fast
    await services.run_manager.stop()

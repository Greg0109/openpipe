"""Runners executed against fake ``act`` / ``gitlab-ci-local`` binaries replaying captured output."""

import asyncio
import os
import stat
from pathlib import Path

import pytest

from openpipe.docker_engine import probe_docker, run_capture, tool_version
from openpipe.models import PipelineDefinition, PipelineJob, WorkflowInfo
from openpipe.runners import cleanup
from openpipe.runners.act import ActRunner
from openpipe.runners.base import JobUpdate, Output, RunnerEvent, RunRequest
from openpipe.runners.gitlab_ci_local import GitlabCiLocalRunner, seed_pipeline_iid
from openpipe.runners.process import stream_process, terminate


def script(directory: Path, name: str, body: str) -> Path:
    path = directory / name
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


@pytest.fixture
def bin_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "bin"
    directory.mkdir()
    monkeypatch.setenv("PATH", f"{directory}:{os.environ['PATH']}")
    return directory


@pytest.fixture
def docker_calls(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    calls: list[list[str]] = []

    async def fake(argv: list[str], env: dict[str, str] | None = None, limit: float = 0) -> tuple[int, str, str]:
        calls.append(argv)
        return 0, ("abc def\n" if argv[1] in {"ps", "volume"} and "ls" in argv or argv[1] == "ps" else ""), ""

    monkeypatch.setattr(cleanup, "run_capture", fake)
    return calls


def collect(events: list[RunnerEvent]):
    return lambda event: events.append(event)


async def test_act_runner_replays_output_and_cleans_containers(
    tmp_path: Path, bin_dir: Path, fixtures_dir: Path, docker_calls: list[list[str]]
) -> None:
    script(
        bin_dir,
        "act",
        f'echo "$@" > {tmp_path}/argv; cat {fixtures_dir}/output/act_failure.jsonl; echo "Error: Job failed" >&2; exit 1\n',
    )
    definition = PipelineDefinition(provider="github", workflows=[WorkflowInfo(name="F", file=".github/workflows/f.yml")])
    request = RunRequest(
        run_id="r1",
        checkout=tmp_path,
        definition=definition,
        env={"SECRET": "s3cret"},
        github_token="tok",
        workflows=["f.yml", "g.yml"],
        job="boom",
        platform_image="alpine:3.20",
    )
    events: list[RunnerEvent] = []
    result = await ActRunner().execute(request, collect(events))
    assert result.exit_code == 1
    assert result.stderr_tail[-1] == "Error: Job failed"
    assert ("f.yml/boom", "failed") in [(e.job, e.status) for e in events if isinstance(e, JobUpdate)]
    argv = (tmp_path / "argv").read_text()
    assert "s3cret" not in argv
    assert "-W .github/workflows/g.yml" in argv
    assert any(call[:3] == ["docker", "rm", "-f"] for call in docker_calls)


async def test_act_runner_job_with_file_prefix(tmp_path: Path, bin_dir: Path, docker_calls: list[list[str]]) -> None:
    script(bin_dir, "act", f'echo "$@" > {tmp_path}/argv\n')
    request = RunRequest(run_id="r", checkout=tmp_path, definition=PipelineDefinition(provider="github"), job="ci.yml/build")
    result = await ActRunner().execute(request, lambda _e: None)
    assert result.exit_code == 0
    argv = (tmp_path / "argv").read_text()
    assert "-W .github/workflows/ci.yml" in argv
    assert "-j build" in argv


async def test_gitlab_runner_replays_output(
    tmp_path: Path, bin_dir: Path, fixtures_dir: Path, docker_calls: list[list[str]]
) -> None:
    out = "\n".join(
        line[2:] for line in (fixtures_dir / "output/gitlab_failure.txt").read_text().splitlines() if line.startswith("O|")
    )
    err = "\n".join(
        line[2:] for line in (fixtures_dir / "output/gitlab_failure.txt").read_text().splitlines() if line.startswith("E|")
    )
    (tmp_path / "out.txt").write_text(out + "\n")
    (tmp_path / "err.txt").write_text(err + "\n")
    script(
        bin_dir,
        "gitlab-ci-local",
        f'echo "$@" > {tmp_path}/argv; cp "$VARS" {tmp_path}/vars 2>/dev/null; cat {tmp_path}/out.txt; cat {tmp_path}/err.txt >&2; exit 1\n',
    )
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    definition = PipelineDefinition(provider="gitlab", jobs=[PipelineJob(id="build-job", name="build-job", stage="build")])
    request = RunRequest(
        run_id="g1",
        checkout=checkout,
        definition=definition,
        env={"TOKEN": "abc"},
        job="build-job",
        scratch_dir=tmp_path / "scratch",
        docker_host="unix:///x.sock",
    )
    events: list[RunnerEvent] = []
    result = await GitlabCiLocalRunner().execute(request, collect(events))
    assert result.exit_code == 1
    assert ("build-job", "failed") in [(e.job, e.status) for e in events if isinstance(e, JobUpdate)]
    argv = (tmp_path / "argv").read_text()
    assert "--needs" in argv
    assert "abc" not in argv
    assert not (tmp_path / "scratch" / "g1.vars.yml").exists()  # secrets file removed
    assert (checkout / ".gitlab-ci-local" / "state.yml").is_file()
    assert any("volume" in call for call in docker_calls)


def test_seed_pipeline_iid_is_unique(tmp_path: Path) -> None:
    first = seed_pipeline_iid(tmp_path / "a")
    second = seed_pipeline_iid(tmp_path / "b")
    assert first != second


async def test_stream_process_separates_streams_and_reports_exit(tmp_path: Path) -> None:
    lines: list[tuple[str, str]] = []
    code = await stream_process(
        ["bash", "-c", "echo out; echo err >&2; exit 3"], tmp_path, dict(os.environ), lambda s, t: lines.append((s, t))
    )
    assert code == 3
    assert sorted(lines) == [("stderr", "err"), ("stdout", "out")]


async def test_cancel_kills_the_whole_process_group(tmp_path: Path) -> None:
    marker = tmp_path / "child.pid"
    cmd = f"sleep 300 & echo $! > {marker}; wait"
    task = asyncio.create_task(stream_process(["bash", "-c", cmd], tmp_path, dict(os.environ), lambda _s, _t: None))
    for _ in range(100):
        if marker.exists() and marker.read_text().strip():
            break
        await asyncio.sleep(0.05)
    pid = int(marker.read_text())
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


async def test_terminate_escalates_to_sigkill(tmp_path: Path) -> None:
    proc = await asyncio.create_subprocess_exec(
        "bash", "-c", "trap '' TERM; while true; do sleep 1; done", start_new_session=True
    )
    await asyncio.sleep(0.3)
    await terminate(proc, grace=0.3)
    assert proc.returncode is not None
    await terminate(proc)  # already finished


async def test_cleanup_helpers_issue_docker_commands(docker_calls: list[list[str]]) -> None:
    assert await cleanup.remove_containers("", "label=x=1") == 2
    await cleanup.remove_gitlab_resources("tcp://h", 42)
    assert any(call[:2] == ["docker", "ps"] for call in docker_calls)


async def test_run_capture_and_tool_version(bin_dir: Path) -> None:
    code, _, _ = await run_capture(["definitely-not-a-binary"])
    assert code == 127
    code, _, err = await run_capture(["bash", "-c", "sleep 5"], limit=0.2)
    assert (code, "timed out" in err) == (124, True)
    script(bin_dir, "faketool", 'echo "faketool version 1.2.3"\n')
    assert await tool_version("faketool") == "1.2.3"
    script(bin_dir, "brokentool", "exit 1\n")
    assert await tool_version("brokentool") is None
    assert await tool_version("nonexistent-tool-xyz") is None


async def test_probe_docker_variants(bin_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script(bin_dir, "docker", 'echo \'{"Client":{"Version":"29"},"Server":{"Version":"29.8.1"}}\'\n')
    info = await probe_docker("socket")
    assert (info.available, info.version, info.mode) == (True, "29.8.1", "socket")
    script(bin_dir, "docker", 'echo \'{"Client":{"Version":"29"}}\'; echo "Cannot connect to the Docker daemon" >&2; exit 1\n')
    info = await probe_docker("dind")
    assert info.available is False
    assert "Cannot connect" in (info.error or "")
    script(bin_dir, "docker", "echo not json\n")
    assert (await probe_docker()).available is False
    script(bin_dir, "docker", "echo boom >&2; exit 1\n")
    assert "boom" in ((await probe_docker()).error or "")
    monkeypatch.setenv("PATH", str(bin_dir))
    (bin_dir / "docker").unlink()
    assert "not found" in ((await probe_docker()).error or "")


async def test_act_runner_runs_several_chosen_jobs_as_one_run_one_pass_each(
    tmp_path: Path, bin_dir: Path, docker_calls: list[list[str]]
) -> None:
    script(bin_dir, "act", f'echo "$@" >> {tmp_path}/argv; case "$*" in *"-j test"*) exit 1;; esac\n')
    request = RunRequest(
        run_id="r",
        checkout=tmp_path,
        definition=PipelineDefinition(provider="github"),
        jobs=["ci.yml/lint", "ci.yml/test", "other.yml/typecheck"],
    )
    result = await ActRunner().execute(request, lambda _e: None)
    passes = (tmp_path / "argv").read_text().splitlines()
    assert len(passes) == 3  # every pass runs, even after `test` failed
    assert "-W .github/workflows/ci.yml" in passes[0] and "-j lint" in passes[0]
    assert "-j test" in passes[1]
    assert "-W .github/workflows/other.yml" in passes[2] and "-j typecheck" in passes[2]
    assert result.exit_code == 1  # one failed pass fails the run

"""Runner for GitHub Actions workflows using ``act --json``."""

import json
import logging
import os
from collections.abc import Callable
from pathlib import Path

from openpipe.models import PipelineDefinition, Provider
from openpipe.runners.base import Emit, JobUpdate, Output, RunnerEvent, RunRequest, RunResult, StepUpdate
from openpipe.runners.cleanup import remove_containers
from openpipe.runners.process import stream_process


logger = logging.getLogger(__name__)

PLATFORM_LABELS = ("ubuntu-latest", "ubuntu-24.04", "ubuntu-22.04", "ubuntu-20.04")
CONTAINER_LABEL = "openpipe.run"
_NOISE_PREFIXES = ("  \U0001f433",)  # docker pull/create/run/exec lines
_JOB_RESULTS = {"success": "success", "failure": "failed", "skipped": "skipped", "cancelled": "cancelled"}
_STEP_RESULTS = {"success": "success", "failure": "failed", "skipped": "skipped", "cancelled": "cancelled"}
_MAIN_STAGE = "Main"


class ActParser:
    """Turns ``act --json`` lines into runner events (pure, unit tested against captured output)."""

    def __init__(self, resolve_job: Callable[[str, str], str]) -> None:
        """``resolve_job(workflow_name, job_id)`` maps act's naming to the pipeline job id."""
        self._resolve = resolve_job
        self._seen: set[str] = set()

    @classmethod
    def for_definition(cls, definition: PipelineDefinition) -> "ActParser":
        """Build a parser resolving job ids through ``definition``'s workflows."""
        files = {w.name: Path(w.file).name for w in definition.workflows}

        def resolve(workflow: str, job_id: str) -> str:
            file = files.get(workflow)
            return f"{file}/{job_id}" if file else job_id

        return cls(resolve)

    def feed(self, stream: str, line: str) -> list[RunnerEvent]:
        """Parse one output line; non JSON lines are passed through as plain output."""
        if stream == "stderr" or not line.startswith("{"):
            return [Output(None, "stderr" if stream == "stderr" else "stdout", line)] if line.strip() else []
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            return [Output(None, "stdout", line)]
        return self._event(data)

    def _event(self, data: dict) -> list[RunnerEvent]:
        job_id = data.get("jobID")
        message = str(data.get("msg", ""))
        if not job_id:
            level = data.get("level")
            return [Output(None, "stderr" if level in {"error", "fatal"} else "system", message)] if message else []
        workflow = str(data.get("job", "")).rsplit("/", 1)[0].strip()
        job = self._resolve(workflow, str(job_id))
        events: list[RunnerEvent] = []
        if job not in self._seen:
            self._seen.add(job)
            events.append(JobUpdate(job, "running"))
        step = data.get("step")
        stage = data.get("stage")
        if data.get("raw_output"):
            events.append(Output(job, "stdout", message.rstrip("\n")))
            return events
        if "jobResult" in data:
            events.append(JobUpdate(job, _JOB_RESULTS.get(str(data["jobResult"]), "failed")))
        elif "stepResult" in data and stage == _MAIN_STAGE and step:
            seconds = data.get("executionTime")
            events.append(
                StepUpdate(
                    job,
                    str(step),
                    _STEP_RESULTS.get(str(data["stepResult"]), "failed"),
                    round(seconds / 1e9, 3) if isinstance(seconds, int | float) else None,
                )
            )
        elif message.startswith("⭐ Run Main ") and step:
            events.append(StepUpdate(job, str(step), "running"))
        if message and not message.startswith(_NOISE_PREFIXES):
            level = data.get("level")
            events.append(Output(job, "stderr" if level in {"error", "fatal"} else "system", message.rstrip("\n")))
        return events


def workflow_target(name: str) -> str:
    """Return the path (relative to the checkout) of a workflow selected by file name."""
    return name if "/" in name else f".github/workflows/{name}"


_ENV_ESCAPES = (("\\", "\\\\"), ('"', '\\"'), ("$", "\\$"), ("\r", ""), ("\n", "\\n"))


def format_env_file(env: dict[str, str]) -> str:
    """Render ``env`` as an act ``--env-file`` (dotenv, double-quoted so backslash, quote, ``$``, newline survive)."""
    lines = []
    for name, value in env.items():
        for old, new in _ENV_ESCAPES:
            value = value.replace(old, new)  # noqa: PLW2901
        lines.append(f'{name}="{value}"')
    return "\n".join(lines) + "\n"


def build_args(request: RunRequest, workflow: str | None, job: str | None, env_file: Path | None = None) -> list[str]:
    """
    Build the ``act`` argument vector.

    Values never appear here: ``env_file`` (a private file, ``--env-file``) carries the job environment and secrets are
    passed by *name* with their values in the process environment. (``--env NAME`` alone would set an empty value, and
    ``-s NAME`` with an empty value makes act prompt on a terminal and fail, so empty values are not passed as secrets.)
    """
    args = ["act", request.event or "push", "--json", "--rm"]
    if workflow:
        args += ["-W", workflow_target(workflow)]
    if job:
        args += ["-j", job]
    if request.platform_image:
        for label in PLATFORM_LABELS:
            args += ["-P", f"{label}={request.platform_image}"]
    args += ["--container-options", f"--label {CONTAINER_LABEL}={request.run_id}"]
    if env_file:
        args += ["--env-file", str(env_file)]
    for name, value in request.env.items():
        if value:
            args += ["-s", name]
    if request.github_token:
        args += ["-s", "GITHUB_TOKEN"]
    return [*args, *request.extra_args]


class ActRunner:
    """Executes ``.github/workflows`` with nektos/act."""

    provider: Provider = "github"

    def _passes(self, request: RunRequest) -> list[tuple[str | None, str | None]]:
        """
        Return the ``(workflow file, job)`` act invocations of one run, in order.

        Several chosen jobs = ONE run: one ``act -j`` pass per job (act takes a single ``-j``). Every pass runs even
        after a failure, so the run reports everything that broke.
        """
        job = request.job
        targets: list[str | None] = list(request.workflows) or [None]
        if job and "/" in job:
            file, _, job = job.rpartition("/")
            targets = [file]
        if request.jobs:
            return [self._split_job(chosen, targets) for chosen in request.jobs]
        return [(target, job) for target in targets]

    @staticmethod
    def _split_job(chosen: str, targets: list[str | None]) -> tuple[str | None, str | None]:
        """Split ``file.yml/job`` into ``(file, job)``; a bare name keeps the run's workflow scope."""
        if "/" in chosen:
            file, _, name = chosen.rpartition("/")
            return file, name
        return (targets[0] if len(targets) == 1 else None), chosen

    async def execute(self, request: RunRequest, emit: Emit) -> RunResult:
        """Run each selected workflow file (or the whole directory) sequentially."""
        parser = ActParser.for_definition(request.definition)
        tail: list[str] = []

        def on_line(stream: str, line: str) -> None:
            for event in parser.feed(stream, line):
                emit(event)
                if isinstance(event, Output) and event.stream == "stderr":
                    tail.append(event.text)
                    del tail[:-10]

        env = dict(os.environ)
        env.update(request.env)
        if request.github_token:
            env["GITHUB_TOKEN"] = request.github_token
        if request.docker_host:
            env["DOCKER_HOST"] = request.docker_host
        passes = self._passes(request)
        exit_code = 0
        env_file: Path | None = None
        if request.env and request.scratch_dir:
            request.scratch_dir.mkdir(parents=True, exist_ok=True)
            env_file = request.scratch_dir / f"{request.run_id}.env"
            env_file.touch(mode=0o600)
            env_file.write_text(format_env_file(request.env), encoding="utf-8")
        try:
            for target, name in passes:
                code = await stream_process(build_args(request, target, name, env_file), request.checkout, env, on_line)
                exit_code = exit_code or code
        finally:
            if env_file:
                env_file.unlink(missing_ok=True)
            await remove_containers(request.docker_host, f"label={CONTAINER_LABEL}={request.run_id}")
        return RunResult(exit_code, tail)

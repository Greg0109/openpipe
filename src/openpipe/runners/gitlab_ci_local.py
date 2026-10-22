"""Runner for ``.gitlab-ci.yml`` using gitlab-ci-local."""

import logging
import os
import random
import re
from pathlib import Path

import yaml

from openpipe.models import JobStatus, Provider
from openpipe.runners.base import Emit, JobUpdate, Output, RunnerEvent, RunRequest, RunResult, StepUpdate
from openpipe.runners.cleanup import remove_gitlab_resources
from openpipe.runners.process import stream_process


logger = logging.getLogger(__name__)

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_SUMMARY = re.compile(r"^ (PASS|FAIL|WARN) {2}(\S.*?)\s*$")
_FINISHED = re.compile(r"^finished in [\d.]+ ?(?:ms|s|m|h)(?: [\d.]+ ?(?:ms|s|m|h))*(?:\s+(FAIL|WARN)\b.*)?\s*$")


def summary_status(word: str) -> JobStatus:
    """Map the PASS/WARN/FAIL word of the summary to a job status (WARN = allowed failure)."""
    return "failed" if word == "FAIL" else "success"


class GitlabParser:
    """Turns gitlab-ci-local output (``<job> <message>`` lines) into runner events."""

    def __init__(self, job_names: list[str]) -> None:
        """``job_names`` are the known job ids, matched longest first (names may contain spaces)."""
        self._names = sorted(job_names, key=len, reverse=True)
        self._started: set[str] = set()
        self._step: dict[str, str] = {}
        self._finished: set[str] = set()
        self._summary = False

    def _match(self, line: str) -> tuple[str, str] | None:
        for name in self._names:
            if line.startswith(name) and line[len(name) : len(name) + 1] in {" ", ""}:
                return name, line[len(name) :].strip()
        return None

    def _close_step(self, job: str, status: str) -> list[RunnerEvent]:
        step = self._step.pop(job, None)
        return [StepUpdate(job, step, status)] if step else []  # type: ignore[arg-type]

    def feed(self, stream: str, raw: str) -> list[RunnerEvent]:  # noqa: C901
        """Parse one output line from stdout/stderr."""
        line = _ANSI.sub("", raw).rstrip()
        out_stream = "stderr" if stream == "stderr" else "stdout"
        if not line.strip():
            return []
        summary = _SUMMARY.match(line)
        if summary:
            self._summary = True
            job = summary.group(2).strip()
            if job in self._names:
                events: list[RunnerEvent] = self._close_step(job, summary_status(summary.group(1)))
                events.append(JobUpdate(job, summary_status(summary.group(1))))
                return events
            return []
        if self._summary and line.lstrip().startswith(">"):
            return []  # failing job output is repeated after the summary
        matched = self._match(line)
        if matched is None:
            return [Output(None, out_stream, line)]
        job, rest = matched
        events = []
        if job not in self._started:
            self._started.add(job)
            events.append(JobUpdate(job, "running"))
        if rest.startswith("starting "):
            events.append(Output(job, "system", rest))
        elif rest.startswith("$ "):
            events.extend(self._close_step(job, "success"))
            self._step[job] = rest[2:].strip()
            events.append(StepUpdate(job, rest[2:].strip(), "running"))
            events.append(Output(job, out_stream, rest))
        elif rest.startswith("> "):
            events.append(Output(job, out_stream, rest[2:]))
        elif (finished := _FINISHED.match(rest)) is not None:
            failed = finished.group(1) == "FAIL"
            events.extend(self._close_step(job, "failed" if failed else "success"))
            events.append(JobUpdate(job, "failed" if failed else "success"))
            self._finished.add(job)
            events.append(Output(job, "system", rest))
        else:
            events.append(Output(job, out_stream, rest))
        return events


def build_args(request: RunRequest, variables_file: Path | None) -> list[str]:
    """Build the gitlab-ci-local argument vector (run with the checkout as the process cwd, hence ``--cwd .``)."""
    args = ["gitlab-ci-local", "--cwd", ".", "--no-color", "--pull-policy", "if-not-present"]
    if variables_file:
        args += ["--variables-file", str(variables_file)]
    names = list(request.jobs) or ([request.job] if request.job else [])
    if request.workflows and not names:
        names = list(request.workflows)
    if names:
        args += names if request.no_deps else [*names, "--needs"]
    return [*args, *request.extra_args]


def seed_pipeline_iid(checkout: Path) -> int:
    """Seed gitlab-ci-local's per-directory pipeline counter so docker volume names are unique per run."""
    iid = random.SystemRandom().randint(10_000, 9_000_000)
    state = checkout / ".gitlab-ci-local" / "state.yml"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text("---\n" + yaml.safe_dump({"pipelineIid": iid}), encoding="utf-8")
    return iid + 1  # the tool increments before use


class GitlabCiLocalRunner:
    """Executes ``.gitlab-ci.yml`` with gitlab-ci-local."""

    provider: Provider = "gitlab"

    async def execute(self, request: RunRequest, emit: Emit) -> RunResult:
        """Run the pipeline (or the selected job with its needs, unless ``no_deps``)."""
        parser = GitlabParser([job.id for job in request.definition.jobs])
        tail: list[str] = []

        def on_line(stream: str, line: str) -> None:
            for event in parser.feed(stream, line):
                emit(event)
                if isinstance(event, Output) and event.stream == "stderr" and event.job is None:
                    tail.append(event.text)
                    del tail[:-10]

        env = dict(os.environ)
        env.update(request.env)
        if request.docker_host:
            env["DOCKER_HOST"] = request.docker_host
        variables_file: Path | None = None
        if request.env and request.scratch_dir:
            request.scratch_dir.mkdir(parents=True, exist_ok=True)
            variables_file = request.scratch_dir / f"{request.run_id}.vars.yml"
            variables_file.touch(mode=0o600)
            variables_file.write_text(yaml.safe_dump(dict(request.env)), encoding="utf-8")
        iid = seed_pipeline_iid(request.checkout)
        try:
            code = await stream_process(build_args(request, variables_file), request.checkout, env, on_line)
        finally:
            await remove_gitlab_resources(request.docker_host, iid)
            if variables_file:
                variables_file.unlink(missing_ok=True)
        return RunResult(code, tail)

"""Runner for GitHub Actions workflows using ``act --json``."""

import contextlib
import json
import logging
import os
import re
from collections.abc import Callable
from pathlib import Path

import yaml

from openpipe.errors import SourceError
from openpipe.models import PipelineDefinition, Provider
from openpipe.runners.base import Emit, JobUpdate, Output, RunnerEvent, RunRequest, RunResult, StepUpdate
from openpipe.runners.cleanup import remove_containers
from openpipe.runners.process import stream_process
from openpipe.runners.pull_request import (
    PULL_REQUEST_EVENTS,
    PullRequest,
    describe,
    pull_request_event,
    standalone_git,
    uses_paths_filter,
)
from openpipe.workflow_steps import assume_needs_succeeded, job_closure, keep_jobs


logger = logging.getLogger(__name__)

PLATFORM_LABELS = ("ubuntu-latest", "ubuntu-24.04", "ubuntu-22.04", "ubuntu-20.04")
# Ubuntu runner labels in a `runs-on:` value, whether a plain label, a quoted one or one inside a list.
_UBUNTU_LABEL = re.compile(r"\bubuntu-[A-Za-z0-9][A-Za-z0-9._-]*")
_RUNS_ON = re.compile(r"^\s*runs-on\s*:(.*)$", re.MULTILINE)
# act's notice for a job whose runner label has no image mapped; captures the label.
_UNSUPPORTED_PLATFORM = re.compile(r"Skipping unsupported platform.*?-P\s+([^=\s`'\"]+)=")
CONTAINER_LABEL = "openpipe.run"
# docker pull/create/run/exec lines, and act's "Using docker host '...', and daemon socket '...'" notice (one per pass)
_NOISE_PREFIXES = ("  \U0001f433", "Using docker host ")
_JOB_RESULTS = {"success": "success", "failure": "failed", "skipped": "skipped", "cancelled": "cancelled"}
_STEP_RESULTS = {"success": "success", "failure": "failed", "skipped": "skipped", "cancelled": "cancelled"}
_MAIN_STAGE = "Main"
_Pass = tuple[str | None, str | None]  # (workflow file, job)
_NEEDS_CONTEXT = re.compile(r"\bneeds\.")
_MIN_MERGE = 2  # jobs of one workflow file from which a single filtered pass beats one pass per job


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
        """
        Parse one output line; non JSON lines are passed through as plain output.

        act logs its own notices (``Using docker host ...``) as JSON on STDERR too, so JSON is parsed on both streams:
        otherwise every such info line would show as a raw red error line.
        """
        plain = "stderr" if stream == "stderr" else "stdout"
        if not line.startswith("{"):
            return [Output(None, plain, line)] if line.strip() else []
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            return [Output(None, plain, line)]
        if not isinstance(data, dict):
            return [Output(None, plain, line)]
        return self._event(data)

    def _event(self, data: dict) -> list[RunnerEvent]:
        job_id = data.get("jobID")
        message = str(data.get("msg", ""))
        if not job_id:
            if not message or message.startswith(_NOISE_PREFIXES):
                return []
            level = data.get("level")
            return [Output(None, "stderr" if level in {"error", "fatal"} else "system", message)]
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


def job_env(env: dict[str, str]) -> dict[str, str]:
    """
    Add git's ``safe.directory = *`` (through its env config) to the job environment unless the pipeline sets its own.

    The checkout belongs to the service user while steps run as root in the container, so git (and tools such as
    ``diff-quality``) would refuse it with "detected dubious ownership".
    """
    if "GIT_CONFIG_COUNT" in env:
        return env
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "safe.directory", "GIT_CONFIG_VALUE_0": "*", **env}


def format_env_file(env: dict[str, str]) -> str:
    """Render ``env`` as an act ``--env-file`` (dotenv, double-quoted so backslash, quote, ``$``, newline survive)."""
    lines = []
    for name, value in env.items():
        for old, new in _ENV_ESCAPES:
            value = value.replace(old, new)  # noqa: PLW2901
        lines.append(f'{name}="{value}"')
    return "\n".join(lines) + "\n"


def build_args(
    request: RunRequest,
    workflow: str | None,
    job: str | None,
    env_file: Path | None = None,
    event_file: Path | None = None,
    *,
    local_git: bool = False,
) -> list[str]:
    """
    Build the ``act`` argument vector.

    Values never appear here: ``env_file`` (a private file, ``--env-file``) carries the job environment and secrets are
    passed by *name* with their values in the process environment. (``--env NAME`` alone would set an empty value, and
    ``-s NAME`` with an empty value makes act prompt on a terminal and fail, so empty values are not passed as secrets.)
    ``event_file`` is the synthetic event payload. ``local_git`` binds the checkout into the job containers (act only
    copies it for ``actions/checkout``, and jobs like paths-filter's have none) and blanks ``github.token`` so actions
    that would call the GitHub API for the (synthetic) pull request fall back to git.
    """
    args = ["act", request.event or "push", "--json", "--rm"]
    if workflow:
        args += ["-W", workflow_target(workflow)]
    if job:
        args += ["-j", job]
    if request.platform_image:
        for label in platform_labels(request.checkout):
            args += ["-P", f"{label}={request.platform_image}"]
    options = f"--label {CONTAINER_LABEL}={request.run_id} {request.container_options}"
    args += ["--container-options", options.strip()]
    if env_file:
        args += ["--env-file", str(env_file)]
    if event_file:
        args += ["--eventpath", str(event_file)]
    return [*args, *_secret_args(request, local_git=local_git), *request.extra_args]


def platform_labels(checkout: Path) -> list[str]:
    """
    Return the runner labels to map onto the platform image: the usual Ubuntu ones plus every ``ubuntu-*`` label the
    checkout's workflows actually use (``ubuntu-26.04``, ``ubuntu-slim``...). act silently SKIPS a job whose label is
    not mapped, and a skipped gate job (e.g. a paths filter) then skips everything after it - a green run that tested
    nothing.
    """
    labels = list(PLATFORM_LABELS)
    workflows = checkout / ".github" / "workflows"
    if not workflows.is_dir():
        return labels
    for path in sorted([*workflows.glob("*.yml"), *workflows.glob("*.yaml")]):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for label in _workflow_labels(text):
            if _UBUNTU_LABEL.fullmatch(label) and label not in labels:
                labels.append(label)
    return labels


def _workflow_labels(text: str) -> list[str]:
    """
    Every ``runs-on`` label of a workflow: a plain string, a list (``runs-on:`` then ``- ubuntu-26.04`` lines) or a
    ``{labels: ...}`` mapping. Falls back to scanning ``runs-on:`` lines when the file is not valid YAML.
    """
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError:
        return [label for value in _RUNS_ON.findall(text) for label in _UBUNTU_LABEL.findall(value)]
    jobs = document.get("jobs") if isinstance(document, dict) else None
    found: list[str] = []
    for job in (jobs or {}).values():
        runs_on = job.get("runs-on") if isinstance(job, dict) else None
        if isinstance(runs_on, dict):
            runs_on = runs_on.get("labels")
        values = runs_on if isinstance(runs_on, list) else [runs_on]
        found += [str(value).strip() for value in values if isinstance(value, str)]
    return found


def _note_platform(skipped: list[str], line: str) -> None:
    """Remember the runner label of an act "Skipping unsupported platform" line."""
    label = unsupported_platform(line)
    if label and label not in skipped:
        skipped.append(label)


def _with_platform_failure(skipped: list[str], exit_code: int, tail: list[str], emit: Emit) -> tuple[int, list[str]]:
    """Turn jobs act skipped on unmapped runner labels into a failed run with a clear error (unchanged without)."""
    if not skipped:
        return exit_code, tail
    message = (
        f"error: act skipped job(s) running on {', '.join(skipped)}: no image is mapped for that runner label, so "
        "they and every job that needs them did not run. Map it with -P in runner.act_extra_args."
    )
    emit(Output(None, "stderr", message))
    return exit_code or 1, [*tail, message][-10:]


def unsupported_platform(line: str) -> str | None:
    """Return the runner label act says it skipped a job for (``None`` for any other line)."""
    match = _UNSUPPORTED_PLATFORM.search(line)
    return match.group(1) if match else None


def _secret_args(request: RunRequest, *, local_git: bool) -> list[str]:
    args = []
    for name, value in request.env.items():
        if value:
            args += ["-s", name]
    if local_git:
        args += ["--bind", "-s", "GITHUB_TOKEN="]
    elif request.github_token:
        args += ["-s", "GITHUB_TOKEN"]
    return args


def _private_file(request: RunRequest, suffix: str, content: str) -> Path | None:
    """Write ``content`` to a private file in the scratch directory (``None`` without one)."""
    if not request.scratch_dir:
        return None
    request.scratch_dir.mkdir(parents=True, exist_ok=True)
    path = request.scratch_dir / f"{request.run_id}{suffix}"
    path.touch(mode=0o600)
    path.write_text(content, encoding="utf-8")
    return path


async def _enter_git(
    stack: contextlib.AsyncExitStack, request: RunRequest, pull_request: PullRequest, emit: Emit
) -> None:
    try:
        await stack.enter_async_context(standalone_git(request.checkout, pull_request))
    except SourceError:
        logger.warning("standalone_git_failed", extra={"run_id": request.run_id})
        emit(Output(None, "stderr", "warning: no git history for the pull_request event"))


def _locate_job(checkout: Path, name: str) -> str | None:
    """Return the workflow file (name) that defines job ``name`` when exactly one does."""
    found = []
    for path in sorted((checkout / ".github" / "workflows").glob("*.y*ml")):
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        jobs = document.get("jobs") if isinstance(document, dict) else None
        if isinstance(jobs, dict) and name in jobs:
            found.append(path.name)
    return found[0] if len(found) == 1 else None


def _cut_workflow(path: Path, names: list[str], emit: Emit | None, *, no_deps: bool) -> bool:
    """Rewrite the workflow ``path`` to ``names`` (+ their needs unless ``no_deps``); ``False`` when it cannot."""
    try:
        text = path.read_text(encoding="utf-8")
        keep = job_closure(text, names, with_needs=not no_deps)
        cut = keep_jobs(text, keep, drop_needs=no_deps) if keep else None
        if cut is None:
            return False
        if no_deps:
            cut = assume_needs_succeeded(cut)
        path.write_text(cut, encoding="utf-8")
    except OSError:
        return False
    if no_deps and emit and _NEEDS_CONTEXT.search(cut):
        emit(
            Output(
                None,
                "system",
                f"warning: {path.name} reads the needs context (needs.<job>.outputs / result); the jobs run without "
                "their dependencies: the job-level `if:` was dropped, `needs.<job>.result` reads as 'success' and "
                "outputs are empty.",
            )
        )
    return True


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

    @staticmethod
    def _merge_passes(
        checkout: Path, passes: list[_Pass], emit: Emit | None = None, *, no_deps: bool = False
    ) -> list[_Pass]:
        """
        Fold several jobs of one workflow file into a single pass without ``-j``.

        Each ``act -j`` pass re-runs the job's whole ``needs:`` chain (detect/setup jobs), so N passes repeat it N
        times. Instead the file (a copy in the run's checkout) is cut down to the chosen jobs and their ``needs:``, and
        act runs it once: every shared dependency executes once. Anything unrecognised keeps its own passes.

        ``no_deps`` is the opposite request: the chosen jobs alone. act cannot skip ``needs:``, so the file is cut to
        exactly the chosen jobs with their ``needs:`` removed, even for a single job; a file that cannot be cut fails
        the run instead of silently running the dependencies.
        """
        by_file: dict[str, list[str]] = {}
        for file, name in passes:
            file = file or (_locate_job(checkout, name) if no_deps and name else None)  # noqa: PLW2901
            if file and name:
                by_file.setdefault(file, []).append(name)
        merged: dict[str, None] = {}
        for file, names in by_file.items():
            if len(names) < (1 if no_deps else _MIN_MERGE):
                continue
            if _cut_workflow(checkout / workflow_target(file), names, emit, no_deps=no_deps):
                merged[file] = None
            elif no_deps:
                message = f"cannot run {', '.join(names)} without dependencies: {file} could not be rewritten"
                raise SourceError(message)
        result: list[_Pass] = []
        for file, name in passes:
            file = file or (_locate_job(checkout, name) if no_deps and name else None)  # noqa: PLW2901
            if file in merged:
                if (file, None) not in result:
                    result.append((file, None))
            else:
                result.append((file, name))
        return result

    async def execute(self, request: RunRequest, emit: Emit) -> RunResult:
        """Run each selected workflow file (or the whole directory) sequentially."""
        parser = ActParser.for_definition(request.definition)
        tail: list[str] = []

        skipped_platforms: list[str] = []

        def on_line(stream: str, line: str) -> None:
            _note_platform(skipped_platforms, line)
            for event in parser.feed(stream, line):
                emit(event)
                if isinstance(event, Output) and event.stream == "stderr":
                    tail.append(event.text)
                    del tail[:-10]

        env = dict(os.environ)
        env.update(request.env)
        pull_request = await describe(request.checkout) if request.event in PULL_REQUEST_EVENTS else None
        local_git = pull_request is not None and uses_paths_filter(request.checkout)
        if request.github_token and not local_git:
            env["GITHUB_TOKEN"] = request.github_token
        if request.docker_host:
            env["DOCKER_HOST"] = request.docker_host
        passes = self._merge_passes(request.checkout, self._passes(request), emit, no_deps=request.no_deps)
        exit_code = 0
        env_file = _private_file(request, ".env", format_env_file(job_env(request.env)))
        event_file = _private_file(request, ".event.json", pull_request_event(pull_request)) if pull_request else None
        try:
            async with contextlib.AsyncExitStack() as stack:
                if pull_request and local_git:
                    await _enter_git(stack, request, pull_request, emit)
                for target, name in passes:
                    args = build_args(request, target, name, env_file, event_file, local_git=local_git)
                    code = await stream_process(args, request.checkout, env, on_line)
                    exit_code = exit_code or code
        finally:
            if env_file:
                env_file.unlink(missing_ok=True)
            if event_file:
                event_file.unlink(missing_ok=True)
            await remove_containers(request.docker_host, f"label={CONTAINER_LABEL}={request.run_id}")
        # never green when a job was skipped for its runner label: it usually gates the real ones
        exit_code, tail = _with_platform_failure(skipped_platforms, exit_code, tail, emit)
        return RunResult(exit_code, tail)

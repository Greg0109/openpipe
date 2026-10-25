"""Runner abstraction shared by act (GitHub) and gitlab-ci-local (GitLab)."""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from openpipe.models import JobStatus, PipelineDefinition, Provider, Stream


@dataclass(frozen=True)
class Output:
    """A line of tool output, optionally attributed to a job."""

    job: str | None
    stream: Stream
    text: str


@dataclass(frozen=True)
class JobUpdate:
    """A job changed state."""

    job: str
    status: JobStatus


@dataclass(frozen=True)
class StepUpdate:
    """A step of a job changed state."""

    job: str
    step: str
    status: JobStatus
    duration_seconds: float | None = None


RunnerEvent = Output | JobUpdate | StepUpdate
Emit = Callable[[RunnerEvent], None]


@dataclass
class RunRequest:
    """Everything a runner needs to execute one run."""

    run_id: str
    checkout: Path
    definition: PipelineDefinition
    event: str = "push"
    workflows: list[str] = field(default_factory=list)
    job: str | None = None
    jobs: list[str] = field(default_factory=list)  # several jobs, one run (act: one `-j` pass each, in order)
    no_deps: bool = False  # run the chosen job(s) without the jobs they `needs:`
    env: dict[str, str] = field(default_factory=dict)
    github_token: str = ""
    platform_image: str = ""
    container_options: str = ""  # extra docker run flags for job containers without a `container:` image (act)
    extra_args: list[str] = field(default_factory=list)
    docker_host: str = ""
    scratch_dir: Path | None = None


@dataclass
class RunResult:
    """Outcome of a runner invocation."""

    exit_code: int
    stderr_tail: list[str] = field(default_factory=list)


class Runner(Protocol):
    """Executes a pipeline of one provider and reports progress through ``emit``."""

    provider: Provider

    async def execute(self, request: RunRequest, emit: Emit) -> RunResult:
        """
        Run the pipeline to completion.

        Cancellation (``asyncio.CancelledError``) must terminate the tool, clean up its containers and re-raise.
        """
        ...

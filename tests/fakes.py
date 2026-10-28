"""Test doubles: a scripted runner that needs neither docker nor act/gitlab-ci-local."""

import asyncio

from openpipe.models import Provider
from openpipe.runners.base import Emit, JobUpdate, Output, RunRequest, RunResult, StepUpdate


class FakeRunner:
    """Emits a believable event stream for the jobs of the definition."""

    def __init__(self, provider: Provider, outcome: str = "success", delay: float = 0.0) -> None:
        """
        ``outcome``: success | failed | error | skipped (no job runs) | hang (never finishes) | crash (raises) |
        failed_continue (first job fails, the runner keeps going and then hangs, like act without fail-fast).
        """
        self.provider = provider
        self.outcome = outcome
        self.delay = delay
        self.requests: list[RunRequest] = []
        self.cancelled = False

    async def execute(self, request: RunRequest, emit: Emit) -> RunResult:
        """Run the scripted scenario."""
        self.requests.append(request)
        if self.outcome == "skipped":  # e.g. every job's `if:` is false for the event
            return RunResult(0)
        jobs = [j.id for j in request.definition.jobs if not request.job or j.id.endswith(request.job)]
        try:
            for index, job in enumerate(jobs):
                emit(JobUpdate(job, "running"))
                emit(StepUpdate(job, "step one", "running"))
                emit(Output(job, "stdout", f"hello from {job}"))
                if self.delay:
                    await asyncio.sleep(self.delay)
                if self.outcome == "hang":
                    await asyncio.sleep(3600)
                if self.outcome == "crash":
                    message = "boom"
                    raise RuntimeError(message)
                failing = self.outcome in {"failed", "failed_continue"} and index == 0
                emit(StepUpdate(job, "step one", "failed" if failing else "success", 0.1))
                emit(JobUpdate(job, "failed" if failing else "success"))
                if failing:
                    emit(Output(job, "stderr", "it broke"))
                    if self.outcome == "failed_continue":
                        await asyncio.sleep(3600)
                    return RunResult(1)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        if self.outcome == "error":
            emit(Output(None, "stderr", "tool exploded"))
            return RunResult(2, ["tool exploded"])
        return RunResult(0)

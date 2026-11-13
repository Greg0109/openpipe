"""
Run orchestration: queue, concurrency, state machine, timeouts, cancellation, pruning and recovery.

States: ``queued -> preparing -> running -> success | failed | cancelled | error``.
"""

import asyncio
import contextlib
import logging
import shutil
import tarfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from openpipe.db import Database
from openpipe.dependency_cache import cache_mounts
from openpipe.env_commands import (
    aws_export_command,
    cloud_environment,
    detect_aws_profile,
    detect_aws_region,
    registry_commands,
    resolve_env_commands,
    sync_aws_config,
)
from openpipe.errors import ConflictError, NotFoundError, SourceError, ValidationFailedError
from openpipe.events import BusEvent, EventBus, Subscription
from openpipe.kstack import KstackClient, KstackLease
from openpipe.logs import LogStore
from openpipe.metrics import RUN_LABEL, MetricsStore, ResourceSampler
from openpipe.models import (
    ACTIVE_RUN_STATUSES,
    DEFAULT_SCOPE_FULL_ON,
    FINAL_RUN_STATUSES,
    LogLine,
    PipelineDefinition,
    Provider,
    Repository,
    Run,
    RunJob,
    RunResources,
    RunSource,
    RunStatus,
    RunStep,
    ScopeKind,
    ScopeRule,
    StepPlan,
    Stream,
    Trigger,
    parse_ts,
    utcnow,
)
from openpipe.node_runtime import add_container_options_in_checkout, ensure_node, mount_node_in_checkout
from openpipe.pipelines import detect_providers, load_definition
from openpipe.port_remap import docker_published_ports, host_port_in_use, remap_ports_in_checkout
from openpipe.runners.base import Emit, JobUpdate, Output, Runner, RunnerEvent, RunRequest, RunResult, StepUpdate
from openpipe.scope import changed_files, explicit_files, plan_scope
from openpipe.sources import Checkout, SourceManager
from openpipe.workflow_steps import (
    AWS_CONFIGURE_CREDENTIALS,
    apply_step_plans,
    aws_region_in_checkout,
    replace_script_lines,
    skip_steps_in_checkout,
    uses_aws_credentials_action,
)


if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    import httpx

logger = logging.getLogger(__name__)

_FINAL_JOB_STATUSES = frozenset({"success", "failed", "skipped", "cancelled"})
CANCEL_WAIT_SECONDS = 30.0
SCOPE_LOG_FILES = 10


class RunSettings(Protocol):
    """Settings read by the run manager (satisfied by ``SettingsStore``)."""

    def get_str(self, key: str) -> str:
        """Return a string setting."""
        ...

    def get_int(self, key: str) -> int:
        """Return an integer setting."""
        ...

    def get_list(self, key: str) -> list[str]:
        """Return a list setting."""
        ...

    def get_bool(self, key: str) -> bool:
        """Return a boolean setting."""
        ...


@dataclass
class RunSpec:
    """A request to run something."""

    source: RunSource
    repository: Repository | None = None
    workflow: str | None = None
    job: str | None = None
    jobs: list[str] = field(default_factory=list)
    no_deps: bool = False
    step_plans: list[StepPlan] = field(default_factory=list)
    scope: ScopeKind | None = None
    files: list[str] = field(default_factory=list)  # with scope "files": the files the scope rules run on
    event: str | None = None
    provider: Provider | None = None
    trigger: Trigger = "api"


@dataclass
class _State:
    """In-memory bookkeeping of one live run."""

    run: Run
    spec: RunSpec
    seq: int = 0
    task: asyncio.Task[None] | None = None
    cancel_requested: bool = False
    sampler: ResourceSampler | None = None
    tail: list[str] = field(default_factory=list)
    command_env: dict[str, str] = field(default_factory=dict)
    aws_auto: bool = False
    timed_out: bool = False
    exec_task: asyncio.Future[RunResult] | None = None
    fail_fast_job: str | None = None
    kstack_lease: KstackLease | None = None


_EVENT_PREFERENCE = ("push", "pull_request", "workflow_dispatch", "pull_request_target", "schedule")


def _as_jobs(job: str | list[str] | None) -> list[str]:
    """Normalise a single job name or a list of them to a list (empty = no job selection)."""
    if not job:
        return []
    return [job] if isinstance(job, str) else list(job)


def _matches(job_id: str, wanted: list[str]) -> bool:
    return any(job_id == name or job_id.endswith(f"/{name}") for name in wanted)


def scoped_workflows(definition: PipelineDefinition, workflows: list[str], job: str | list[str] | None) -> list[str]:
    """Return ``workflows``, or (GitHub, none given) the workflow files of the selected job(s) so events match them."""
    wanted = _as_jobs(job)
    if workflows or not wanted or definition.provider != "github":
        return workflows
    files = {j.id.split("/", 1)[0] for j in definition.jobs if _matches(j.id, wanted)}
    return sorted(files)


def fallback_event(definition: PipelineDefinition, workflows: list[str], event: str) -> str | None:
    """Return an event the workflows do declare when none of them is triggered by ``event`` (else ``None``)."""
    if definition.provider != "github":
        return None
    files = {Path(w).name for w in workflows}
    selected = [w for w in definition.workflows if not files or Path(w.file).name in files]
    if not selected or any(not w.events or event in w.events for w in selected):
        return None
    declared = {e for w in selected for e in w.events}
    ordered = [e for e in _EVENT_PREFERENCE if e in declared] + sorted(declared - set(_EVENT_PREFERENCE))
    return ordered[0] if ordered else None


def select_jobs(
    definition: PipelineDefinition,
    workflows: list[str],
    job: str | list[str] | None,
    event: str,
    *,
    with_needs: bool = True,
) -> list[RunJob]:
    """Choose the jobs a run is expected to execute (they start ``pending``; unseen ones end ``skipped``)."""
    wanted_jobs = _as_jobs(job)
    jobs = definition.jobs
    if definition.provider == "github":
        files = {Path(w).name for w in workflows}
        triggered = {Path(w.file).name for w in definition.workflows if not w.events or event in w.events}
        wanted = files or triggered
        jobs = [j for j in jobs if j.id.split("/", 1)[0] in wanted]
        if wanted_jobs:
            jobs = [j for j in jobs if _matches(j.id, wanted_jobs)]
    else:
        jobs = [j for j in jobs if j.when != "never"]
        names = wanted_jobs or list(workflows)
        if names:
            by_id = {j.id: j for j in jobs}
            keep: set[str] = set()
            stack = [n for n in names if n in by_id]
            while stack:
                current = stack.pop()
                if current not in keep:
                    keep.add(current)
                    stack.extend(n for n in by_id[current].needs if with_needs and n in by_id)
            jobs = [j for j in jobs if j.id in keep]
    return [RunJob(id=j.id, name=j.name, stage=j.stage, needs=list(j.needs)) for j in jobs]


def duration_between(start: str | None, end: str | None) -> float | None:
    """Seconds between two timestamps (``None`` when either is missing)."""
    if not start or not end:
        return None
    return round((parse_ts(end) - parse_ts(start)).total_seconds(), 3)


class RunManager:
    """Owns every run from enqueue to pruning."""

    def __init__(
        self,
        db: Database,
        logs: LogStore,
        sources: SourceManager,
        runners: dict[Provider, Runner],
        settings: RunSettings,
        scratch_dir: Path,
        bus: EventBus | None = None,
        metrics: MetricsStore | None = None,
    ) -> None:
        """Wire the collaborators; call :meth:`start` before enqueueing."""
        self.db = db
        self.logs = logs
        self.sources = sources
        self.runners = runners
        self.settings = settings
        self.bus = bus or EventBus()
        self.metrics = metrics or MetricsStore(scratch_dir.parent / "runs")
        self.sampler_factory: Callable[[str, str | None], ResourceSampler] = ResourceSampler
        self.node_provider: Callable[[Path, str], Awaitable[Path]] = ensure_node
        self.kstack_transport: httpx.AsyncBaseTransport | None = None  # tests inject a mock HTTP layer
        self._scratch = scratch_dir
        self._states: dict[str, _State] = {}
        self._semaphore = asyncio.Semaphore(1)
        self._origin_locks: dict[str, asyncio.Lock] = {}
        self._stopping = False

    # lifecycle -----------------------------------------------------------------------------------------------

    async def start(self, recover: bool = True) -> None:
        """
        Size the concurrency limit and, with ``recover``, mark runs interrupted by a restart as errors.

        ``recover=False`` is for short-lived in-process use (CLI ``--local``) that must not touch the runs of a
        server sharing the same state directory.
        """
        self._semaphore = asyncio.Semaphore(max(1, self.settings.get_int("runner.max_concurrent_runs")))
        self._stopping = False
        if not recover:
            return
        for run in self.db.all_runs():
            if run.status in ACTIVE_RUN_STATUSES:
                self._settle(run, "error", "interrupted")
                self.db.save_run(run)
                logger.warning("run_interrupted_at_startup", extra={"run_id": run.id})
        runs_dir = self.sources.run_dir("x").parent
        if runs_dir.is_dir():
            for leftover in runs_dir.iterdir():
                shutil.rmtree(leftover, ignore_errors=True)

    async def stop(self) -> None:
        """Cancel every live run (they end as ``error: interrupted``) and wait for them."""
        self._stopping = True
        tasks = [s.task for s in self._states.values() if s.task]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    # public API ----------------------------------------------------------------------------------------------

    def subscribe(self, run_id: str | None = None) -> Subscription:
        """Subscribe to events of one run or of all runs."""
        return self.bus.subscribe(run_id)

    def is_active(self, run_id: str) -> bool:
        """Whether ``run_id`` is currently tracked in memory."""
        return run_id in self._states

    @property
    def paused(self) -> bool:
        """Whether OpenPipe is paused (``runner.paused``): new runs are refused."""
        return self.settings.get_bool("runner.paused")

    async def enqueue(self, spec: RunSpec) -> Run:
        """Validate ``spec``, persist a queued run and start it in the background (409 while paused)."""
        if self.paused:
            message = "OpenPipe is paused; resume it to start runs"
            raise ConflictError(message)
        if spec.no_deps and not (spec.job or spec.jobs or spec.workflow):
            message = "no_deps needs a job (job, jobs or workflow): there is nothing to run without its dependencies"
            raise ValidationFailedError(message)
        repo = spec.repository
        provider = spec.provider or "github"
        if spec.source.kind == "local":
            path = self.sources.local_origin(spec.source)
            found = detect_providers(path)
            if not found:
                message = "no pipeline found (.github/workflows/*.yml or .gitlab-ci.yml)"
                raise SourceError(message)
            provider = spec.provider if spec.provider in found else found[0]
        run = Run(
            id=uuid.uuid4().hex,
            number=self.db.next_run_number(repo.id if repo else None),
            repository_id=repo.id if repo else None,
            source=spec.source,
            provider=provider,
            trigger=spec.trigger,
            workflow=spec.workflow,
            job=spec.job or (spec.jobs[0] if len(spec.jobs) == 1 else None),
            selected_jobs=list(spec.jobs) if len(spec.jobs) > 1 and not spec.job else [],
            no_deps=spec.no_deps,
            event=spec.event or (repo.event if repo else "push") or "push",
        )
        self.db.save_run(run)
        state = _State(run=run, spec=spec)
        self._states[run.id] = state
        self._publish_run(run)
        state.task = asyncio.create_task(self._execute(state), name=f"run-{run.id}")
        logger.info("run_enqueued", extra={"run_id": run.id, "number": run.number, "trigger": spec.trigger})
        return run

    async def cancel(self, run_id: str) -> Run:
        """Cancel a queued or running run (SIGTERM the process group, then SIGKILL)."""
        run = self.db.get_run(run_id)
        if run is None:
            message = f"run not found: {run_id}"
            raise NotFoundError(message)
        if run.status in FINAL_RUN_STATUSES:
            message = f"run already finished ({run.status})"
            raise ConflictError(message)
        state = self._states.get(run_id)
        if state and state.task:
            state.cancel_requested = True
            state.task.cancel()
            await asyncio.wait({state.task}, timeout=CANCEL_WAIT_SECONDS)
        else:  # orphan row (should not happen after recovery)
            self._settle(run, "cancelled", None)
            self.db.save_run(run)
        return self.db.get_run(run_id) or run

    async def retry(
        self, run_id: str, jobs: list[str] | None = None, failed_only: bool = False, no_deps: bool | None = None
    ) -> Run:
        """
        Start a new run with the same source as ``run_id``.

        Args:
            run_id: the run to repeat.
            jobs: rerun only these jobs (ids or names of the run's jobs); default: the run's own selection.
            failed_only: rerun only the jobs that failed or were cancelled.
            no_deps: run them without their ``needs:``; ``None`` keeps the setting of ``run_id``.

        Raises:
            ValidationFailedError: a job is unknown, or ``failed_only`` found nothing to rerun.
        """
        run = self.db.get_run(run_id)
        if run is None:
            message = f"run not found: {run_id}"
            raise NotFoundError(message)
        chosen = self._jobs_to_retry(run, jobs or [], failed_only)
        repo = self.db.get_repository(run.repository_id) if run.repository_id else None
        spec = RunSpec(
            source=run.source,
            repository=repo,
            workflow=run.workflow,
            job=chosen[0] if len(chosen) == 1 else run.job if not chosen else None,
            jobs=chosen if len(chosen) > 1 else list(run.selected_jobs) if not chosen else [],
            no_deps=run.no_deps if no_deps is None else no_deps,
            event=run.event,
            provider=run.provider,
            trigger="manual",
        )
        return await self.enqueue(spec)

    @staticmethod
    def _jobs_to_retry(run: Run, requested: list[str], failed_only: bool) -> list[str]:
        """Resolve the jobs of ``run`` to repeat to their ids (empty = repeat the run as it was selected)."""
        known = {job.id: job for job in run.jobs}
        wanted = list(requested)
        if failed_only:
            wanted += [job.id for job in run.jobs if job.status in {"failed", "cancelled"}]
            if not wanted:
                message = "no failed or cancelled jobs to retry"
                raise ValidationFailedError(message)
        resolved: list[str] = []
        for name in wanted:
            matches = [job.id for job in known.values() if name in {job.id, job.name} or job.id.endswith(f"/{name}")]
            if not matches:
                message = f"unknown job {name!r}; the run has: {', '.join(known) or 'no recorded jobs'}"
                raise ValidationFailedError(message)
            resolved.extend(match for match in matches if match not in resolved)
        return resolved

    def delete(self, run_id: str) -> None:
        """Delete a finished run and its logs."""
        run = self.db.get_run(run_id)
        if run is None:
            message = f"run not found: {run_id}"
            raise NotFoundError(message)
        if run.status in ACTIVE_RUN_STATUSES:
            message = "cannot delete an active run; cancel it first"
            raise ConflictError(message)
        self._drop(run_id)

    def delete_finished(self, repository_id: str | None = None, status: str | None = None) -> int:
        """Delete every finished run matching the filters (never an active one); returns how many were deleted."""
        if status and status not in FINAL_RUN_STATUSES:
            return 0
        ids = [run_id for run_id in self.db.finished_run_ids(repository_id, status) if run_id not in self._states]
        for run_id in ids:
            self._drop(run_id)
        return len(ids)

    def resources(self, run_id: str) -> RunResources:
        """Resource samples of a run: live while it executes, stored once it finished."""
        state = self._states.get(run_id)
        if state and state.sampler:
            return RunResources(summary=state.sampler.summary(), samples=list(state.sampler.samples), live=True)
        run = self.db.get_run(run_id)
        return RunResources(summary=run.resources if run else None, samples=self.metrics.load(run_id))

    # execution -----------------------------------------------------------------------------------------------

    async def _execute(self, state: _State) -> None:
        run = state.run
        checkout: Checkout | None = None
        try:
            async with self._origin_lock(state), self._semaphore:
                retries = max(0, self.settings.get_int("runner.retries"))
                while True:
                    checkout = await self._prepare(state)
                    await self._run_pipeline(state, checkout)
                    if not self._should_retry(state, retries):
                        break
                    await self._reset_for_retry(state, checkout, retries)
                    checkout = None
        except asyncio.CancelledError:
            if state.cancel_requested and not self._stopping:
                self._log(state, None, "system", "Run cancelled")
                self._settle(run, "cancelled", None)
            else:
                self._log(state, None, "system", "Run interrupted")
                self._settle(run, "error", "interrupted")
        except SourceError as error:
            self._log(state, None, "stderr", error.detail)
            self._settle(run, "error", error.detail)
        except Exception as error:
            logger.exception("run_crashed", extra={"run_id": run.id})
            self._log(state, None, "stderr", f"internal error: {error}")
            self._settle(run, "error", f"internal error: {error}")
        finally:
            if state.kstack_lease is not None:
                with contextlib.suppress(Exception):
                    await asyncio.shield(self._release_kstack(state))
            if checkout is not None:
                with contextlib.suppress(Exception):
                    await asyncio.shield(checkout.cleanup())
            self.db.save_run(run)
            self.logs.close(run.id)
            self._states.pop(run.id, None)
            self._publish_run(run)
            self.bus.publish(BusEvent("end", run.id, {"status": run.status}))
            self._prune()
            logger.info("run_finished", extra={"run_id": run.id, "status": run.status})

    @staticmethod
    def _should_retry(state: _State, retries: int) -> bool:
        """Whether the run ended in a way worth another attempt (failed/error; not cancelled, not timed out)."""
        return state.run.status in {"failed", "error"} and not state.timed_out and state.run.attempt <= retries

    async def _reset_for_retry(self, state: _State, checkout: Checkout, retries: int) -> None:
        """Log the failed attempt, drop its checkout and results, and wait ``runner.retry_delay_seconds``."""
        run = state.run
        delay = max(0, self.settings.get_int("runner.retry_delay_seconds"))
        reason = run.error or ", ".join(job.name for job in run.jobs if job.status == "failed") or run.status
        self._log(
            state,
            None,
            "system",
            f"Attempt {run.attempt}/{retries + 1} {run.status} ({reason}); retrying in {delay}s",
        )
        logger.info("run_retrying", extra={"run_id": run.id, "attempt": run.attempt, "status": run.status})
        with contextlib.suppress(Exception):
            await asyncio.shield(checkout.cleanup())
        run.attempt += 1
        run.status = "preparing"
        run.jobs = []
        run.error = None
        run.finished_at = None
        run.duration_seconds = None
        self._save_publish(run)
        if delay:
            await asyncio.sleep(delay)

    def _origin_lock(self, state: _State) -> contextlib.AbstractAsyncContextManager[object]:
        """
        Serialise runs of the same repository or path: act names job containers ``act-<workflow>-<job>-<hash>``.

        Two overlapping runs of one job share that name, and the second removes the first's container mid-step (exit
        137, ``RWLayer ... is unexpectedly nil``). Runs of other origins still overlap up to ``max_concurrent_runs``.
        """
        source = state.run.source
        key = state.run.repository_id or source.url or source.path
        if not key:
            return contextlib.nullcontext()
        return self._origin_locks.setdefault(key, asyncio.Lock())

    async def _prepare(self, state: _State) -> Checkout:
        run = state.run
        run.status = "preparing"
        run.started_at = run.started_at or utcnow()
        self._save_publish(run)
        origin = run.source.url or run.source.path or run.source.label or "upload"
        self._log(state, None, "system", f"Preparing {origin} ({run.source.ref or 'default ref'})")
        checkout = await self.sources.prepare(run.id, run.source, state.spec.repository)
        run.commit = checkout.commit
        if checkout.commit:
            self._log(state, None, "system", f"Checked out {checkout.commit.short_sha} {checkout.commit.message}")
        await self._start_kstack(state)
        return checkout

    def _request(self, state: _State, checkout: Checkout, definition: PipelineDefinition) -> RunRequest:
        run, repo = state.run, state.spec.repository
        workflows = [run.workflow] if run.workflow else list(repo.workflows if repo else [])
        provider_args = (
            "runner.act_extra_args" if definition.provider == "github" else "runner.gitlab_ci_local_extra_args"
        )
        extra_args = self.settings.get_list(provider_args)
        extra_args = [*self._parallelism_args(definition.provider), *extra_args]
        return RunRequest(
            run_id=run.id,
            checkout=checkout.path,
            definition=definition,
            event=run.event,
            workflows=workflows,
            job=run.job,
            jobs=list(run.selected_jobs),
            no_deps=run.no_deps,
            env={
                **state.command_env,
                **(state.kstack_lease.env if state.kstack_lease else {}),
                **(repo.env if repo else {}),
            },
            github_token=self.settings.get_str("git.token") if definition.provider == "github" else "",
            platform_image=self.settings.get_str("runner.act_platform_image"),
            container_options=" ".join(self._cache_mounts(definition)),
            extra_args=extra_args,
            docker_host=self.settings.get_str("docker.host"),
            scratch_dir=self._scratch,
        )

    def _cache_mounts(self, definition: PipelineDefinition) -> list[str]:
        """Dependency cache volumes for act job containers (none for GitLab or when the setting is off)."""
        if definition.provider != "github" or not self.settings.get_bool("runner.cache_dependencies"):
            return []
        return cache_mounts()

    def _parallelism_args(self, provider: Provider) -> list[str]:
        """Runner flags limiting how many jobs of one run execute at once (extra args may still override them)."""
        parallel = self.settings.get_bool("runner.parallel_jobs")
        limit = self.settings.get_int("runner.max_parallel_jobs") if parallel else 1
        if limit <= 0:
            return []
        return ["--concurrent-jobs" if provider == "github" else "--concurrency", str(limit)]

    async def _resolve_env_commands(self, state: _State, checkout: Checkout) -> None:
        """Run the repository's ``env_commands`` on the host (e.g. an AWS CodeArtifact login) into ``command_env``."""
        repo = state.spec.repository
        defaults = {
            "aws_profile": self.settings.get_str("cloud.aws_profile"),
            "aws_region": self.settings.get_str("cloud.aws_region"),
            "gcp_account": self.settings.get_str("cloud.gcp_account"),
            "azure_subscription": self.settings.get_str("cloud.azure_subscription"),
        }
        if source := self.settings.get_str("cloud.aws_source_dir"):
            try:
                sync_aws_config(Path(source), Path.home())
            except OSError as error:
                self._log(state, None, "system", f"warning: could not copy the AWS config from {source}: {error}")
        state.aws_auto = self._wants_aws_credentials(defaults["aws_profile"], checkout)
        if state.aws_auto:
            await self._detect_aws_defaults(state, defaults, checkout)
        logins = repo.registries if repo else []
        commands = [c for login in logins for c in registry_commands(login, defaults)]
        commands += repo.env_commands if repo else []
        if state.aws_auto and not any(login.export_credentials for login in logins):
            commands.insert(0, aws_export_command(defaults))
        if not commands:
            return
        state.command_env, warnings = await resolve_env_commands(commands, cloud_environment(defaults))
        count = f"{len(state.command_env)} variable(s) from {len(commands)} env command(s)"
        self._log(state, None, "system", f"Resolved {count}")
        for warning in warnings:
            self._log(state, None, "system", f"warning: {warning}")
        if empty := sorted(name for name, value in state.command_env.items() if not value):
            names = ", ".join(empty)
            self._log(state, None, "system", f"warning: empty variable(s) from env commands (not secrets): {names}")
        if state.aws_auto and "AWS_ACCESS_KEY_ID" not in state.command_env:
            profile = defaults["aws_profile"]
            who = f"profile '{profile}'" if profile else "the default AWS credentials"
            login = f"`just aws-login {profile}`" if profile else "`aws sso login` (or set cloud.aws_profile)"
            self._log(
                state,
                None,
                "system",
                f"warning: no AWS credentials for {who} (SSO session expired?). Log in on the host with {login} "
                "(prints a URL and code to open on any device), then rerun.",
            )
        region = defaults["aws_region"]
        if region and "AWS_ACCESS_KEY_ID" in state.command_env:  # the skipped configure-aws-credentials step set it
            state.command_env.setdefault("AWS_REGION", region)
            state.command_env.setdefault("AWS_DEFAULT_REGION", region)

    def _wants_aws_credentials(self, profile: str, checkout: Checkout) -> bool:
        """
        Whether this run gets the host's AWS credentials exported.

        On by default and zero-config: when a profile is set, or the GitHub workflows have a
        ``configure-aws-credentials`` step (which cannot work locally), the credentials are exported.
        """
        if not self.settings.get_bool("cloud.aws_auto_credentials"):
            return False
        return bool(profile) or uses_aws_credentials_action(checkout.path)

    async def _detect_aws_defaults(self, state: _State, defaults: dict[str, str], checkout: Checkout) -> None:
        """Fill a blank AWS profile/region from the host's AWS setup and the workflow's ``aws-region``."""
        if not defaults["aws_profile"]:
            defaults["aws_profile"] = await detect_aws_profile()
            if defaults["aws_profile"]:
                self._log(state, None, "system", f"Using AWS profile '{defaults['aws_profile']}' (detected)")
        if not defaults["aws_region"]:
            region = aws_region_in_checkout(checkout.path) or await detect_aws_region(defaults["aws_profile"])
            defaults["aws_region"] = region

    def _skip_actions(self, state: _State, checkout: Checkout, request: RunRequest) -> None:
        """Remove the repository's ``skip_actions`` steps (and the AWS credentials action when exporting creds)."""
        repo = state.spec.repository
        if state.run.provider != "github":
            return
        prefixes = list(repo.skip_actions) if repo else []
        exporting = any(login.export_credentials for login in repo.registries) if repo else False
        if state.aws_auto and "AWS_ACCESS_KEY_ID" in state.command_env:  # export succeeded
            exporting = True
        if exporting and AWS_CONFIGURE_CREDENTIALS not in prefixes:
            prefixes.append(AWS_CONFIGURE_CREDENTIALS)
        if not prefixes:
            return
        region = aws_region_in_checkout(checkout.path) if AWS_CONFIGURE_CREDENTIALS in prefixes else None
        removed = skip_steps_in_checkout(checkout.path, prefixes)
        if region and removed:  # the skipped action exported it; later `aws` calls rely on it
            request.env.setdefault("AWS_REGION", region)
            request.env.setdefault("AWS_DEFAULT_REGION", region)
        if removed:
            names = ", ".join(sorted(set(removed)))
            self._log(state, None, "system", f"Skipped {len(removed)} step(s) that cannot run locally: {names}")

    async def _remap_busy_ports(self, state: _State, checkout: Checkout, request: RunRequest) -> None:
        """Publish workflow service ports on free host ports when the requested ones are already taken."""
        if state.run.provider != "github" or not self.settings.get_bool("runner.remap_busy_ports"):
            return
        published = await docker_published_ports(request.docker_host)
        moved = remap_ports_in_checkout(checkout.path, lambda port: port in published or host_port_in_use(port))
        for old, new in moved.items():
            self._log(
                state,
                None,
                "system",
                f"warning: host port {old} is in use; service ports published on {new} instead "
                f"(localhost:{old} references in the workflows were rewritten)",
            )

    def _apply_step_plans(self, state: _State, checkout: Checkout) -> None:
        """Apply the request's per-job step edits to the run's checkout copy; an unusable plan fails the run."""
        plans = state.spec.step_plans
        if not plans:
            return
        if state.run.provider != "github":
            message = "step_plans are only supported for GitHub workflows"
            raise SourceError(message)
        problems = apply_step_plans(checkout.path, [(plan.job, plan.skip, plan.commands) for plan in plans])
        if problems:
            raise SourceError("; ".join(problems))
        for plan in plans:
            parts = [
                f"skipping {', '.join(plan.skip)}" if plan.skip else "",
                *(f"{name} -> {cmd}" for name, cmd in plan.commands.items()),
            ]
            self._log(state, None, "system", f"Step plan for {plan.job}: {'; '.join(part for part in parts if part)}")

    async def _edit_checkout(
        self, state: _State, checkout: Checkout, definition: PipelineDefinition, request: RunRequest
    ) -> None:
        """Adapt the run's throwaway checkout copy: skipped actions, per-run step plans, scoped steps."""
        self._skip_actions(state, checkout, request)
        self._apply_step_plans(state, checkout)
        await self._remap_busy_ports(state, checkout, request)
        await self._apply_scope(state, checkout, definition, request)

    async def _apply_scope(
        self, state: _State, checkout: Checkout, definition: PipelineDefinition, request: RunRequest
    ) -> None:
        """For ``scope: changed`` narrow the steps that have a scope rule to the files changed in the checkout."""
        run, repo = state.run, state.spec.repository
        if state.spec.scope not in {"changed", "files"}:
            return
        explicit = state.spec.scope == "files"
        run.scope = state.spec.scope
        changed = explicit_files(checkout.path, state.spec.files) if explicit else await changed_files(checkout.path)
        rules = repo.scope_rules if repo else []
        full_on = repo.scope_full_on if repo else DEFAULT_SCOPE_FULL_ON
        plan = plan_scope(changed, rules, [] if explicit else full_on, lambda name: (checkout.path / name).is_file())
        request.env["OPENPIPE_CHANGED_FILES"] = "\n".join(changed)
        shown = ", ".join(changed[:SCOPE_LOG_FILES]) + (
            f" and {len(changed) - SCOPE_LOG_FILES} more" if len(changed) > SCOPE_LOG_FILES else ""
        )
        kind = "chosen" if explicit else "changed"
        self._log(state, None, "system", f"Scoped run: {len(changed)} {kind} file(s){': ' + shown if changed else ''}")
        if plan.full_because:
            self._log(state, None, "system", f"Scoped run: {plan.full_because} forces a full run")
            return
        if not rules:
            self._log(state, None, "system", "Scoped run: the repository has no scope rules; running everything")
            return
        run.scope_files = plan.files
        for index, rule in enumerate(rules):
            if not self._scope_step(checkout, definition, rule, plan.commands[index]):
                self._log(state, None, "system", f"warning: scope rule for step '{rule.step}' matches no job")
                continue
            count = len(plan.selected[index])
            self._log(state, None, "system", f"Scoped step '{rule.step}': {count} file(s)")

    @staticmethod
    def _scope_step(checkout: Checkout, definition: PipelineDefinition, rule: ScopeRule, command: str) -> bool:
        """Replace ``rule.step`` by ``command`` in the jobs of ``definition`` that have it; whether any job did."""
        jobs = [
            job
            for job in definition.jobs
            if rule.step.casefold() in {step.casefold() for step in job.steps}
            and (rule.job is None or rule.job in {job.id, job.name})
        ]
        if definition.provider == "github":
            problems = apply_step_plans(checkout.path, [(job.id, [], {rule.step: command}) for job in jobs])
        else:
            path = checkout.path / (definition.files[0] if definition.files else ".gitlab-ci.yml")
            text, problems = path.read_text(encoding="utf-8"), []
            for job in jobs:
                text, _ = replace_script_lines(text, job.id, {rule.step: command})
            path.write_text(text, encoding="utf-8")
        if problems:
            raise SourceError("; ".join(problems))
        return bool(jobs)

    def _cache_in_containers(self, state: _State, definition: PipelineDefinition, checkout: Checkout) -> None:
        """Mount the dependency caches into the ``container:`` jobs (act ignores ``--container-options`` for those)."""
        mounts = self._cache_mounts(definition)
        if not mounts:
            return
        changed = add_container_options_in_checkout(checkout.path, " ".join(mounts))
        if changed or any(job.container for job in definition.jobs):
            self._log(state, None, "system", "Caching pip, poetry, uv, npm and pnpm downloads between jobs")

    async def _start_kstack(self, state: _State) -> None:
        """Bring up the kstack dev stack the repository declares (``kstack: {app}``); never fails the run."""
        repo = state.spec.repository
        if repo is None or repo.kstack is None:
            return
        client = KstackClient.from_settings(self.settings, self.kstack_transport)
        source = state.run.source
        repo_url = source.url
        repo_path = None if repo_url else source.path or repo.path
        if not client.enabled or not (repo_url or repo_path):
            reason = "kstack.url is not set" if not client.enabled else "it needs a repository URL or local path"
            self._log(state, None, "system", f"warning: kstack:{repo.kstack.app} skipped, {reason}")
            return
        self._log(state, None, "system", f"Starting kstack {repo.kstack.app} for {source.ref or 'the current branch'}")
        commit = state.run.commit
        lease = await client.acquire(
            repo.kstack.app,
            repo_url=repo_url,
            repo_path=repo_path,
            branch=source.ref,
            sha=commit.sha if commit and repo_url else None,
            patch=source.patch if repo_url else None,
            run_id=state.run.id,
        )
        if lease is None:
            self._log(state, None, "system", "warning: kstack unavailable, continuing without it")
            return
        state.kstack_lease = lease
        status = lease.instance.get("status")
        if status != "running":
            self._log(state, None, "system", f"warning: kstack {lease.instance['id']} is {status}, not running")
            if not lease.created:
                state.kstack_lease = None
            lease.env = {}
            return
        self._log(state, None, "system", f"kstack {lease.instance['id']} is running: {', '.join(sorted(lease.env))}")

    async def _release_kstack(self, state: _State) -> None:
        """Delete (no purge) the stack this run created."""
        lease = state.kstack_lease
        if lease is not None and lease.created:
            await KstackClient.from_settings(self.settings, self.kstack_transport).release(lease)

    async def _provide_node(self, state: _State, definition: PipelineDefinition, checkout: Checkout) -> None:
        """Mount a Node.js binary into job containers (act) when a selected job brings its own ``container:`` image."""
        wanted = {job.id for job in state.run.jobs}
        if (
            definition.provider != "github"
            or not self.settings.get_bool("runner.node_for_containers")
            or not any(job.container and job.id in wanted for job in definition.jobs)
        ):
            return
        version = self.settings.get_str("runner.node_version")
        try:
            node = await self.node_provider(self._scratch.parent / "node", version)
            mount_node_in_checkout(checkout.path, node)
        except (OSError, RuntimeError, ValueError, tarfile.TarError) as error:
            message = f"warning: could not provide Node.js {version} for job containers: {error}"
            self._log(state, None, "system", message)
            return
        self._log(state, None, "system", f"Mounting Node.js {version} into job containers (jobs with `container:`)")

    async def _run_pipeline(self, state: _State, checkout: Checkout) -> None:
        run = state.run
        definition = await load_definition(checkout.path, state.spec.provider)
        run.provider = definition.provider
        await self._resolve_env_commands(state, checkout)
        request = self._request(state, checkout, definition)
        scope = scoped_workflows(definition, request.workflows, run.selected_jobs or run.job)
        fallback = fallback_event(definition, scope, run.event)
        if fallback:
            self._log(
                state,
                None,
                "system",
                f"warning: no workflow is triggered by event '{run.event}'; using '{fallback}' instead.",
            )
            run.event = fallback
            request = self._request(state, checkout, definition)
        run.jobs = select_jobs(definition, scope, run.selected_jobs or run.job, run.event, with_needs=not run.no_deps)
        self._warn_unmet_needs(state, definition.provider)
        await self._provide_node(state, definition, checkout)
        self._cache_in_containers(state, definition, checkout)
        await self._edit_checkout(state, checkout, definition, request)
        run.status = "running"
        self._save_publish(run)
        for warning in definition.warnings:
            self._log(state, None, "system", f"warning: {warning}")
        runner = self.runners.get(definition.provider)
        if runner is None:
            message = f"no runner available for {definition.provider}"
            raise SourceError(message)
        timeout = self.settings.get_int("runner.run_timeout_minutes") * 60
        emit = self._emitter(state)
        label = f"{RUN_LABEL}={run.id}" if definition.provider == "github" else None
        state.sampler = self.sampler_factory(request.docker_host, label)
        sampling = asyncio.create_task(state.sampler.run(), name=f"sampler-{run.id}")
        state.exec_task = asyncio.ensure_future(runner.execute(request, emit))
        try:
            result = await asyncio.wait_for(state.exec_task, timeout)
        except asyncio.CancelledError:
            if state.fail_fast_job is None or state.cancel_requested or self._stopping:
                raise
            self._settle_fail_fast(state)
            return
        except TimeoutError:
            minutes = timeout // 60
            state.timed_out = True
            self._log(state, None, "system", f"Run timed out after {minutes} minutes")
            self._settle(run, "error", f"timed out after {minutes} minutes")
            return
        finally:
            state.exec_task = None
            sampling.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sampling
            run.resources = state.sampler.summary()
            self.metrics.save(run.id, state.sampler.samples)
        self._settle_result(state, request.event, result)

    def _settle_result(self, state: _State, event: str | None, result: RunResult) -> None:
        """Settle the run from the runner's exit code and the job statuses it reported."""
        run = state.run
        if result.exit_code == 0:
            self._settle_finished(state, event)
        elif any(job.status == "failed" for job in run.jobs):
            self._settle(run, "failed", None)
        else:
            detail = " | ".join(result.stderr_tail[-3:]) or f"runner exited with code {result.exit_code}"
            self._settle(run, "error", detail)

    def _settle_fail_fast(self, state: _State) -> None:
        """Settle a run stopped by ``runner.fail_fast``: unfinished jobs become cancelled, the run ``failed``."""
        run = state.run
        now = utcnow()
        for job in run.jobs:
            if job.status in {"pending", "running"}:
                if job.status == "running":
                    job.finished_at = now
                    job.duration_seconds = duration_between(job.started_at, now)
                job.status = "cancelled"
        self._settle(run, "failed", None)

    def _settle_finished(self, state: _State, event: str | None) -> None:
        """Settle a run whose runner exited 0: ``skipped`` (with a hint) when no job ran, else ``success``."""
        run = state.run
        if not all(job.status in {"pending", "skipped"} for job in run.jobs):
            self._settle(run, "success", None)
            return
        self._log(
            state,
            None,
            "system",
            f"warning: no job ran for event '{event or 'push'}'; every job was skipped or no workflow is triggered by "
            "it (check the jobs' `if:` conditions and the workflow's `on:` triggers, or pick another event). The run "
            "is marked skipped.",
        )
        self._settle(run, "skipped", None)

    def _warn_unmet_needs(self, state: _State, provider: str) -> None:
        """Warn that ``no_deps`` leaves ``needs:`` unrun, so ``if:`` conditions on ``needs.*`` see nothing."""
        if not state.run.no_deps or provider != "github":
            return
        selected = {job.id for job in state.run.jobs}
        missing = {job.id: [n for n in job.needs if n not in selected] for job in state.run.jobs}
        missing = {job: needs for job, needs in missing.items() if needs}
        if not missing:
            return
        detail = "; ".join(f"{job} needs {', '.join(needs)}" for job, needs in missing.items())
        self._log(
            state,
            None,
            "system",
            f"warning: no_deps runs only the selected jobs, so their `needs:` do not run ({detail}). Conditions "
            "reading `needs.<job>.outputs` / `result` see empty values and these jobs are likely to be skipped.",
        )

    # state helpers -------------------------------------------------------------------------------------------

    def _emitter(self, state: _State) -> Emit:
        def emit(event: RunnerEvent) -> None:
            if isinstance(event, Output):
                self._log(state, event.job, event.stream, event.text)
            elif isinstance(event, JobUpdate):
                self._apply_job(state.run, event)
                self._fail_fast(state, event)
            elif isinstance(event, StepUpdate):
                self._apply_step(state.run, event)

        return emit

    def _fail_fast(self, state: _State, event: JobUpdate) -> None:
        """With ``runner.fail_fast`` on, stop the whole run as soon as one job fails."""
        task = state.exec_task
        if event.status != "failed" or state.fail_fast_job or task is None or task.done():
            return
        if not self.settings.get_bool("runner.fail_fast"):
            return
        state.fail_fast_job = event.job
        self._log(state, None, "system", f"Job {event.job} failed: cancelling the remaining jobs (fail fast)")
        task.cancel()

    @staticmethod
    def _job(run: Run, job_id: str) -> RunJob:
        for job in run.jobs:
            if job.id == job_id:
                return job
        job = RunJob(id=job_id, name=job_id.rsplit("/", 1)[-1])
        run.jobs.append(job)
        return job

    def _apply_job(self, run: Run, event: JobUpdate) -> None:
        job = self._job(run, event.job)
        if event.status == "running":
            if job.status != "pending":
                return
            job.started_at = utcnow()
        elif job.status in _FINAL_JOB_STATUSES:
            return
        else:
            job.finished_at = utcnow()
            job.duration_seconds = duration_between(job.started_at, job.finished_at)
        job.status = event.status
        self._save_publish(run)

    def _apply_step(self, run: Run, event: StepUpdate) -> None:
        job = self._job(run, event.job)
        step = next(
            (s for s in reversed(job.steps) if s.name == event.step and s.status in {"pending", "running"}), None
        )
        if step is None:
            step = RunStep(name=event.step)
            job.steps.append(step)
        step.status = event.status
        if event.duration_seconds is not None:
            step.duration_seconds = event.duration_seconds
        self._save_publish(run)

    def _settle(self, run: Run, status: RunStatus, error: str | None) -> None:
        """Move ``run`` to a final status and settle the jobs that never finished."""
        now = utcnow()
        for job in run.jobs:
            if job.status == "pending":
                job.status = "cancelled" if status == "cancelled" else "skipped"
            elif job.status == "running":
                job.status = {"cancelled": "cancelled", "success": "success"}.get(status, "failed")
                job.finished_at = now
                job.duration_seconds = duration_between(job.started_at, now)
            for step in job.steps:
                if step.status in {"pending", "running"}:
                    step.status = (
                        "cancelled" if status == "cancelled" else ("skipped" if job.status == "skipped" else job.status)
                    )
        run.status = status
        run.error = error
        run.finished_at = now
        run.started_at = run.started_at or now
        run.duration_seconds = duration_between(run.started_at, now)

    def _log(self, state: _State, job: str | None, stream: Stream, text: str) -> None:
        state.seq += 1
        line = LogLine(seq=state.seq, ts=utcnow(), job=job, stream=stream, text=text)
        self.logs.append(state.run.id, line)
        self.bus.publish(BusEvent("log", state.run.id, line.model_dump()))
        # Every "system"/"warning: ..." line also lands on the run itself (`Run.warnings`), not only the log -
        # so a caller that only ever reads the final run (not the log stream) still gets the real reason behind
        # e.g. a `skipped` status (no_deps emptying a needs context, no workflow triggered by the event, ...)
        # instead of having to parse log text for it. Persisted whenever the run itself is next saved (`_execute`'s
        # `finally`), same as every other mutation this method's callers make to `state.run` before that save.
        if stream == "system" and text.startswith("warning:"):
            state.run.warnings.append(text)

    def _publish_run(self, run: Run) -> None:
        self.bus.publish(BusEvent("run", run.id, run.model_dump()))

    def _save_publish(self, run: Run) -> None:
        self.db.save_run(run)
        self._publish_run(run)

    def _drop(self, run_id: str) -> None:
        """Delete a finished run with its logs and metrics, and its uploaded tree once no other run uses it."""
        run = self.db.get_run(run_id)
        self.db.delete_run(run_id)
        self.logs.delete(run_id)
        self.metrics.delete(run_id)
        upload = run.source.upload if run else None
        if upload and not self.db.count_runs_with_upload(upload):
            self.sources.uploads.delete(upload)

    def _prune(self) -> None:
        keep = self.settings.get_int("runner.keep_runs")
        for run_id in self.db.oldest_finished_runs(keep):
            if run_id not in self._states:
                self._drop(run_id)
                logger.info("run_pruned", extra={"run_id": run_id})

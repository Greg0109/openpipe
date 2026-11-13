"""Pydantic models of the API contract (see ``docs/references/design/architecture.md`` section 3)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


Provider = Literal["github", "gitlab"]
SourceKind = Literal["git", "local"]
RunStatus = Literal["queued", "preparing", "running", "success", "failed", "skipped", "cancelled", "error"]
JobStatus = Literal["pending", "running", "success", "failed", "skipped", "cancelled"]
FollowMode = Literal["branches", "commits"]
Trigger = Literal["manual", "watcher", "api", "cli"]
ScopeKind = Literal["changed", "files"]
Stream = Literal["stdout", "stderr", "system"]

FINAL_RUN_STATUSES: frozenset[str] = frozenset({"success", "failed", "skipped", "cancelled", "error"})
ACTIVE_RUN_STATUSES: frozenset[str] = frozenset({"queued", "preparing", "running"})


def utcnow() -> str:
    """Return the current UTC time as an ISO-8601 string (second precision, ``Z`` suffix)."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def parse_ts(value: str) -> datetime:
    """Parse a timestamp produced by :func:`utcnow`."""
    return datetime.fromisoformat(value)


class Model(BaseModel):
    """Base model: forbids nothing, but keeps assignment validation off for speed."""

    model_config = ConfigDict(extra="ignore")


class CommitInfo(Model):
    """Metadata of one git commit."""

    sha: str
    short_sha: str
    message: str
    author: str
    email: str
    date: str


RegistryProvider = Literal["aws-codeartifact", "gcp-artifact-registry", "azure-artifacts"]
DEFAULT_TOKEN_VARIABLES: dict[str, str] = {
    "aws-codeartifact": "CODEARTIFACT_TOKEN",
    "gcp-artifact-registry": "GCP_ARTIFACT_TOKEN",
    "azure-artifacts": "AZURE_ARTIFACTS_TOKEN",
}


class RegistryLogin(Model):
    """A package-registry login of a repository: its token is fetched on the host before every run."""

    provider: RegistryProvider
    variable: str = Field(default="", pattern=r"^([A-Za-z_][A-Za-z0-9_]*)?$")
    profile: str = ""
    region: str = ""
    domain: str = ""
    domain_owner: str = Field(default="", pattern=r"^(\d{12})?$")
    export_credentials: bool = False

    @model_validator(mode="after")
    def _check(self) -> RegistryLogin:
        if self.provider == "aws-codeartifact" and not (self.domain and self.domain_owner):
            message = "aws-codeartifact needs domain and domain_owner"
            raise ValueError(message)
        if not self.variable:
            self.variable = DEFAULT_TOKEN_VARIABLES[self.provider]
        return self


DEFAULT_SCOPE_FULL_ON = [
    "pyproject.toml",
    "uv.lock",
    "package.json",
    "package-lock.json",
    "**/conftest.py",
    ".github/**",
    ".gitlab-ci.yml",
    "flake.nix",
    "flake.lock",
]


class ScopeMap(Model):
    """Which file to run for a changed one, e.g. ``src/**/*.py`` -> ``tests/small/test_{stem}.py``."""

    pattern: str  # glob of a changed file
    to: str  # template: {path} {dir} {name} {stem}; used when the file exists in the checkout


class ScopeRule(Model):
    """
    How one step narrows to the changed files when a run has ``scope: changed``.

    ``files`` (globs of changed files, passed as they are) and ``map`` select the files; ``command`` is the shell
    command that replaces the step's, with ``{files}`` for the selection. Nothing selected: the step does nothing.
    """

    step: str  # GitHub: the step's name; GitLab: the exact script line
    command: str
    job: str | None = None  # a job id or name; default: every job that has the step
    files: list[str] = Field(default_factory=list)
    map: list[ScopeMap] = Field(default_factory=list)


class KstackDependency(Model):
    """A kstack dev stack the repository's jobs need (``kstack: {app: pmo}``); needs ``kstack.url`` to be set."""

    app: Literal["pmo", "financial"]


class Repository(Model):
    """A repository registered in OpenPipe."""

    id: str
    name: str
    kind: SourceKind
    url: str | None = None
    path: str | None = None
    branches: list[str] = Field(default_factory=lambda: ["main"])
    follow_mode: FollowMode = "branches"
    follow_authors: list[str] = Field(default_factory=list)
    auto_run: bool = True
    workflows: list[str] = Field(default_factory=list)
    event: str = "push"
    env: dict[str, str] = Field(default_factory=dict)
    env_commands: list[str] = Field(default_factory=list)
    registries: list[RegistryLogin] = Field(default_factory=list)
    skip_actions: list[str] = Field(default_factory=list)
    scope_rules: list[ScopeRule] = Field(default_factory=list)
    scope_full_on: list[str] = Field(default_factory=lambda: list(DEFAULT_SCOPE_FULL_ON))  # changes forcing a full run
    kstack: KstackDependency | None = None
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)
    last_checked_at: str | None = None
    heads: dict[str, str] = Field(default_factory=dict)


class RepositoryCreate(Model):
    """Body of ``POST /api/repositories``; the server fills ``id`` (when omitted), timestamps and heads."""

    id: str | None = None
    name: str | None = None
    kind: SourceKind | None = None
    url: str | None = None
    path: str | None = None
    branches: list[str] = Field(default_factory=lambda: ["main"])
    follow_mode: FollowMode = "branches"
    follow_authors: list[str] = Field(default_factory=list)
    auto_run: bool = True
    workflows: list[str] = Field(default_factory=list)
    event: str = "push"
    env: dict[str, str] = Field(default_factory=dict)
    env_commands: list[str] = Field(default_factory=list)
    registries: list[RegistryLogin] = Field(default_factory=list)
    skip_actions: list[str] = Field(default_factory=list)
    scope_rules: list[ScopeRule] = Field(default_factory=list)
    scope_full_on: list[str] = Field(default_factory=lambda: list(DEFAULT_SCOPE_FULL_ON))
    kstack: KstackDependency | None = None


class RepositoryPatch(Model):
    """Body of ``PATCH /api/repositories/{id}``: every field is optional."""

    name: str | None = None
    url: str | None = None
    path: str | None = None
    branches: list[str] | None = None
    follow_mode: FollowMode | None = None
    follow_authors: list[str] | None = None
    auto_run: bool | None = None
    workflows: list[str] | None = None
    event: str | None = None
    env: dict[str, str] | None = None
    env_commands: list[str] | None = None
    registries: list[RegistryLogin] | None = None
    skip_actions: list[str] | None = None
    scope_rules: list[ScopeRule] | None = None
    scope_full_on: list[str] | None = None
    kstack: KstackDependency | None = None


class PipelineJob(Model):
    """One job of a detected pipeline."""

    id: str
    name: str
    stage: str
    needs: list[str] = Field(default_factory=list)
    image: str | None = None
    steps: list[str] = Field(default_factory=list)
    allow_failure: bool = False
    when: str | None = None
    container: bool = False  # the job declares its own ``container:`` image (GitHub)


class WorkflowInfo(Model):
    """A GitHub workflow file."""

    name: str
    file: str
    events: list[str] = Field(default_factory=list)


class PipelineDefinition(Model):
    """Parsed pipeline of a checkout."""

    provider: Provider
    files: list[str] = Field(default_factory=list)
    workflows: list[WorkflowInfo] = Field(default_factory=list)
    stages: list[str] = Field(default_factory=list)
    jobs: list[PipelineJob] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    available_providers: list[Provider] = Field(default_factory=list)


class RunStep(Model):
    """One step of a run job."""

    name: str
    status: JobStatus = "pending"
    duration_seconds: float | None = None


class RunJob(Model):
    """Live state of one job inside a run."""

    id: str
    name: str
    stage: str = ""
    needs: list[str] = Field(default_factory=list)
    status: JobStatus = "pending"
    started_at: str | None = None
    finished_at: str | None = None
    duration_seconds: float | None = None
    steps: list[RunStep] = Field(default_factory=list)


MAX_PATCH_BYTES = 2_000_000


class RunSource(Model):
    """Where a run's code comes from; ``patch`` (a ``git diff --binary`` of uncommitted work) is applied on top."""

    kind: SourceKind
    url: str | None = None
    path: str | None = None
    upload: str | None = None  # id of an uploaded working tree (kind "local", no server path)
    label: str | None = None  # display name of an upload (the client directory name)
    ref: str | None = None
    # The branch the run is about, when known: watcher runs (``ref`` is the branch), or a client that runs a commit
    # sha and says which branch it belongs to (merger runs a pull request's head sha). Display / filtering only.
    branch: str | None = None
    patch: str | None = Field(default=None, max_length=MAX_PATCH_BYTES)


class ResourceSample(Model):
    """One reading of the containers a run uses; ``t`` is seconds since sampling started."""

    t: float
    cpu_percent: float = 0.0
    memory_bytes: int = 0
    containers: int = 0


class ResourceSummary(Model):
    """Peak and average resource use of a run (sampled from ``docker stats``)."""

    peak_memory_bytes: int = 0
    peak_cpu_percent: float = 0.0
    avg_cpu_percent: float = 0.0
    peak_containers: int = 0
    samples: int = 0
    scope: Literal["run", "engine"] = "run"


class RunResources(Model):
    """Body of ``GET /api/runs/{id}/resources``."""

    summary: ResourceSummary | None = None
    samples: list[ResourceSample] = Field(default_factory=list)
    live: bool = False


class Run(Model):
    """One pipeline execution."""

    id: str
    number: int
    repository_id: str | None = None
    source: RunSource
    commit: CommitInfo | None = None
    provider: Provider
    trigger: Trigger = "manual"
    status: RunStatus = "queued"
    jobs: list[RunJob] = Field(default_factory=list)
    workflow: str | None = None
    job: str | None = None
    selected_jobs: list[str] = Field(default_factory=list)  # several chosen jobs executed as ONE run
    no_deps: bool = False  # the chosen job(s) ran without the jobs they `needs:`
    scope: ScopeKind | None = None  # "changed" / "files": steps with a scope rule only run on those files
    scope_files: list[str] = Field(default_factory=list)  # the files that scope selected (empty when full or unscoped)
    event: str = "push"
    created_at: str = Field(default_factory=utcnow)
    started_at: str | None = None
    finished_at: str | None = None
    duration_seconds: float | None = None
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)  # every "warning: ..." system log line, in order (see _log)
    attempt: int = 1  # automatic reruns (`runner.retries`) increment this; 1 = the first execution
    resources: ResourceSummary | None = None


class RetryRequest(Model):
    """Optional body of ``POST /api/runs/{id}/retry``: rerun only some jobs of the run (default: the whole run)."""

    jobs: list[str] = Field(default_factory=list)  # job ids or names of the run
    failed_only: bool = False  # the jobs that failed or were cancelled
    no_deps: bool | None = None  # run them without their `needs:`; None = same as the retried run


class StepPlan(Model):
    """What to change in one job's steps for a single run (GitHub workflows): drop steps, replace what one runs."""

    job: str  # a job id as listed by detect, e.g. "ci.yml/test"
    skip: list[str] = Field(default_factory=list)  # names of steps to leave out (match is case-insensitive)
    commands: dict[str, str] = Field(default_factory=dict)  # step name -> shell command that replaces its `run:`


class RunCreate(Model):
    """Body of ``POST /api/runs``."""

    repository_id: str | None = None
    url: str | None = None
    path: str | None = None
    ref: str | None = None
    branch: str | None = None  # the branch ``ref`` belongs to (display / filtering; defaults to a non-sha ``ref``)
    patch: str | None = Field(default=None, max_length=MAX_PATCH_BYTES)
    workflow: str | None = None
    job: str | None = None
    jobs: list[str] | None = None  # run exactly these jobs together, as one run (instead of one `job`)
    no_deps: bool = False  # run the chosen job(s) without the jobs they `needs:`
    step_plans: list[StepPlan] | None = None  # per-job step edits for this run only (GitHub workflows)
    scope: ScopeKind | None = None  # "changed": narrow the steps that have a scope rule to the changed files
    files: list[str] | None = None  # explicit files for the scope rules instead of the git diff (implies scope "files")
    event: str | None = None
    provider: Provider | None = None


class RunList(Model):
    """Paginated runs."""

    items: list[Run]
    total: int


class LogLine(Model):
    """One line of run output."""

    seq: int
    ts: str
    job: str | None = None
    stream: Stream = "stdout"
    text: str


class DetectRequest(Model):
    """Body of ``POST /api/detect``."""

    url: str | None = None
    path: str | None = None
    ref: str | None = None
    provider: Provider | None = None


class DockerInfo(Model):
    """State of the Docker engine."""

    available: bool
    mode: str
    version: str | None = None
    error: str | None = None


class ToolVersions(Model):
    """Versions of the external tools (``None`` when not installed)."""

    git: str | None = None
    act: str | None = None
    gitlab_ci_local: str | None = None


class HostInfo(Model):
    """The machine OpenPipe runs on, so a client juggling several instances can tell them apart and size them."""

    hostname: str
    platform: str
    cpu_count: int
    memory_total_bytes: int | None = None
    memory_available_bytes: int | None = None
    load_average: list[float] | None = None


class LoadInfo(Model):
    """How busy this instance is right now (clients pick the least busy instance with it)."""

    running: int = 0
    queued: int = 0
    max_concurrent_runs: int = 1


class SystemInfo(Model):
    """Body of ``GET /api/system``."""

    version: str
    docker: DockerInfo
    tools: ToolVersions
    workspace_dir: str
    state_dir: str
    local_roots: list[str]
    paused: bool = False
    host: HostInfo | None = None
    load: LoadInfo | None = None
    aws_token_state: Literal["ok", "needs_login", "unknown"] = "unknown"  # noqa: S105 (a state, not a secret)


class SetupSteps(Model):
    """Which setup steps are satisfied."""

    docker: bool
    git: bool
    workspace: bool
    repositories: bool


class SetupStatus(Model):
    """Body of ``GET /api/setup/status``."""

    completed: bool
    steps: SetupSteps


class SettingsField(Model):
    """One editable setting as shown by the Settings page."""

    key: str
    group: str
    label: str
    description: str
    type: Literal["string", "int", "bool", "select", "password", "list", "map"]
    value: Any = None
    default: Any = None
    options: list[str] | None = None
    min: float | None = None
    max: float | None = None
    unit: str | None = None
    locked: bool = False
    is_set: bool | None = None
    restart_required: bool | None = None


class SettingsResponse(Model):
    """Body of the settings endpoints."""

    fields: list[SettingsField]


class SyncResult(Model):
    """Body of ``POST /api/repositories/{id}/sync``."""

    branches: list[str]
    heads: dict[str, str]


class BranchInfo(Model):
    """A remote branch and its tip commit."""

    name: str
    sha: str
    commit: CommitInfo


class DayStat(Model):
    """Runs of one day."""

    date: str
    success: int
    failed: int


class Stats(Model):
    """Body of ``GET /api/stats``."""

    total_runs: int
    success_rate: float
    avg_duration_seconds: float | None
    running: int
    queued: int
    by_day: list[DayStat]


class FsEntry(Model):
    """One directory entry of the file browser."""

    name: str
    path: str
    is_dir: bool
    has_pipeline: bool


class FsListing(Model):
    """Body of ``GET /api/fs/browse``."""

    path: str
    parent: str | None
    entries: list[FsEntry]

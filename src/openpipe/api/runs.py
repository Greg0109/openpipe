"""Run endpoints."""

import asyncio
import re
from pathlib import Path, PurePosixPath
from typing import Annotated

from fastapi import APIRouter, Form, Response, UploadFile, status
from pydantic import TypeAdapter

from openpipe.api.deps import Svc
from openpipe.api.detect import source_of
from openpipe.api.repositories import get_repo
from openpipe.errors import NotFoundError, OpenPipeError, SourceError, ValidationFailedError
from openpipe.models import (
    LogLine,
    Provider,
    Repository,
    RetryRequest,
    Run,
    RunCreate,
    RunList,
    RunResources,
    RunSource,
    ScopeKind,
    StepPlan,
)
from openpipe.run_manager import RunSpec
from openpipe.services import Services


router = APIRouter(tags=["runs"])

_SCP_URL = re.compile(r"^(?:[^@/]+@)?([^:/]+):(?!//)(.+)$")


def normalize_git_url(url: str) -> str:
    """Reduce a git URL to ``host/path`` so the https, ssh and scp forms of one repository compare equal."""
    text = url.strip()
    if "://" in text:
        text = text.split("://", 1)[1].rsplit("@", 1)[-1]
    elif match := _SCP_URL.match(text):
        text = f"{match.group(1)}/{match.group(2)}"
    return text.removesuffix("/").removesuffix(".git").removesuffix("/").lower()


_ORIGIN_URL = re.compile(r'\[remote "origin"\][^\[]*?^\s*url\s*=\s*(\S+)', re.MULTILINE)


def local_origin_url(path: str) -> str | None:
    """Return the ``origin`` URL of a local checkout, read from ``.git/config`` (git refuses foreign owners)."""
    try:
        text = (Path(path) / ".git" / "config").read_text(encoding="utf-8")
    except OSError:
        return None
    match = _ORIGIN_URL.search(text)
    return match.group(1) if match else None


def repository_for_url(svc: Services, url: str) -> Repository | None:
    """Return the registered repository (git URL, or local checkout whose ``origin`` is that URL) for ``url``."""
    wanted = normalize_git_url(url)
    for repo in svc.db.list_repositories():
        known = repo.url or (local_origin_url(repo.path) if repo.path else None)
        if known and normalize_git_url(known) == wanted:
            return repo
    return None


def get_run(svc: Services, run_id: str) -> Run:
    """Return a run or raise 404."""
    run = svc.db.get_run(run_id)
    if run is None:
        message = f"run not found: {run_id}"
        raise NotFoundError(message)
    return run


@router.get("/runs")
async def list_runs(
    svc: Svc,
    repository_id: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> RunList:
    """List runs, newest first."""
    items, total = svc.db.list_runs(repository_id, status, max(1, min(limit, 500)), max(0, offset))
    return RunList(items=items, total=total)


def parse_step_plans(raw: str | None) -> list[StepPlan]:
    """Parse the JSON ``step_plans`` form field of an upload run (422 when it is not a list of step plans)."""
    if not raw or not raw.strip():
        return []
    try:
        return TypeAdapter(list[StepPlan]).validate_json(raw)
    except ValueError as error:
        message = f"step_plans must be a JSON list of {{job, skip, commands}}: {error}"
        raise ValidationFailedError(message) from error


_SHA = re.compile(r"[0-9a-f]{7,40}")


def scope_of(scope: ScopeKind | None, files: list[str] | None) -> ScopeKind | None:
    """Return the effective scope: explicit ``files`` mean ``"files"``; they cannot be combined with ``"changed"``."""
    if not files:
        if scope == "files":
            message = "scope 'files' needs files"
            raise ValidationFailedError(message)
        return scope
    if scope == "changed":
        message = "files and scope 'changed' cannot be combined"
        raise ValidationFailedError(message)
    for name in files:
        pure = PurePosixPath(name.replace("\\", "/"))
        if not name.strip() or pure.is_absolute() or ".." in pure.parts:
            message = f"file '{name}' must be a path relative to the repository root"
            raise ValidationFailedError(message)
    return "files"


def branch_of(branch: str | None, ref: str | None) -> str | None:
    """Return the run's branch: the one given, else ``ref`` when it names a branch rather than a commit sha."""
    if branch and branch.strip():
        return branch.strip()
    if ref and not _SHA.fullmatch(ref.strip().lower()):
        return ref.strip().removeprefix("refs/heads/")
    return None


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
async def create_run(body: RunCreate, svc: Svc) -> Run:
    """Queue a run of a registered repository, a git URL or a local path."""
    if body.repository_id:
        repo = get_repo(svc, body.repository_id)
        if body.path:
            # Another checkout of this repository (a worktree, an agent's clone): run it with the repository's settings.
            source = source_of(None, body.path, body.ref, body.patch)
        else:
            source = RunSource(kind=repo.kind, url=repo.url, path=repo.path, ref=body.ref, patch=body.patch)
    elif body.url or body.path:
        repo = repository_for_url(svc, body.url) if body.url else None
        source = source_of(body.url, body.path, body.ref, body.patch)
    else:
        message = "provide repository_id, url or path"
        raise ValidationFailedError(message)
    source.branch = branch_of(body.branch, body.ref)
    spec = RunSpec(
        source=source,
        repository=repo,
        workflow=body.workflow,
        job=body.job,
        jobs=list(body.jobs or []),
        no_deps=body.no_deps,
        step_plans=list(body.step_plans or []),
        scope=scope_of(body.scope, body.files),
        files=list(body.files or []),
        event=body.event,
        provider=body.provider,
        ignore_rules=body.ignore_rules,
        trigger="api",
    )
    return await svc.run_manager.enqueue(spec)


@router.post("/runs/upload", status_code=status.HTTP_202_ACCEPTED)
async def create_upload_run(
    svc: Svc,
    archive: UploadFile,
    label: Annotated[str | None, Form()] = None,
    repository_id: Annotated[str | None, Form()] = None,
    origin: Annotated[str | None, Form()] = None,
    workflow: Annotated[str | None, Form()] = None,
    job: Annotated[str | None, Form()] = None,
    no_deps: Annotated[bool, Form()] = False,
    step_plans: Annotated[str | None, Form()] = None,
    scope: Annotated[ScopeKind | None, Form()] = None,
    files: Annotated[list[str] | None, Form()] = None,
    event: Annotated[str | None, Form()] = None,
    provider: Annotated[Provider | None, Form()] = None,
) -> Run:
    """
    Queue a run of a working tree sent by the client (``tar.gz`` of its files), no push and no shared disk needed.

    ``origin`` (the client's ``git remote get-url origin``) selects the registered repository whose settings apply.
    ``step_plans`` is the JSON list of per-job step edits and ``scope`` narrows the steps with a scope rule to the
    changed files (see ``POST /runs``).
    """
    plans = parse_step_plans(step_plans)
    max_bytes = svc.settings.get_int("paths.max_upload_mb") * 1024 * 1024
    if max_bytes and (archive.size or 0) > max_bytes:
        message = f"archive is larger than {max_bytes // 1024 // 1024} MB (paths.max_upload_mb)"
        raise SourceError(message)
    repo = get_repo(svc, repository_id) if repository_id else repository_for_url(svc, origin) if origin else None
    upload_id = await asyncio.to_thread(svc.sources.uploads.save, archive.file, max_bytes)
    source = RunSource(kind="local", upload=upload_id, label=(label or "").strip()[:100] or None)
    spec = RunSpec(
        source=source,
        repository=repo,
        workflow=workflow,
        job=job,
        no_deps=no_deps,
        step_plans=plans,
        scope=scope_of(scope, files),
        files=list(files or []),
        event=event,
        provider=provider,
        trigger="api",
    )
    try:
        return await svc.run_manager.enqueue(spec)
    except OpenPipeError:
        svc.sources.uploads.delete(upload_id)
        raise


@router.get("/runs/{run_id}")
async def read_run(run_id: str, svc: Svc) -> Run:
    """Return one run."""
    return get_run(svc, run_id)


@router.get("/runs/{run_id}/resources")
async def run_resources(run_id: str, svc: Svc) -> RunResources:
    """CPU / memory samples of the containers of a run (live while it executes)."""
    get_run(svc, run_id)
    return svc.run_manager.resources(run_id)


@router.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: str, svc: Svc) -> Run:
    """Cancel a queued or running run (409 when already finished)."""
    return await svc.run_manager.cancel(run_id)


@router.post("/runs/{run_id}/retry", status_code=status.HTTP_202_ACCEPTED)
async def retry_run(run_id: str, svc: Svc, body: RetryRequest | None = None) -> Run:
    """Start a new run with the same source; ``jobs`` / ``failed_only`` rerun only those jobs (``no_deps``: alone)."""
    body = body or RetryRequest()
    return await svc.run_manager.retry(run_id, body.jobs, body.failed_only, body.no_deps)


@router.delete("/runs")
async def delete_finished_runs(svc: Svc, repository_id: str | None = None, status: str | None = None) -> dict[str, int]:
    """Delete the finished runs matching the filters (history cleanup); active runs are never touched."""
    return {"deleted": svc.run_manager.delete_finished(repository_id, status)}


@router.delete("/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_run(run_id: str, svc: Svc) -> Response:
    """Delete a finished run and its logs."""
    svc.run_manager.delete(run_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/runs/{run_id}/logs")
async def run_logs(run_id: str, svc: Svc, job: str | None = None, after: int = 0) -> list[LogLine]:
    """Return log lines with ``seq > after`` (optionally only one job)."""
    get_run(svc, run_id)
    return svc.logs.read(run_id, job=job, after=after)

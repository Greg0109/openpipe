"""Repository CRUD, sync, branches and pipeline preview."""

import logging
from pathlib import Path

from fastapi import APIRouter, Response, status

from openpipe.api.deps import Svc
from openpipe.errors import ConflictError, NotFoundError, ValidationFailedError
from openpipe.models import (
    BranchInfo,
    PipelineDefinition,
    Repository,
    RepositoryCreate,
    RepositoryPatch,
    RunSource,
    SyncResult,
    utcnow,
)
from openpipe.services import Services
from openpipe.sources import slug_from_target, slugify, validate_local_path


logger = logging.getLogger(__name__)
router = APIRouter(tags=["repositories"])

_URL_PREFIXES = ("https://", "http://", "ssh://", "git://", "file://", "git@")


def get_repo(svc: Services, repo_id: str) -> Repository:
    """Return a repository or raise 404."""
    repo = svc.db.get_repository(repo_id)
    if repo is None:
        message = f"repository not found: {repo_id}"
        raise NotFoundError(message)
    return repo


def _validate_target(svc: Services, kind: str, url: str | None, path: str | None) -> tuple[str | None, str | None]:
    if kind == "git":
        if not url or not url.startswith(_URL_PREFIXES):
            message = "a git repository needs a url (https://..., ssh://... or git@host:path)"
            raise ValidationFailedError(message)
        return url.strip(), None
    if not path:
        message = "a local repository needs a path"
        raise ValidationFailedError(message)
    return None, str(validate_local_path(path, svc.settings.get_list("paths.local_roots")))


def _unique_id(svc: Services, wanted: str) -> str:
    existing = {r.id for r in svc.db.list_repositories()}
    candidate, n = wanted, 2
    while candidate in existing:
        candidate, n = f"{wanted}-{n}", n + 1
    return candidate


def _display_name(url: str | None, path: str | None) -> str:
    if url:
        return "/".join(url.removesuffix(".git").rstrip("/").replace(":", "/").split("/")[-2:])
    return Path(path or "").name


@router.get("/repositories")
async def list_repositories(svc: Svc) -> list[Repository]:
    """List registered repositories."""
    return svc.db.list_repositories()


@router.post("/repositories", status_code=status.HTTP_201_CREATED)
async def create_repository(body: RepositoryCreate, svc: Svc) -> Repository:
    """Register a repository (kind is inferred from ``url``/``path`` when omitted)."""
    kind = body.kind or ("git" if body.url else "local")
    url, path = _validate_target(svc, kind, body.url, body.path)
    if body.id:
        repo_id = slugify(body.id)
        if svc.db.get_repository(repo_id):
            message = f"repository id already exists: {repo_id}"
            raise ConflictError(message)
    else:
        repo_id = _unique_id(svc, slug_from_target(url or path or ""))
    repo = Repository(
        id=repo_id,
        name=body.name or _display_name(url, path),
        kind=kind,
        url=url,
        path=path,
        **body.model_dump(exclude={"id", "name", "kind", "url", "path"}),
    )
    svc.db.save_repository(repo)
    logger.info("repository_created", extra={"repository": repo.id, "kind": kind})
    return repo


@router.get("/repositories/{repo_id}")
async def read_repository(repo_id: str, svc: Svc) -> Repository:
    """Return one repository."""
    return get_repo(svc, repo_id)


@router.patch("/repositories/{repo_id}")
async def update_repository(repo_id: str, body: RepositoryPatch, svc: Svc) -> Repository:
    """Update the given fields of a repository."""
    repo = get_repo(svc, repo_id)
    changes = body.model_dump(exclude_unset=True)
    if "url" in changes or "path" in changes:
        url, path = _validate_target(svc, repo.kind, changes.get("url", repo.url), changes.get("path", repo.path))
        changes["url"], changes["path"] = url, path
    updated = repo.model_copy(update={**changes, "updated_at": utcnow()})
    if "branches" in changes or "url" in changes or "path" in changes:
        updated.heads = {b: s for b, s in repo.heads.items() if b in updated.branches or "*" in updated.branches}
    svc.db.save_repository(updated)
    return updated


@router.delete("/repositories/{repo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_repository(repo_id: str, svc: Svc) -> Response:
    """Delete a repository (its runs are kept)."""
    get_repo(svc, repo_id)
    svc.db.delete_repository(repo_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _target(repo: Repository) -> str:
    return (repo.url if repo.kind == "git" else repo.path) or ""


@router.post("/repositories/{repo_id}/sync")
async def sync_repository(repo_id: str, svc: Svc) -> SyncResult:
    """Fetch the repository now and list its remote branches."""
    repo = get_repo(svc, repo_id)
    target = _target(repo)
    mirror = await svc.sources.fetch_mirror(svc.sources.key_for(repo, target), target)
    heads = await svc.sources.mirror_heads(mirror)
    repo.last_checked_at = utcnow()
    svc.db.save_repository(repo)
    return SyncResult(branches=sorted(heads), heads=heads)


@router.get("/repositories/{repo_id}/branches")
async def repository_branches(repo_id: str, svc: Svc) -> list[BranchInfo]:
    """List the branches (from the local cache, fetched first) with their tip commit."""
    repo = get_repo(svc, repo_id)
    target = _target(repo)
    mirror = await svc.sources.fetch_mirror(svc.sources.key_for(repo, target), target)
    heads = await svc.sources.mirror_heads(mirror)
    return [
        BranchInfo(name=name, sha=sha, commit=await svc.sources.commit_info(mirror, sha))
        for name, sha in sorted(heads.items())
    ]


@router.get("/repositories/{repo_id}/pipeline")
async def repository_pipeline(repo_id: str, svc: Svc, ref: str | None = None) -> PipelineDefinition:
    """Parse the pipeline of a repository at ``ref`` (default branch when omitted)."""
    repo = get_repo(svc, repo_id)
    source = RunSource(kind=repo.kind, url=repo.url, path=repo.path, ref=ref)
    return await svc.detect(source, repo)

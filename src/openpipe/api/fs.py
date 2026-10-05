"""``GET /api/fs/browse``: directory browser restricted to the local roots."""

from pathlib import Path

from fastapi import APIRouter

from openpipe.api.deps import Svc
from openpipe.models import FsEntry, FsListing
from openpipe.pipelines import detect_providers
from openpipe.sources import validate_local_path


router = APIRouter(tags=["fs"])


def _entry(path: Path) -> FsEntry:
    return FsEntry(name=path.name or str(path), path=str(path), is_dir=True, has_pipeline=bool(detect_providers(path)))


def _inside(path: Path, roots: list[Path]) -> bool:
    """Whether ``path`` (symlinks resolved) stays below one of ``roots``."""
    real = path.resolve()
    return any(real == root or real.is_relative_to(root) for root in roots)


@router.get("/fs/browse")
def browse(svc: Svc, path: str = "") -> FsListing:
    """List sub-directories of ``path``; without ``path`` the local roots are shown."""
    roots = [Path(r).expanduser().resolve() for r in svc.settings.get_list("paths.local_roots")]
    existing = [r for r in roots if r.is_dir()]
    if not path:
        if len(existing) == 1:
            path = str(existing[0])
        else:
            return FsListing(path="", parent=None, entries=[_entry(r) for r in existing])
    resolved = validate_local_path(path, [str(r) for r in roots])
    parent = resolved.parent
    allowed_parent = any(parent == r or parent.is_relative_to(r) for r in roots)
    entries = [
        _entry(child.resolve())
        for child in sorted(resolved.iterdir(), key=lambda p: p.name.lower())
        if child.is_dir() and not child.name.startswith(".") and _inside(child, roots)
    ]
    return FsListing(path=str(resolved), parent=str(parent) if allowed_parent else None, entries=entries)

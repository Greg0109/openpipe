"""``POST /api/detect``."""

from fastapi import APIRouter

from openpipe.api.deps import Svc
from openpipe.errors import ValidationFailedError
from openpipe.models import DetectRequest, PipelineDefinition, RunSource


router = APIRouter(tags=["detect"])


def source_of(url: str | None, path: str | None, ref: str | None, patch: str | None = None) -> RunSource:
    """Build a :class:`RunSource` from the ``url``/``path`` of a request body."""
    if bool(url) == bool(path):
        message = "provide exactly one of url or path"
        raise ValidationFailedError(message)
    return RunSource(kind="git" if url else "local", url=url, path=path, ref=ref, patch=patch)


@router.post("/detect")
async def detect(body: DetectRequest, svc: Svc) -> PipelineDefinition:
    """Detect and parse the pipeline of a git URL or a local path."""
    return await svc.detect(source_of(body.url, body.path, body.ref), provider=body.provider)

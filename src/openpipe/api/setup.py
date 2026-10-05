"""``GET /api/setup/status``."""

import os

from fastapi import APIRouter

from openpipe.api.deps import Svc
from openpipe.docker_engine import probe_docker, tool_version
from openpipe.models import SetupStatus, SetupSteps


router = APIRouter(tags=["setup"])


def _writable(path: str) -> bool:
    try:
        os.makedirs(path, exist_ok=True)  # noqa: PTH103
    except OSError:
        return False
    return os.access(path, os.W_OK)


@router.get("/setup/status")
async def setup_status(svc: Svc) -> SetupStatus:
    """Tell the wizard which prerequisites are satisfied."""
    docker = await probe_docker(svc.settings.get_str("docker.mode"), svc.settings.get_str("docker.host"))
    return SetupStatus(
        completed=svc.settings.get_bool("setup.completed"),
        steps=SetupSteps(
            docker=docker.available,
            git=await tool_version("git") is not None,
            workspace=_writable(str(svc.workspace_dir)),
            repositories=bool(svc.db.list_repositories()),
        ),
    )

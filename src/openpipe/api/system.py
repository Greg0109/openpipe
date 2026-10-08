"""``GET /api/system``."""

import asyncio
import logging
from importlib.metadata import PackageNotFoundError, version

from fastapi import APIRouter

from openpipe.api.deps import Svc
from openpipe.docker_engine import probe_docker, tool_versions
from openpipe.models import SystemInfo


logger = logging.getLogger(__name__)
router = APIRouter(tags=["system"])


def app_version() -> str:
    """Return the installed package version."""
    try:
        return version("openpipe")
    except PackageNotFoundError:
        return "0.0.0"


@router.get("/system")
async def system_info(svc: Svc) -> SystemInfo:
    """Report docker engine and tool health plus the effective directories."""
    docker, tools = await asyncio.gather(
        probe_docker(svc.settings.get_str("docker.mode"), svc.settings.get_str("docker.host")),
        tool_versions(),
    )
    return SystemInfo(
        version=app_version(),
        docker=docker,
        tools=tools,
        workspace_dir=str(svc.workspace_dir),
        state_dir=str(svc.state_dir),
        local_roots=svc.settings.get_list("paths.local_roots"),
        paused=svc.run_manager.paused,
    )

"""``GET /api/system``."""

import asyncio
import logging
import os
import platform
import socket
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from fastapi import APIRouter

from openpipe.api.deps import Svc
from openpipe.db import Database
from openpipe.docker_engine import probe_docker, tool_versions
from openpipe.models import HostInfo, LoadInfo, SystemInfo


logger = logging.getLogger(__name__)
router = APIRouter(tags=["system"])


def app_version() -> str:
    """Return the installed package version."""
    try:
        return version("openpipe")
    except PackageNotFoundError:
        return "0.0.0"


def _meminfo() -> tuple[int | None, int | None]:
    """Total and available memory in bytes (``/proc/meminfo`` on Linux, total only elsewhere)."""
    try:
        fields = {}
        with Path("/proc/meminfo").open(encoding="utf-8") as handle:
            for line in handle:
                name, _, rest = line.partition(":")
                fields[name] = int(rest.split()[0]) * 1024
        return fields.get("MemTotal"), fields.get("MemAvailable")
    except (OSError, ValueError, IndexError):
        pass
    try:
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"), None
    except (OSError, ValueError, AttributeError):
        return None, None


def host_info() -> HostInfo:
    """Describe the machine this instance runs on."""
    total, available = _meminfo()
    try:
        load = [round(value, 2) for value in os.getloadavg()]
    except (OSError, AttributeError):
        load = None
    return HostInfo(
        hostname=socket.gethostname(),
        platform=f"{platform.system()} {platform.machine()}",
        cpu_count=os.cpu_count() or 1,
        memory_total_bytes=total,
        memory_available_bytes=available,
        load_average=load,
    )


def load_info(db: Database, max_concurrent_runs: int) -> LoadInfo:
    """Count the active runs with cheap ``COUNT`` queries (never loads every run)."""
    running = sum(db.list_runs(status=status, limit=1)[1] for status in ("preparing", "running"))
    queued = db.list_runs(status="queued", limit=1)[1]
    return LoadInfo(running=running, queued=queued, max_concurrent_runs=max(1, max_concurrent_runs))


@router.get("/system")
async def system_info(svc: Svc) -> SystemInfo:
    """Report docker engine, tool and AWS SSO session health plus the effective directories."""
    docker, tools, aws_token_state = await asyncio.gather(
        probe_docker(svc.settings.get_str("docker.mode"), svc.settings.get_str("docker.host")),
        tool_versions(),
        svc.aws_token.state(),
    )
    return SystemInfo(
        version=app_version(),
        docker=docker,
        tools=tools,
        workspace_dir=str(svc.workspace_dir),
        state_dir=str(svc.state_dir),
        local_roots=svc.settings.get_list("paths.local_roots"),
        paused=svc.run_manager.paused,
        host=host_info(),
        load=load_info(svc.db, svc.settings.get_int("runner.max_concurrent_runs")),
        aws_token_state=aws_token_state,
    )

"""Docker engine and external tool detection (all via async subprocesses, never blocking the loop)."""

import asyncio
import json
import logging
import os
import re
import shutil
from collections.abc import Callable
from pathlib import Path

from openpipe.models import DockerInfo, ToolVersions


logger = logging.getLogger(__name__)

DEFAULT_SOCKET = Path("/var/run/docker.sock")
PROBE_TIMEOUT = 10.0


async def run_capture(
    argv: list[str], env: dict[str, str] | None = None, limit: float = PROBE_TIMEOUT, cwd: Path | None = None
) -> tuple[int, str, str]:
    """Run ``argv`` and return ``(returncode, stdout, stderr)``; returncode 127 when the binary is missing."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
            cwd=cwd,
        )
    except (FileNotFoundError, PermissionError) as error:
        return 127, "", str(error)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), limit)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        return 124, "", f"timed out after {limit:.0f}s"
    except asyncio.CancelledError:
        proc.kill()
        raise
    return proc.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace")


def docker_env(host: str = "") -> dict[str, str]:
    """Return the process environment with ``DOCKER_HOST`` set from the ``docker.host`` setting when given."""
    env = dict(os.environ)
    if host:
        env["DOCKER_HOST"] = host
    return env


def resolve_mode(configured: str, host: str = "") -> str:
    """Resolve ``auto`` to the mode that will actually be used (``socket`` or ``dind``)."""
    if configured in {"dind", "socket"}:
        return configured
    if host or os.environ.get("DOCKER_HOST") or DEFAULT_SOCKET.exists():
        return "socket"
    return "dind"


async def probe_docker(configured_mode: str = "auto", host: str = "") -> DockerInfo:
    """Check whether the docker CLI can reach an engine and report its server version."""
    mode = resolve_mode(configured_mode, host)
    if shutil.which("docker") is None:
        return DockerInfo(available=False, mode=mode, error="docker CLI not found in PATH")
    code, out, err = await run_capture(["docker", "version", "--format", "{{json .}}"], docker_env(host))
    if code != 0 and not out.strip():
        return DockerInfo(available=False, mode=mode, error=(err.strip().splitlines() or ["docker not reachable"])[-1])
    try:
        server = json.loads(out).get("Server") or {}
    except json.JSONDecodeError:
        server = {}
    version = server.get("Version")
    if not version:
        message = (err.strip().splitlines() or ["docker engine not reachable"])[-1]
        return DockerInfo(available=False, mode=mode, error=message)
    return DockerInfo(available=True, mode=mode, version=str(version))


_VERSION_RE = re.compile(r"\d+(?:\.\d+)+")


async def tool_version(binary: str, flag: str = "--version") -> str | None:
    """Return the version printed by ``binary flag`` or ``None`` when it is not installed."""
    if shutil.which(binary) is None:
        return None
    code, out, err = await run_capture([binary, flag])
    match = _VERSION_RE.search(out + err)
    return match.group(0) if code == 0 and match else None


REQUIRED_TOOLS = ("git", "act", "gitlab-ci-local", "docker")


def missing_tools(which: Callable[[str], str | None] = shutil.which) -> list[str]:
    """Return the tools OpenPipe shells out to that are missing from the PATH (e.g. started outside ``nix develop``)."""
    return [tool for tool in REQUIRED_TOOLS if which(tool) is None]


async def tool_versions() -> ToolVersions:
    """Return versions of git, act and gitlab-ci-local."""
    git, act, gcl = await asyncio.gather(tool_version("git"), tool_version("act"), tool_version("gitlab-ci-local"))
    return ToolVersions(git=git, act=act, gitlab_ci_local=gcl)

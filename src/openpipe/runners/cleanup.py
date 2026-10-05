"""Best-effort removal of the containers and volumes a cancelled run leaves behind."""

import logging

from openpipe.docker_engine import docker_env, run_capture


logger = logging.getLogger(__name__)


async def _docker(host: str, *args: str) -> str:
    code, out, err = await run_capture(["docker", *args], docker_env(host), limit=60.0)
    if code != 0:
        logger.debug("docker_cleanup_failed", extra={"docker_args": args[:2], "error": err.strip()[:200]})
    return out


async def remove_containers(host: str, *filters: str) -> int:
    """Force-remove every container matching all ``filters`` (``docker ps --filter`` syntax); returns the count."""
    args = ["ps", "-aq"]
    for item in filters:
        args += ["--filter", item]
    ids = (await _docker(host, *args)).split()
    if ids:
        await _docker(host, "rm", "-f", "-v", *ids)
    return len(ids)


async def remove_gitlab_resources(host: str, pipeline_iid: int) -> None:
    """Remove containers and volumes of gitlab-ci-local jobs of one pipeline (``gcl-<job>-<iid>-build|tmp``)."""
    volumes = (await _docker(host, "volume", "ls", "-q", "--filter", f"name=-{pipeline_iid}-")).split()
    volumes = [v for v in volumes if v.startswith("gcl-") and v.endswith(("-build", "-tmp"))]
    for volume in volumes:
        await remove_containers(host, f"volume={volume}")
    if volumes:
        await _docker(host, "volume", "rm", "-f", *volumes)

"""Resource measurement: ``docker stats`` sampling per run, engine/host figures and a tiny sample store."""

import asyncio
import contextlib
import json
import logging
import os
import re
import resource
import shutil
import sys
import time
from pathlib import Path

from pydantic import Field

from openpipe.docker_engine import docker_env, run_capture
from openpipe.models import Model, ResourceSample, ResourceSummary


logger = logging.getLogger(__name__)

STATS_TIMEOUT = 20.0
SAMPLE_INTERVAL = 2.0
MAX_SAMPLES = 300
RUN_LABEL = "openpipe.run"

_UNITS = {
    "b": 1,
    "kb": 1000,
    "mb": 1000**2,
    "gb": 1000**3,
    "tb": 1000**4,
    "kib": 1024,
    "mib": 1024**2,
    "gib": 1024**3,
    "tib": 1024**4,
}
_SIZE_RE = re.compile(r"([\d.]+)\s*([A-Za-z]*)")


def parse_size(text: str) -> int:
    """Parse docker's human sizes (``12.3MiB``, ``1.5GB``, ``0B``, ``2kB (41%)``) into bytes."""
    match = _SIZE_RE.search(text or "")
    if not match:
        return 0
    return int(float(match.group(1)) * _UNITS.get(match.group(2).lower() or "b", 1))


def parse_percent(text: str) -> float:
    """Parse ``12.50%`` (``--`` and empty give 0)."""
    try:
        return float((text or "").strip().rstrip("%"))
    except ValueError:
        return 0.0


class ContainerStat(Model):
    """Live usage of one container."""

    id: str
    name: str
    cpu_percent: float = 0.0
    memory_bytes: int = 0
    memory_limit_bytes: int = 0
    memory_percent: float = 0.0
    run_id: str | None = None
    image: str = ""


def parse_stats(output: str) -> list[ContainerStat]:
    """Parse the JSON lines of ``docker stats --no-stream --format '{{json .}}'``."""
    stats: list[ContainerStat] = []
    for raw in output.splitlines():
        try:
            row = json.loads(raw)
        except json.JSONDecodeError:
            continue
        used, _, limit = str(row.get("MemUsage", "")).partition("/")
        stats.append(
            ContainerStat(
                id=str(row.get("ID") or row.get("Container") or ""),
                name=str(row.get("Name", "")),
                cpu_percent=parse_percent(str(row.get("CPUPerc", ""))),
                memory_bytes=parse_size(used),
                memory_limit_bytes=parse_size(limit),
                memory_percent=parse_percent(str(row.get("MemPerc", ""))),
            )
        )
    return stats


async def list_containers(host: str = "", label_filter: str | None = None) -> dict[str, tuple[str, str, str]]:
    """Return the running containers as ``{id: (name, run label, image)}``, optionally limited by ``label=...``."""
    argv = ["docker", "ps", "--format", '{{.ID}}\t{{.Names}}\t{{.Label "' + RUN_LABEL + '"}}\t{{.Image}}']
    if label_filter:
        argv += ["--filter", f"label={label_filter}"]
    code, out, _ = await run_capture(argv, docker_env(host), STATS_TIMEOUT)
    rows: dict[str, tuple[str, str, str]] = {}
    if code != 0:
        return rows
    for raw in out.splitlines():
        parts = raw.split("\t")
        if len(parts) >= 4:  # noqa: PLR2004
            rows[parts[0]] = (parts[1], parts[2], parts[3])
    return rows


async def container_stats(host: str = "", label_filter: str | None = None) -> list[ContainerStat]:
    """Usage of the running containers (all of them, or only those matching ``label=...``)."""
    if shutil.which("docker") is None:
        return []
    containers = await list_containers(host, label_filter)
    if not containers:
        return []
    code, out, _ = await run_capture(
        ["docker", "stats", "--no-stream", "--format", "{{json .}}", *containers], docker_env(host), STATS_TIMEOUT
    )
    if code != 0 and not out.strip():
        return []
    stats = parse_stats(out)
    for stat in stats:
        for cid, (name, run_id, image) in containers.items():
            if cid.startswith(stat.id[:12]) or stat.id.startswith(cid[:12]):
                stat.run_id = run_id or None
                stat.image = image
                stat.name = stat.name or name
                break
    return stats


class ResourceSampler:
    """
    Periodically sums ``docker stats`` over the containers of one run.

    ``label`` (``openpipe.run=<id>``) limits sampling to the run's own containers (act labels them). Without it the
    whole engine is measured, which is exact in DinD mode with one run at a time and an upper bound otherwise.
    """

    def __init__(self, host: str = "", label: str | None = None, interval: float = SAMPLE_INTERVAL) -> None:
        """Create a sampler; run :meth:`run` as a task and cancel it when the run ends."""
        self._host = host
        self._label = label
        self._interval = interval
        self.samples: list[ResourceSample] = []

    async def run(self) -> None:
        """Sample until cancelled; never raises."""
        started = time.monotonic()
        while True:
            try:
                stats = await container_stats(self._host, self._label)
                self.samples.append(
                    ResourceSample(
                        t=round(time.monotonic() - started, 1),
                        cpu_percent=round(sum(s.cpu_percent for s in stats), 2),
                        memory_bytes=sum(s.memory_bytes for s in stats),
                        containers=len(stats),
                    )
                )
                if len(self.samples) > MAX_SAMPLES:  # keep the whole run, at half the resolution
                    self.samples = self.samples[::2]
                    self._interval *= 2
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.debug("resource_sample_failed", exc_info=True)
            await asyncio.sleep(self._interval)

    def summary(self) -> ResourceSummary | None:
        """Peak/average figures, or ``None`` when no container was ever seen."""
        seen = [s for s in self.samples if s.containers]
        if not seen:
            return None
        return ResourceSummary(
            peak_memory_bytes=max(s.memory_bytes for s in seen),
            peak_cpu_percent=max(s.cpu_percent for s in seen),
            avg_cpu_percent=round(sum(s.cpu_percent for s in seen) / len(seen), 2),
            peak_containers=max(s.containers for s in seen),
            samples=len(self.samples),
            scope="run" if self._label else "engine",
        )


class MetricsStore:
    """Samples of finished runs, one JSON file per run next to the logs."""

    def __init__(self, directory: Path) -> None:
        """Keep files in ``directory`` (created on demand)."""
        self._dir = directory

    def path(self, run_id: str) -> Path:
        """Return the file of ``run_id``."""
        return self._dir / f"{run_id}.metrics.json"

    def save(self, run_id: str, samples: list[ResourceSample]) -> None:
        """Persist the samples (skipped when empty)."""
        if not samples:
            return
        self._dir.mkdir(parents=True, exist_ok=True)
        self.path(run_id).write_text(json.dumps([s.model_dump() for s in samples]), encoding="utf-8")

    def load(self, run_id: str) -> list[ResourceSample]:
        """Return the stored samples (empty when none)."""
        try:
            return [ResourceSample.model_validate(row) for row in json.loads(self.path(run_id).read_text("utf-8"))]
        except (OSError, ValueError):
            return []

    def delete(self, run_id: str) -> None:
        """Remove the file of ``run_id``."""
        self.path(run_id).unlink(missing_ok=True)


# engine and host figures ------------------------------------------------------------------------------------------


class EngineInfo(Model):
    """``docker info`` highlights."""

    available: bool = False
    error: str | None = None
    version: str | None = None
    name: str | None = None
    os: str | None = None
    kernel: str | None = None
    storage_driver: str | None = None
    root_dir: str | None = None
    cpus: int = 0
    memory_total_bytes: int = 0
    containers: int = 0
    containers_running: int = 0
    images: int = 0


class DiskUsage(Model):
    """One line of ``docker system df``."""

    type: str
    total: int = 0
    active: int = 0
    size_bytes: int = 0
    reclaimable_bytes: int = 0


class HostStats(Model):
    """Figures of the machine / container OpenPipe itself runs in (``None`` when the platform hides them)."""

    cpu_count: int = 0
    load_avg: list[float] = Field(default_factory=list)
    process_rss_bytes: int | None = None
    process_peak_rss_bytes: int | None = None
    memory_total_bytes: int | None = None
    memory_available_bytes: int | None = None
    cgroup_memory_bytes: int | None = None
    cgroup_memory_limit_bytes: int | None = None


async def engine_info(host: str = "") -> EngineInfo:
    """Read ``docker info``."""
    if shutil.which("docker") is None:
        return EngineInfo(error="docker CLI not found in PATH")
    code, out, err = await run_capture(["docker", "info", "--format", "{{json .}}"], docker_env(host), STATS_TIMEOUT)
    try:
        info = json.loads(out)
    except json.JSONDecodeError:
        info = {}
    if code != 0 or not info.get("ServerVersion"):
        message = (err.strip().splitlines() or ["docker engine not reachable"])[-1]
        return EngineInfo(error=message)
    return EngineInfo(
        available=True,
        version=info.get("ServerVersion"),
        name=info.get("Name"),
        os=info.get("OperatingSystem"),
        kernel=info.get("KernelVersion"),
        storage_driver=info.get("Driver"),
        root_dir=info.get("DockerRootDir"),
        cpus=int(info.get("NCPU") or 0),
        memory_total_bytes=int(info.get("MemTotal") or 0),
        containers=int(info.get("Containers") or 0),
        containers_running=int(info.get("ContainersRunning") or 0),
        images=int(info.get("Images") or 0),
    )


async def disk_usage(host: str = "") -> list[DiskUsage]:
    """Read ``docker system df``."""
    if shutil.which("docker") is None:
        return []
    code, out, _ = await run_capture(
        ["docker", "system", "df", "--format", "{{json .}}"], docker_env(host), STATS_TIMEOUT
    )
    rows: list[DiskUsage] = []
    if code != 0:
        return rows
    for raw in out.splitlines():
        try:
            row = json.loads(raw)
        except json.JSONDecodeError:
            continue
        rows.append(
            DiskUsage(
                type=str(row.get("Type", "")),
                total=int(row.get("TotalCount") or 0),
                active=int(row.get("Active") or 0),
                size_bytes=parse_size(str(row.get("Size", ""))),
                reclaimable_bytes=parse_size(str(row.get("Reclaimable", ""))),
            )
        )
    return rows


def _read_int(path: str) -> int | None:
    with contextlib.suppress(OSError, ValueError):
        return int(Path(path).read_text("utf-8").strip())
    return None


def _meminfo() -> dict[str, int]:
    values: dict[str, int] = {}
    with contextlib.suppress(OSError):
        for raw in Path("/proc/meminfo").read_text("utf-8").splitlines():
            key, _, rest = raw.partition(":")
            values[key] = int(rest.split()[0]) * 1024
    return values


def _own_rss() -> int | None:
    with contextlib.suppress(OSError, ValueError, IndexError):
        for raw in Path("/proc/self/status").read_text("utf-8").splitlines():
            if raw.startswith("VmRSS:"):
                return int(raw.split()[1]) * 1024
    return None


def host_stats() -> HostStats:
    """Collect process, cgroup and host memory figures without extra dependencies."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak *= 1 if sys.platform == "darwin" else 1024  # macOS reports bytes, Linux kilobytes
    meminfo = _meminfo()
    limit = _read_int("/sys/fs/cgroup/memory.max")  # "max" (unlimited) fails the int() and stays None
    try:
        load = [round(v, 2) for v in os.getloadavg()]
    except OSError:
        load = []
    return HostStats(
        cpu_count=os.cpu_count() or 0,
        load_avg=load,
        process_rss_bytes=_own_rss(),
        process_peak_rss_bytes=peak,
        memory_total_bytes=meminfo.get("MemTotal"),
        memory_available_bytes=meminfo.get("MemAvailable"),
        cgroup_memory_bytes=_read_int("/sys/fs/cgroup/memory.current"),
        cgroup_memory_limit_bytes=limit,
    )

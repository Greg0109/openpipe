"""``GET /api/debug``: engine, host and run resource figures for the Debug tab."""

import asyncio
import statistics

from fastapi import APIRouter

from openpipe.api.deps import Svc
from openpipe.metrics import (
    ContainerStat,
    DiskUsage,
    EngineInfo,
    HostStats,
    container_stats,
    disk_usage,
    engine_info,
    host_stats,
)
from openpipe.models import Model, Run, parse_ts


router = APIRouter(tags=["debug"])

RECENT_RUNS = 40


class RunTotals(Model):
    """Aggregates over the recent finished runs."""

    runs: int = 0
    avg_duration_seconds: float | None = None
    p95_duration_seconds: float | None = None
    avg_queue_seconds: float | None = None
    avg_peak_memory_bytes: int | None = None
    max_peak_memory_bytes: int | None = None
    max_peak_cpu_percent: float | None = None


class DebugInfo(Model):
    """Everything the Debug tab shows."""

    engine: EngineInfo
    disk: list[DiskUsage]
    containers: list[ContainerStat]
    host: HostStats
    runs: list[Run]
    totals: RunTotals


def _queue_seconds(run: Run) -> float | None:
    if not run.started_at:
        return None
    return max(0.0, (parse_ts(run.started_at) - parse_ts(run.created_at)).total_seconds())


def totals_of(runs: list[Run]) -> RunTotals:
    """Summarise durations, queue times and peak resource use of ``runs`` (newest first)."""
    done = [r for r in runs if r.duration_seconds is not None]
    durations = sorted(r.duration_seconds for r in done if r.duration_seconds is not None)
    queues = [q for q in (_queue_seconds(r) for r in done) if q is not None]
    peaks = [r.resources for r in runs if r.resources]
    return RunTotals(
        runs=len(done),
        avg_duration_seconds=round(statistics.fmean(durations), 2) if durations else None,
        p95_duration_seconds=durations[min(len(durations) - 1, int(len(durations) * 0.95))] if durations else None,
        avg_queue_seconds=round(statistics.fmean(queues), 2) if queues else None,
        avg_peak_memory_bytes=int(statistics.fmean(p.peak_memory_bytes for p in peaks)) if peaks else None,
        max_peak_memory_bytes=max((p.peak_memory_bytes for p in peaks), default=None),
        max_peak_cpu_percent=max((p.peak_cpu_percent for p in peaks), default=None),
    )


@router.get("/debug")
async def debug_info(svc: Svc) -> DebugInfo:
    """Docker engine info, disk usage, live container usage, host figures and recent run timings."""
    host = svc.settings.get_str("docker.host")
    engine, disk, containers = await asyncio.gather(engine_info(host), disk_usage(host), container_stats(host))
    runs, _ = svc.db.list_runs(None, None, RECENT_RUNS, 0)
    return DebugInfo(
        engine=engine,
        disk=disk,
        containers=containers,
        host=host_stats(),
        runs=runs,
        totals=totals_of(runs),
    )

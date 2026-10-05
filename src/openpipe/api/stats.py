"""``GET /api/stats``."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter

from openpipe.api.deps import Svc
from openpipe.models import DayStat, Run, Stats


router = APIRouter(tags=["stats"])

DAYS = 14


def compute_stats(runs: list[Run], today: datetime | None = None) -> Stats:
    """Aggregate dashboard numbers from ``runs`` (``success_rate`` is a ratio 0..1 of finished runs)."""
    today = today or datetime.now(UTC)
    days = [(today - timedelta(days=offset)).strftime("%Y-%m-%d") for offset in range(DAYS - 1, -1, -1)]
    by_day = {day: DayStat(date=day, success=0, failed=0) for day in days}
    ok = bad = 0
    durations: list[float] = []
    for run in runs:
        if run.status == "success":
            ok += 1
        elif run.status in {"failed", "error"}:
            bad += 1
        if run.duration_seconds is not None and run.status in {"success", "failed"}:
            durations.append(run.duration_seconds)
        day = by_day.get(run.created_at[:10])
        if day and run.status == "success":
            day.success += 1
        elif day and run.status in {"failed", "error"}:
            day.failed += 1
    done = ok + bad
    return Stats(
        total_runs=len(runs),
        success_rate=ok / done if done else 0.0,
        avg_duration_seconds=round(sum(durations) / len(durations), 2) if durations else None,
        running=sum(r.status in {"preparing", "running"} for r in runs),
        queued=sum(r.status == "queued" for r in runs),
        by_day=list(by_day.values()),
    )


@router.get("/stats")
async def stats(svc: Svc) -> Stats:
    """Return dashboard statistics."""
    return compute_stats(svc.db.all_runs())

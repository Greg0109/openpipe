"""Docker stats parsing, resource summaries and the sample store."""

import json
from pathlib import Path

import pytest

from openpipe.api.debug import totals_of
from openpipe.metrics import MetricsStore, ResourceSampler, parse_percent, parse_size, parse_stats
from openpipe.models import ResourceSample, ResourceSummary, Run, RunSource


@pytest.mark.parametrize(
    ("text", "expected"),
    [("0B", 0), ("12.5MiB", 13107200), ("1.5GB", 1_500_000_000), ("2kB (41%)", 2000), ("1GiB", 1024**3), ("", 0), ("--", 0)],
)
def test_parse_size(text: str, expected: int) -> None:
    assert parse_size(text) == expected


def test_parse_percent() -> None:
    assert parse_percent("12.50%") == 12.5
    assert parse_percent("--") == 0.0


def test_parse_stats_lines() -> None:
    row = {"ID": "abc123456789", "Name": "act-job", "CPUPerc": "3.20%", "MemUsage": "100MiB / 2GiB", "MemPerc": "4.88%"}
    stats = parse_stats(json.dumps(row) + "\nnot json\n")
    assert len(stats) == 1
    assert stats[0].cpu_percent == 3.2
    assert stats[0].memory_bytes == 100 * 1024**2
    assert stats[0].memory_limit_bytes == 2 * 1024**3


def test_summary_ignores_empty_samples_and_reports_scope() -> None:
    sampler = ResourceSampler(label="openpipe.run=x")
    assert sampler.summary() is None
    sampler.samples = [
        ResourceSample(t=0, containers=0),
        ResourceSample(t=2, cpu_percent=50, memory_bytes=100, containers=1),
        ResourceSample(t=4, cpu_percent=150, memory_bytes=300, containers=2),
    ]
    summary = sampler.summary()
    assert summary == ResourceSummary(
        peak_memory_bytes=300, peak_cpu_percent=150, avg_cpu_percent=100, peak_containers=2, samples=3, scope="run"
    )
    assert ResourceSampler().summary() is None


def test_store_roundtrip(tmp_path: Path) -> None:
    store = MetricsStore(tmp_path)
    assert store.load("r") == []
    store.save("r", [])
    assert not store.path("r").exists()
    store.save("r", [ResourceSample(t=1, cpu_percent=2, memory_bytes=3, containers=1)])
    assert store.load("r")[0].memory_bytes == 3
    store.delete("r")
    assert store.load("r") == []


def _run(number: int, duration: float | None, peak: int | None = None) -> Run:
    run = Run(
        id=str(number),
        number=number,
        source=RunSource(kind="local"),
        provider="github",
        created_at="2026-01-01T00:00:00.000Z",
        started_at="2026-01-01T00:00:02.000Z",
        duration_seconds=duration,
    )
    if peak:
        run.resources = ResourceSummary(peak_memory_bytes=peak, peak_cpu_percent=peak / 10)
    return run


def test_totals() -> None:
    totals = totals_of([_run(1, 10, 1000), _run(2, 30, 3000), _run(3, None)])
    assert totals.runs == 2
    assert totals.avg_duration_seconds == 20
    assert totals.avg_queue_seconds == 2
    assert totals.max_peak_memory_bytes == 3000
    assert totals.avg_peak_memory_bytes == 2000
    empty = totals_of([])
    assert empty.avg_duration_seconds is None
    assert empty.max_peak_memory_bytes is None

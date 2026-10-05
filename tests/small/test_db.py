"""SQLite store and log files."""

from pathlib import Path

from openpipe.db import MIGRATIONS, Database
from openpipe.logs import LogStore
from openpipe.models import LogLine, Repository, Run, RunSource


def _run(run_id: str, number: int = 1, repo: str | None = "r", status: str = "queued") -> Run:
    return Run(
        id=run_id,
        number=number,
        repository_id=repo,
        source=RunSource(kind="local", path="/x"),
        provider="github",
        status=status,
        created_at=f"2026-01-01T00:00:{number:02d}.000Z",
        finished_at=None if status == "queued" else "2026-01-01T01:00:00.000Z",
    )


def test_migrations_are_applied_once(tmp_path: Path) -> None:
    path = tmp_path / "db" / "o.db"
    first = Database(path)
    assert first.schema_version() == len(MIGRATIONS)
    first.close()
    second = Database(path)
    assert second.schema_version() == len(MIGRATIONS)
    second.close()


def test_repository_crud() -> None:
    db = Database(":memory:")
    repo = Repository(id="a-b", name="a/b", kind="git", url="https://github.com/a/b")
    db.save_repository(repo)
    db.save_repository(repo.model_copy(update={"name": "renamed"}))
    assert [r.name for r in db.list_repositories()] == ["renamed"]
    assert db.get_repository("a-b").url == "https://github.com/a/b"
    assert db.get_repository("zz") is None
    assert db.delete_repository("a-b") is True
    assert db.delete_repository("a-b") is False


def test_run_counters_are_per_repository() -> None:
    db = Database(":memory:")
    assert [db.next_run_number("a"), db.next_run_number("a"), db.next_run_number("b")] == [1, 2, 1]
    assert db.next_run_number(None) == 1
    assert db.next_run_number(None) == 2
    db.delete_repository("a")
    assert db.next_run_number("a") == 1


def test_runs_filter_paginate_and_prune() -> None:
    db = Database(":memory:")
    for i in range(1, 6):
        db.save_run(_run(f"r{i}", i, repo="a" if i % 2 else "b", status="success" if i < 5 else "queued"))
    items, total = db.list_runs()
    assert total == 5
    assert items[0].id == "r5"
    items, total = db.list_runs(repository_id="a", limit=2, offset=1)
    assert (total, [r.id for r in items]) == (3, ["r3", "r1"])
    assert db.list_runs(status="queued")[1] == 1
    assert db.oldest_finished_runs(keep=2) == ["r2", "r1"]
    assert db.get_run("r3").number == 3
    assert db.delete_run("r3") is True
    assert db.delete_run("r3") is False
    assert len(db.all_runs()) == 4


def test_log_store_roundtrip(tmp_path: Path) -> None:
    store = LogStore(tmp_path / "runs")
    for seq, job in enumerate(["a", "b", "a"], start=1):
        store.append("run1", LogLine(seq=seq, ts="t", job=job, text=f"line {seq}"))
    assert [line.seq for line in store.read("run1")] == [1, 2, 3]
    assert [line.seq for line in store.read("run1", job="a")] == [1, 3]
    assert [line.seq for line in store.read("run1", after=2)] == [3]
    assert store.last_seq("run1") == 3
    store.path("run1").open("a").write("{broken\n")
    assert len(store.read("run1")) == 3
    store.delete("run1")
    assert store.read("run1") == []
    assert store.last_seq("run1") == 0

"""SQLite persistence (stdlib ``sqlite3``): repositories, runs and per-scope run counters."""

import logging
import sqlite3
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from openpipe.models import Repository, Run


logger = logging.getLogger(__name__)

# Ordered migrations: index + 1 is the schema version. Never edit an applied entry, append a new one.
MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE repositories (
        id TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        data TEXT NOT NULL
    );
    CREATE TABLE runs (
        id TEXT PRIMARY KEY,
        number INTEGER NOT NULL,
        repository_id TEXT,
        status TEXT NOT NULL,
        created_at TEXT NOT NULL,
        finished_at TEXT,
        data TEXT NOT NULL
    );
    CREATE INDEX runs_created_idx ON runs (created_at DESC);
    CREATE INDEX runs_repository_idx ON runs (repository_id);
    CREATE TABLE counters (scope TEXT PRIMARY KEY, value INTEGER NOT NULL);
    """,
)

GLOBAL_COUNTER = "runs:global"


class Database:
    """Thread-safe SQLite store; one shared connection guarded by a re-entrant lock."""

    def __init__(self, path: Path | str) -> None:
        """Open (and migrate) the database at ``path``; ``":memory:"`` is supported."""
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._migrate()

    def close(self) -> None:
        """Close the connection."""
        with self._lock:
            self._conn.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")

    def _migrate(self) -> None:
        # `version` is an int from enumerate() and clause fragments below are fixed strings: no user input.
        with self._lock:
            self._conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
            row = self._conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
            current = row["v"] or 0
            for version, script in enumerate(MIGRATIONS[current:], start=current + 1):
                logger.info("db_migration_applied", extra={"version": version})
                self._conn.executescript(
                    "BEGIN;\n" + script + f"\nINSERT INTO schema_version VALUES ({version});\nCOMMIT;"  # nosec B608
                )

    def schema_version(self) -> int:
        """Return the applied schema version."""
        with self._lock:
            return int(self._conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()["v"] or 0)

    # repositories -------------------------------------------------------------------------------------------------

    def list_repositories(self) -> list[Repository]:
        """Return all repositories, oldest first."""
        with self._lock:
            rows = self._conn.execute("SELECT data FROM repositories ORDER BY created_at, id").fetchall()
        return [Repository.model_validate_json(row["data"]) for row in rows]

    def get_repository(self, repo_id: str) -> Repository | None:
        """Return one repository or ``None``."""
        with self._lock:
            row = self._conn.execute("SELECT data FROM repositories WHERE id = ?", (repo_id,)).fetchone()
        return Repository.model_validate_json(row["data"]) if row else None

    def save_repository(self, repo: Repository) -> None:
        """Insert or replace ``repo``."""
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO repositories (id, created_at, data) VALUES (?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET data = excluded.data",
                (repo.id, repo.created_at, repo.model_dump_json()),
            )

    def delete_repository(self, repo_id: str) -> bool:
        """Delete a repository; returns whether it existed. Its runs are kept (detached)."""
        with self._tx() as conn:
            deleted = conn.execute("DELETE FROM repositories WHERE id = ?", (repo_id,)).rowcount > 0
            conn.execute("DELETE FROM counters WHERE scope = ?", (f"runs:{repo_id}",))
        return deleted

    # runs ---------------------------------------------------------------------------------------------------------

    def next_run_number(self, repository_id: str | None) -> int:
        """Atomically increment and return the run counter of a repository (global for ad-hoc runs)."""
        scope = f"runs:{repository_id}" if repository_id else GLOBAL_COUNTER
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO counters (scope, value) VALUES (?, 1) ON CONFLICT(scope) DO UPDATE SET value = value + 1",
                (scope,),
            )
            return int(conn.execute("SELECT value FROM counters WHERE scope = ?", (scope,)).fetchone()["value"])

    def save_run(self, run: Run) -> None:
        """Insert or replace ``run`` (jobs are stored inside its JSON document)."""
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO runs (id, number, repository_id, status, created_at, finished_at, data) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                "status = excluded.status, finished_at = excluded.finished_at, data = excluded.data, "
                "repository_id = excluded.repository_id",
                (
                    run.id,
                    run.number,
                    run.repository_id,
                    run.status,
                    run.created_at,
                    run.finished_at,
                    run.model_dump_json(),
                ),
            )

    def get_run(self, run_id: str) -> Run | None:
        """Return one run or ``None``."""
        with self._lock:
            row = self._conn.execute("SELECT data FROM runs WHERE id = ?", (run_id,)).fetchone()
        return Run.model_validate_json(row["data"]) if row else None

    def list_runs(
        self,
        repository_id: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Run], int]:
        """Return a page of runs (newest first) and the total number of matches."""
        where: list[str] = []
        params: list[object] = []
        if repository_id:
            where.append("repository_id = ?")
            params.append(repository_id)
        if status:
            where.append("status = ?")
            params.append(status)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        with self._lock:
            total = self._conn.execute(f"SELECT COUNT(*) AS c FROM runs {clause}", params).fetchone()["c"]  # noqa: S608  # nosec B608
            rows = self._conn.execute(
                f"SELECT data FROM runs {clause} ORDER BY created_at DESC, number DESC LIMIT ? OFFSET ?",  # noqa: S608  # nosec B608
                [*params, limit, offset],
            ).fetchall()
        return [Run.model_validate_json(row["data"]) for row in rows], int(total)

    def all_runs(self) -> list[Run]:
        """Return every run (newest first); used by stats and recovery."""
        with self._lock:
            rows = self._conn.execute("SELECT data FROM runs ORDER BY created_at DESC").fetchall()
        return [Run.model_validate_json(row["data"]) for row in rows]

    def delete_run(self, run_id: str) -> bool:
        """Delete a run row; returns whether it existed."""
        with self._tx() as conn:
            return conn.execute("DELETE FROM runs WHERE id = ?", (run_id,)).rowcount > 0

    def count_runs_with_upload(self, upload_id: str) -> int:
        """Return how many runs still use the uploaded tree ``upload_id`` (ids are random hex, safe to match)."""
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS n FROM runs WHERE data LIKE ?", (f"%{upload_id}%",)).fetchone()
        return int(row["n"])

    def finished_run_ids(self, repository_id: str | None = None, status: str | None = None) -> list[str]:
        """Return the ids of finished runs, optionally of one repository and/or one (finished) status."""
        where = ["finished_at IS NOT NULL"]
        params: list[object] = []
        if repository_id:
            where.append("repository_id = ?")
            params.append(repository_id)
        if status:
            where.append("status = ?")
            params.append(status)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT id FROM runs WHERE {' AND '.join(where)}",  # noqa: S608  # nosec B608
                params,
            ).fetchall()
        return [row["id"] for row in rows]

    def oldest_finished_runs(self, keep: int) -> Sequence[str]:
        """Return the ids of finished runs beyond the newest ``keep`` ones."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id FROM runs WHERE finished_at IS NOT NULL ORDER BY created_at DESC LIMIT -1 OFFSET ?",
                (keep,),
            ).fetchall()
        return [row["id"] for row in rows]

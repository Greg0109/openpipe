"""Run logs stored as JSON-lines files: ``<state_dir>/runs/<run-id>.log``."""

import json
import logging
import threading
from pathlib import Path
from typing import IO

from openpipe.models import LogLine


logger = logging.getLogger(__name__)


class LogStore:
    """Append-only log files, one per run; safe to read while a run is still writing."""

    def __init__(self, directory: Path) -> None:
        """Keep logs in ``directory`` (created on demand)."""
        self._dir = directory
        self._handles: dict[str, IO[str]] = {}
        self._lock = threading.Lock()

    def path(self, run_id: str) -> Path:
        """Return the log file of ``run_id``."""
        return self._dir / f"{run_id}.log"

    def append(self, run_id: str, line: LogLine) -> None:
        """Persist one line (flushed immediately so readers and crashes see it)."""
        with self._lock:
            handle = self._handles.get(run_id)
            if handle is None:
                self._dir.mkdir(parents=True, exist_ok=True)
                handle = self.path(run_id).open("a", encoding="utf-8")
                self._handles[run_id] = handle
            handle.write(json.dumps(line.model_dump(), ensure_ascii=False) + "\n")
            handle.flush()

    def close(self, run_id: str) -> None:
        """Release the file handle of a finished run."""
        with self._lock:
            handle = self._handles.pop(run_id, None)
        if handle:
            handle.close()

    def read(self, run_id: str, job: str | None = None, after: int = 0) -> list[LogLine]:
        """Return lines with ``seq > after``, optionally limited to one job."""
        path = self.path(run_id)
        if not path.is_file():
            return []
        lines: list[LogLine] = []
        with path.open(encoding="utf-8") as handle:
            for raw in handle:
                try:
                    line = LogLine.model_validate(json.loads(raw))
                except (json.JSONDecodeError, ValueError):
                    continue  # a partially written trailing line
                if line.seq > after and (job is None or line.job == job):
                    lines.append(line)
        return lines

    def last_seq(self, run_id: str) -> int:
        """Return the highest stored sequence number (0 when empty)."""
        lines = self.read(run_id)
        return lines[-1].seq if lines else 0

    def delete(self, run_id: str) -> None:
        """Remove the log file of ``run_id``."""
        self.close(run_id)
        self.path(run_id).unlink(missing_ok=True)

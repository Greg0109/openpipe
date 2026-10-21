"""Background watcher: polls followed repositories and triggers runs on new commits."""

import asyncio
import fnmatch
import logging
from collections.abc import Callable
from dataclasses import dataclass

from openpipe.db import Database
from openpipe.errors import OpenPipeError
from openpipe.models import CommitInfo, Repository, RunSource, utcnow
from openpipe.run_manager import RunManager, RunSpec
from openpipe.sources import SourceManager


logger = logging.getLogger(__name__)

MIN_SLEEP_SECONDS = 1.0


@dataclass(frozen=True)
class Candidate:
    """A followed branch whose head moved."""

    branch: str
    sha: str
    previous: str


def select_branches(patterns: list[str], remote: dict[str, str]) -> dict[str, str]:
    """Return the remote heads matching ``patterns`` (``*`` and fnmatch globs are supported)."""
    return {b: s for b, s in remote.items() if any(fnmatch.fnmatchcase(b, p) for p in patterns)}


def plan(known: dict[str, str], selected: dict[str, str]) -> tuple[list[Candidate], dict[str, str]]:
    """
    Compare stored heads with the remote.

    Returns ``(candidates, new_heads)``. A branch seen for the first time is only recorded (no run storm);
    branches that disappeared are forgotten.
    """
    candidates = [Candidate(b, s, known[b]) for b, s in selected.items() if b in known and known[b] != s]
    return candidates, dict(selected)


def _identities(commit: CommitInfo) -> set[str]:
    """Everything a commit author can be called: name, email, email local part and GitHub login (noreply emails)."""
    email = commit.email.lower()
    local = email.split("@", maxsplit=1)[0]
    names = {commit.author.lower(), email, local}
    if email.endswith("@users.noreply.github.com"):
        names.add(local.split("+", maxsplit=1)[-1])  # "12345+login" -> "login"
    return names


def commits_match(commits: list[CommitInfo], authors: list[str]) -> bool:
    """Whether any commit was written by one of ``authors`` (name, email or GitHub login, case-insensitive)."""
    wanted = {a.strip().lower() for a in authors if a.strip()}
    return any(_identities(c) & wanted for c in commits)


class Watcher:
    """Polls ``ls-remote`` for every ``auto_run`` repository."""

    def __init__(self, db: Database, sources: SourceManager, manager: RunManager) -> None:
        """Create a watcher; call :meth:`run_forever` as a background task."""
        self._db = db
        self._sources = sources
        self._manager = manager

    async def poll_once(self) -> int:
        """Check every followed repository once; returns the number of runs triggered."""
        triggered = 0
        for repo in self._db.list_repositories():
            if not repo.auto_run:
                continue
            try:
                triggered += await self.poll_repository(repo)
            except OpenPipeError as error:
                logger.warning("watcher_poll_failed", extra={"repository": repo.id, "error": error.detail})
                self._touch(repo)
        return triggered

    def _touch(self, repo: Repository, heads: dict[str, str] | None = None) -> None:
        fresh = self._db.get_repository(repo.id) or repo
        fresh.last_checked_at = utcnow()
        if heads is not None:
            fresh.heads = heads
        self._db.save_repository(fresh)

    async def poll_repository(self, repo: Repository) -> int:
        """Check one repository; returns the number of runs triggered."""
        target = repo.url if repo.kind == "git" else repo.path
        if not target:
            return 0
        remote = await self._sources.list_heads(target)
        selected = select_branches(repo.branches, remote)
        candidates, heads = plan(repo.heads, selected)
        if self._manager.paused:  # remember the new heads so resuming does not replay what was pushed meanwhile
            if candidates:
                logger.info("watcher_paused_skip", extra={"repository": repo.id, "branches": len(candidates)})
            self._touch(repo, heads)
            return 0
        triggered = 0
        mirror = None
        for candidate in candidates:
            if repo.follow_mode == "commits":
                if mirror is None:
                    mirror = await self._sources.fetch_mirror(self._sources.key_for(repo, target), target)
                commits = await self._sources.commits_between(mirror, candidate.previous, candidate.sha)
                if not commits_match(commits, repo.follow_authors):
                    logger.info("watcher_skip_other_author", extra={"repository": repo.id, "branch": candidate.branch})
                    continue
            source = RunSource(
                kind=repo.kind, url=repo.url, path=repo.path, ref=candidate.branch, branch=candidate.branch
            )
            await self._manager.enqueue(RunSpec(source=source, repository=repo, trigger="watcher"))
            triggered += 1
            logger.info("watcher_triggered", extra={"repository": repo.id, "branch": candidate.branch})
        self._touch(repo, heads)
        return triggered

    async def run_forever(self, enabled: Callable[[], bool], interval: Callable[[], float]) -> None:
        """Loop until cancelled; ``enabled()`` and ``interval()`` are re-read every cycle."""
        while True:
            if enabled():
                try:
                    await self.poll_once()
                except Exception:
                    logger.exception("watcher_cycle_failed")
            await asyncio.sleep(max(MIN_SLEEP_SECONDS, float(interval())))

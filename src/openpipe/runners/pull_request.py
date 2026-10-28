"""
Synthetic ``pull_request`` context for act.

act has no pull request to read: without an event payload ``github.event.pull_request`` is undefined and actions such
as ``dorny/paths-filter`` fail with "Cannot read properties of undefined (reading 'number')". The payload built here
describes the checkout as a pull request against the repository's default branch. paths-filter then lists the changed
files with ``git diff base...head`` (it only calls the GitHub API when a token is available), which needs a real git
repository inside the job container; the checkout is a worktree whose ``.git`` file points outside of it.
"""

import asyncio
import contextlib
import json
import logging
import shutil
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

from openpipe.errors import SourceError


logger = logging.getLogger(__name__)

PULL_REQUEST_EVENTS = frozenset({"pull_request", "pull_request_target"})
PATHS_FILTER = "dorny/paths-filter"
GIT_TIMEOUT = 60.0


@dataclass(frozen=True)
class PullRequest:
    """The commits a checkout is compared on: its tip and the merge base with the default branch."""

    head_sha: str
    head_ref: str
    base_sha: str
    base_ref: str

    def payload(self) -> dict:
        """Return the (minimal) ``pull_request`` webhook payload."""
        return {
            "action": "synchronize",
            "number": 0,
            "pull_request": {
                "number": 0,
                "title": f"openpipe: {self.head_ref} into {self.base_ref}",
                "base": {"ref": self.base_ref, "sha": self.base_sha},
                "head": {"ref": self.head_ref, "sha": self.head_sha},
            },
            "repository": {"default_branch": self.base_ref},
        }


async def run_git(cwd: Path, *args: str) -> str:
    """Run ``git`` in ``cwd`` and return its stripped stdout; failures raise :class:`SourceError`."""
    proc = await asyncio.create_subprocess_exec(
        "git",
        *args,
        cwd=cwd,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), GIT_TIMEOUT)
    except TimeoutError as error:
        proc.kill()
        await proc.wait()
        message = f"git {args[0]} timed out"
        raise SourceError(message) from error
    if proc.returncode:
        message = f"git {args[0]} failed: {err.decode(errors='replace').strip()}"
        raise SourceError(message)
    return out.decode().strip()


def uses_paths_filter(checkout: Path) -> bool:
    """Whether a workflow of ``checkout`` runs ``dorny/paths-filter`` (the one action that needs the git history)."""
    directory = checkout / ".github" / "workflows"
    if not directory.is_dir():
        return False
    return any(
        PATHS_FILTER in path.read_text(encoding="utf-8", errors="replace")
        for path in directory.iterdir()
        if path.suffix in {".yml", ".yaml"}
    )


async def describe(checkout: Path) -> PullRequest | None:
    """Describe ``checkout`` as a pull request against the default branch; ``None`` without a usable git repository."""
    try:
        head = await run_git(checkout, "rev-parse", "HEAD")
        default_ref = await run_git(checkout, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
        default = default_ref.removeprefix("origin/")
        try:
            base = await run_git(checkout, "merge-base", "HEAD", f"refs/remotes/origin/{default}")
        except SourceError:
            base = head
        if base == head:  # on the default branch itself: compare with the previous commit
            with contextlib.suppress(SourceError):
                base = await run_git(checkout, "rev-parse", "HEAD^")
        branch = await run_git(checkout, "branch", "--show-current")
    except SourceError:
        logger.warning("pull_request_context_unavailable", extra={"checkout": str(checkout)})
        return None
    return PullRequest(head_sha=head, head_ref=branch or head[:12], base_sha=base, base_ref=default)


@contextlib.asynccontextmanager
async def standalone_git(checkout: Path, pull_request: PullRequest) -> AsyncIterator[None]:
    """
    Make ``checkout`` a self-contained git repository for the duration of a run.

    The worktree's ``.git`` file is swapped for a repository holding the base and head commits, so git works inside
    the job container; the original file is restored afterwards (``git worktree remove`` needs it).
    """
    link = checkout / ".git"
    if not link.is_file():
        yield
        return
    original = link.read_bytes()
    source = await run_git(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir")
    link.unlink()
    try:
        await run_git(checkout, "init", "--quiet")
        await run_git(
            checkout, "fetch", "--quiet", "--no-tags", source, pull_request.base_sha, pull_request.head_sha
        )
        await run_git(checkout, "update-ref", "HEAD", pull_request.head_sha)
        await run_git(checkout, "reset", "--quiet")
        yield
    finally:
        await asyncio.to_thread(shutil.rmtree, link, ignore_errors=True)
        link.write_bytes(original)


def pull_request_event(pull_request: PullRequest) -> str:
    """Return the event payload as JSON (``act --eventpath``)."""
    return json.dumps(pull_request.payload())

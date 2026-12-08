"""
Source handling: git mirrors, per-run checkouts, local snapshots.

* Remote repositories get a bare cache in ``<workspace>/repos/<key>``; each run checks out a detached
  ``git worktree`` into ``<workspace>/runs/<run-id>`` so concurrent runs never share a working tree.
* Local paths must live under ``paths.local_roots``; they are copied (snapshot) so the pipeline can never
  modify the original, and turned into a git repository when needed (gitlab-ci-local requires one).
* The GitHub token is injected through ``GIT_CONFIG_*`` environment variables only: it is never written
  to disk (neither in a remote URL nor a config file) and never logged.
"""

import asyncio
import base64
import contextlib
import hashlib
import logging
import os
import re
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from openpipe.errors import PathNotAllowedError, SourceError
from openpipe.host_credentials import HostGithubToken
from openpipe.models import CommitInfo, Repository, RunSource
from openpipe.uploads import UploadStore


logger = logging.getLogger(__name__)

SNAPSHOT_IGNORE = (".gitlab-ci-local", "node_modules", ".venv", "__pycache__")
GIT_TIMEOUT = 600.0
_COMMIT_FORMAT = "%H%x1f%h%x1f%s%x1f%an%x1f%ae%x1f%aI%x1e"
_CREDENTIALS_RE = re.compile(r"(://)[^/@\s]+@")
_SLUG_RE = re.compile(r"[^a-z0-9]+")


class GitSettings(Protocol):
    """The settings the source manager reads (satisfied by ``SettingsStore``)."""

    def get_str(self, key: str) -> str:
        """Return a string setting."""
        ...

    def get_int(self, key: str) -> int:
        """Return an integer setting."""
        ...

    def get_bool(self, key: str) -> bool:
        """Return a boolean setting."""
        ...

    def get_list(self, key: str) -> list[str]:
        """Return a list setting."""
        ...


def _rmtree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


def redact(text: str) -> str:
    """Strip ``user:password@`` credentials from URLs in ``text``."""
    return _CREDENTIALS_RE.sub(r"\1***@", text)


def slugify(value: str) -> str:
    """Return a lowercase, dash separated slug of ``value``."""
    return _SLUG_RE.sub("-", value.lower()).strip("-") or "repo"


def slug_from_target(target: str) -> str:
    """Derive a repository slug from a git URL or path (``github.com/a/b.git`` -> ``a-b``)."""
    text = target.strip().rstrip("/").removesuffix(".git")
    if "://" in text:
        text = text.split("://", 1)[1].split("/", 1)[-1]
    elif ":" in text and "@" in text.split(":", 1)[0]:  # scp like git@github.com:a/b
        text = text.split(":", 1)[1]
    else:
        text = "/".join(Path(text).parts[-2:]) if text.startswith("/") else text
    return slugify(text)


def validate_local_path(path: str, roots: list[str]) -> Path:
    """
    Resolve ``path`` (following symlinks) and require it to be an existing directory below a local root.

    Raises:
        PathNotAllowedError: the resolved path escapes every configured root.
        SourceError: the path does not exist or is not a directory.
    """
    raw = Path(path).expanduser()
    if not raw.is_absolute():
        message = f"path must be absolute: {path}"
        raise SourceError(message)
    resolved = raw.resolve()
    allowed = [Path(root).expanduser().resolve() for root in roots]
    if not any(resolved == root or resolved.is_relative_to(root) for root in allowed):
        message = f"path is outside the allowed roots ({', '.join(str(r) for r in allowed) or 'none configured'})"
        raise PathNotAllowedError(message)
    if not resolved.is_dir():
        message = f"not a directory: {resolved}"
        raise SourceError(message)
    return resolved


def parse_commit(record: str) -> CommitInfo:
    """Parse one ``_COMMIT_FORMAT`` record."""
    sha, short, message, author, email, date = record.strip().split("\x1f")
    return CommitInfo(sha=sha, short_sha=short, message=message, author=author, email=email, date=date)


def parse_ls_remote(output: str) -> dict[str, str]:
    """Parse ``git ls-remote --heads`` output into ``{branch: sha}``."""
    heads: dict[str, str] = {}
    for line in output.splitlines():
        sha, _, ref = line.partition("\t")
        if ref.startswith("refs/heads/"):
            heads[ref.removeprefix("refs/heads/")] = sha.strip()
    return heads


async def _noop() -> None:
    return


@dataclass
class Checkout:
    """A prepared working tree for one run."""

    path: Path
    commit: CommitInfo | None
    ref: str | None
    _cleanup: Callable[[], Awaitable[None]] = field(repr=False, default=_noop)

    async def cleanup(self) -> None:
        """Remove the working tree (idempotent)."""
        await self._cleanup()


class SourceManager:
    """Git and local source operations; all git work runs in async subprocesses."""

    def __init__(self, settings: GitSettings, workspace_dir: Path) -> None:
        """Create a manager storing mirrors and checkouts below ``workspace_dir``."""
        self._settings = settings
        self._workspace = workspace_dir
        self.github = HostGithubToken(settings)
        self._locks: dict[str, asyncio.Lock] = {}
        self.uploads = UploadStore(workspace_dir / "uploads")

    # low level ------------------------------------------------------------------------------------------------

    async def github_token(self) -> str:
        """``git.token``, or the host's own GitHub login (``gh``, git credential helper) when it is blank."""
        return await self.github.token()

    def _env(self, target: str | None = None, token: str | None = None) -> dict[str, str]:
        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GIT_AUTHOR_NAME"] = env["GIT_COMMITTER_NAME"] = self._settings.get_str("git.user_name") or "OpenPipe"
        env["GIT_AUTHOR_EMAIL"] = env["GIT_COMMITTER_EMAIL"] = (
            self._settings.get_str("git.user_email") or "openpipe@localhost"
        )
        if token is None:
            token = self._settings.get_str("git.token")
        if token and target and target.startswith("https://github.com/"):
            basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
            env["GIT_CONFIG_COUNT"] = "1"
            env["GIT_CONFIG_KEY_0"] = "http.extraHeader"
            env["GIT_CONFIG_VALUE_0"] = f"Authorization: Basic {basic}"
        return env

    async def _token_for(self, target: str | None) -> str:
        return await self.github_token() if target and target.startswith("https://github.com/") else ""

    async def git(
        self,
        *args: str,
        cwd: Path | None = None,
        target: str | None = None,
        stdin: bytes | None = None,
        probe: bool = False,
    ) -> str:
        """
        Run ``git`` and return stdout; failures raise :class:`SourceError` with redacted stderr.

        ``probe`` marks a call whose failure is an expected answer (does this ref exist?): it is only logged at debug.
        """
        try:
            proc = await asyncio.create_subprocess_exec(
                "git",
                *args,
                cwd=cwd,
                env=self._env(target, await self._token_for(target)),
                stdin=asyncio.subprocess.DEVNULL if stdin is None else asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as error:
            message = "git is not installed"
            raise SourceError(message) from error
        try:
            out, err = await asyncio.wait_for(proc.communicate(stdin), GIT_TIMEOUT)
        except TimeoutError as error:
            proc.kill()
            await proc.wait()
            message = f"git {args[0]} timed out"
            raise SourceError(message) from error
        if proc.returncode:
            detail = redact(err.decode(errors="replace").strip().splitlines()[-1] if err.strip() else "")
            message = f"git {args[0]} failed: {detail}"
            level = logging.DEBUG if probe else logging.WARNING
            logger.log(level, "git_failed", extra={"command": args[0], "code": proc.returncode, "detail": detail})
            raise SourceError(message)
        return out.decode(errors="replace")

    def _lock(self, key: str) -> asyncio.Lock:
        return self._locks.setdefault(key, asyncio.Lock())

    def mirror_dir(self, key: str) -> Path:
        """Return the bare cache directory for ``key``."""
        return self._workspace / "repos" / key

    def run_dir(self, run_id: str) -> Path:
        """Return the per-run checkout directory."""
        return self._workspace / "runs" / run_id

    @staticmethod
    def key_for(repo: Repository | None, target: str) -> str:
        """Cache key: the repository id, or a hash of the target for ad-hoc sources."""
        return repo.id if repo else "adhoc-" + hashlib.sha256(target.encode()).hexdigest()[:12]

    async def prune_worktrees(self) -> None:
        """Forget git worktree metadata of checkouts that vanished (startup housekeeping)."""
        repos = self._workspace / "repos"
        if not repos.is_dir():
            return
        for mirror in repos.iterdir():
            if (mirror / "HEAD").exists():
                with contextlib.suppress(SourceError):
                    await self.git("worktree", "prune", cwd=mirror)

    # remote queries ---------------------------------------------------------------------------------------------

    async def list_heads(self, target: str) -> dict[str, str]:
        """Return ``{branch: sha}`` of a remote (URL or local git path) via ``git ls-remote``."""
        return parse_ls_remote(await self.git("ls-remote", "--heads", target, target=target))

    async def mirror_heads(self, mirror: Path) -> dict[str, str]:
        """Return ``{branch: sha}`` of the branches cached in ``mirror``."""
        out = await self.git("for-each-ref", "--format=%(objectname) %(refname:short)", "refs/heads", cwd=mirror)
        heads: dict[str, str] = {}
        for line in out.splitlines():
            sha, _, name = line.partition(" ")
            heads[name] = sha
        return heads

    async def commit_info(self, git_dir: Path, rev: str) -> CommitInfo:
        """Return metadata of ``rev`` inside ``git_dir``."""
        out = await self.git("log", "-1", f"--format={_COMMIT_FORMAT}", rev, cwd=git_dir)
        return parse_commit(out)

    async def commits_between(self, git_dir: Path, old: str | None, new: str, limit: int = 100) -> list[CommitInfo]:
        """Return commits in ``old..new`` (newest first); falls back to the tip when ``old`` is unknown."""
        if old:
            try:
                out = await self.git(
                    "log",
                    f"--max-count={limit}",
                    f"--format={_COMMIT_FORMAT}",
                    f"{old}..{new}",
                    cwd=git_dir,
                    probe=True,
                )
            except SourceError:
                out = ""
            records = [r for r in out.split("\x1e") if r.strip()]
            if records:
                return [parse_commit(r) for r in records]
        return [await self.commit_info(git_dir, new)]

    # mirrors ----------------------------------------------------------------------------------------------------

    async def fetch_mirror(self, key: str, target: str) -> Path:
        """Create or update the bare cache of ``target`` and return its path."""
        mirror = self.mirror_dir(key)
        depth = self._settings.get_int("git.clone_depth")
        async with self._lock(key):
            if not (mirror / "HEAD").exists():
                mirror.parent.mkdir(parents=True, exist_ok=True)
                await self.git("init", "--bare", "--quiet", str(mirror))
                await self.git("remote", "add", "origin", target, cwd=mirror)
            else:
                await self.git("remote", "set-url", "origin", target, cwd=mirror)
            args = ["fetch", "--quiet", "--prune", "--force"]
            if depth > 0:
                args.append(f"--depth={depth}")
            args += ["origin", "+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*"]
            await self.git(*args, cwd=mirror, target=target)
            await self._sync_head(mirror, target)
            await self._publish_remote_refs(mirror)
        return mirror

    async def _publish_remote_refs(self, mirror: Path) -> None:
        """
        Mirror every branch as ``refs/remotes/origin/<branch>`` and point ``origin/HEAD`` at the default one.

        Run checkouts are worktrees of the bare mirror, so they only see what lives in it. Tools that compare against
        the remote default branch (gitlab-ci-local evaluates ``rules:changes`` with ``git diff origin/<default>``)
        crash with "unknown revision origin/main" without these refs.
        """
        heads = await self.mirror_heads(mirror)
        existing = await self.git("for-each-ref", "--format=%(refname)", "refs/remotes/origin/", cwd=mirror)
        wanted = {f"refs/remotes/origin/{name}" for name in heads}
        commands = [f"update refs/remotes/origin/{name} {sha}" for name, sha in heads.items()]
        commands += [
            f"delete {ref}" for ref in existing.split() if ref not in wanted and ref != "refs/remotes/origin/HEAD"
        ]
        if commands:
            await self.git("update-ref", "--stdin", cwd=mirror, stdin=("\n".join(commands) + "\n").encode())
        try:
            head = (await self.git("symbolic-ref", "--short", "HEAD", cwd=mirror)).strip()
        except SourceError:
            return
        if head in heads:
            await self.git("symbolic-ref", "refs/remotes/origin/HEAD", f"refs/remotes/origin/{head}", cwd=mirror)

    async def _ensure_origin_head(self, repo: Path) -> None:
        """Give a local snapshot an ``origin/<default>`` ref and ``origin/HEAD`` (see :meth:`_publish_remote_refs`)."""
        try:
            await self.git("symbolic-ref", "refs/remotes/origin/HEAD", cwd=repo, probe=True)
        except SourceError:
            pass
        else:
            return
        try:
            branch = (await self.git("symbolic-ref", "--short", "HEAD", cwd=repo, probe=True)).strip()
        except SourceError:
            branch = "main"  # detached snapshot: gitlab-ci-local falls back to `main` as well
        ref = f"refs/remotes/origin/{branch}"
        try:
            await self.git("rev-parse", "--verify", "--quiet", ref, cwd=repo, probe=True)
        except SourceError:
            await self.git("update-ref", ref, "HEAD", cwd=repo)
        await self.git("symbolic-ref", "refs/remotes/origin/HEAD", ref, cwd=repo)

    async def _sync_head(self, mirror: Path, target: str) -> None:
        try:
            out = await self.git("ls-remote", "--symref", target, "HEAD", target=target, probe=True)
        except SourceError:
            return
        match = re.match(r"ref: refs/heads/(\S+)\s+HEAD", out)
        if match:
            await self.git("symbolic-ref", "HEAD", f"refs/heads/{match.group(1)}", cwd=mirror)

    async def resolve_ref(self, mirror: Path, ref: str | None) -> str:
        """Resolve a branch, tag or sha (default: the remote HEAD) to a commit sha."""
        candidates = [f"refs/heads/{ref}", f"refs/tags/{ref}", ref] if ref else ["HEAD"]
        for candidate in candidates:
            try:
                out = await self.git(
                    "rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}", cwd=mirror, probe=True
                )
            except SourceError:
                continue
            return out.strip()
        message = f"ref not found: {ref}" if ref else "repository has no commits"
        raise SourceError(message)

    # checkouts --------------------------------------------------------------------------------------------------

    async def prepare(self, run_id: str, source: RunSource, repo: Repository | None = None) -> Checkout:
        """Create the working tree of ``source`` for ``run_id`` (git worktree or local snapshot)."""
        if source.kind == "local":
            checkout = await self._prepare_local(run_id, source)
        elif not source.url:
            message = "git source without url"
            raise SourceError(message)
        else:
            checkout = await self._prepare_git(run_id, source.url, source.ref, repo)
        if source.patch:
            try:
                await self.apply_patch(checkout.path, source.patch)
            except SourceError:
                await checkout.cleanup()
                raise
        return checkout

    async def apply_patch(self, path: Path, patch: str) -> None:
        """Apply uncommitted work (``git diff --binary`` output) on top of a checkout; it stays uncommitted."""
        if not patch.endswith("\n"):
            patch += "\n"
        await self.git("apply", "--whitespace=nowarn", "-", cwd=path, stdin=patch.encode())
        # New files must be known to git (intent-to-add, nothing is committed): gitlab-ci-local only copies the
        # files `git ls-files` lists into its job containers.
        await self.git("add", "--intent-to-add", "--all", cwd=path)

    async def _prepare_git(self, run_id: str, url: str, ref: str | None, repo: Repository | None) -> Checkout:
        key = self.key_for(repo, url)
        mirror = await self.fetch_mirror(key, url)
        sha = await self.resolve_ref(mirror, ref)
        path = self.run_dir(run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        async with self._lock(key):
            await self.git("worktree", "add", "--detach", "--force", str(path), sha, cwd=mirror)
        commit = await self.commit_info(mirror, sha)

        async def cleanup() -> None:
            try:
                async with self._lock(key):
                    await self.git("worktree", "remove", "--force", str(path), cwd=mirror)
                    await self.git("worktree", "prune", cwd=mirror)
            except SourceError:
                logger.warning("worktree_remove_failed", extra={"path": str(path)})
            await asyncio.to_thread(_rmtree, path)

        return Checkout(path=path, commit=commit, ref=ref or "HEAD", _cleanup=cleanup)

    def local_origin(self, source: RunSource) -> Path:
        """Return the directory a local ``source`` is copied from (an upload, or a path below ``paths.local_roots``)."""
        if source.upload:
            return self.uploads.path(source.upload)
        if not source.path:
            message = "local source without path or upload"
            raise SourceError(message)
        return validate_local_path(source.path, self._settings.get_list("paths.local_roots"))

    async def _prepare_local(self, run_id: str, source: RunSource) -> Checkout:
        origin = self.local_origin(source)
        dest = self.run_dir(run_id)
        dest.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(
            shutil.copytree, origin, dest, symlinks=True, ignore=shutil.ignore_patterns(*SNAPSHOT_IGNORE)
        )

        async def cleanup() -> None:
            await asyncio.to_thread(_rmtree, dest)

        try:
            if not (dest / ".git").exists():
                await self.git("init", "--quiet", "-b", "main", cwd=dest)
                await self.git("add", "-A", cwd=dest)
                await self.git(
                    "-c", "commit.gpgsign=false", "commit", "--quiet", "--allow-empty", "-m", "snapshot", cwd=dest
                )
            elif source.ref:
                await self.git("checkout", "--quiet", "--detach", source.ref, cwd=dest)
            await self._ensure_origin_head(dest)
            commit = await self.commit_info(dest, "HEAD")
        except SourceError:
            await cleanup()
            raise
        return Checkout(path=dest, commit=commit, ref=source.ref, _cleanup=cleanup)

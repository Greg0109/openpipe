"""Synthetic pull_request context for act."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from openpipe.models import PipelineDefinition
from openpipe.runners.act import build_args
from openpipe.runners.base import RunRequest
from openpipe.runners.pull_request import describe, pull_request_event, standalone_git, uses_paths_filter


def _git(cwd: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "a",
        "GIT_AUTHOR_EMAIL": "a@a",
        "GIT_COMMITTER_NAME": "a",
        "GIT_COMMITTER_EMAIL": "a@a",
    }
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()  # noqa: S603, S607


@pytest.fixture
def worktree(tmp_path: Path) -> Path:
    src = tmp_path / "src"
    src.mkdir()
    _git(src, "init", "-q", "-b", "main")
    (src / "a.txt").write_text("a")
    _git(src, "add", "-A")
    _git(src, "commit", "-qm", "base")
    _git(src, "checkout", "-qb", "feat")
    (src / "b.txt").write_text("b")
    _git(src, "add", "-A")
    _git(src, "commit", "-qm", "change")
    mirror = tmp_path / "mirror.git"
    _git(tmp_path, "clone", "-q", "--bare", str(src), str(mirror))
    _git(mirror, "update-ref", "refs/remotes/origin/main", "refs/heads/main")
    _git(mirror, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    path = tmp_path / "wt"
    _git(mirror, "worktree", "add", "-q", "--detach", str(path), "feat")
    return path


async def test_describe_compares_with_the_default_branch(worktree: Path) -> None:
    pr = await describe(worktree)
    assert pr is not None
    assert pr.base_ref == "main"
    assert pr.base_sha == _git(worktree, "rev-parse", "refs/remotes/origin/main")
    assert pr.head_sha == _git(worktree, "rev-parse", "HEAD")
    assert pr.payload()["pull_request"]["number"] == 0


async def test_describe_without_git_is_none(tmp_path: Path) -> None:
    assert await describe(tmp_path) is None


async def test_standalone_git_is_temporary(worktree: Path) -> None:
    pr = await describe(worktree)
    assert pr is not None
    original = (worktree / ".git").read_text()
    async with standalone_git(worktree, pr):
        assert (worktree / ".git").is_dir()
        assert _git(worktree, "diff", "--name-only", f"{pr.base_sha}...{pr.head_sha}") == "b.txt"
    assert (worktree / ".git").read_text() == original


def test_paths_filter_detection(tmp_path: Path) -> None:
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    assert not uses_paths_filter(tmp_path)
    (workflows / "ci.yml").write_text("steps:\n  - uses: dorny/paths-filter@v3\n")
    assert uses_paths_filter(tmp_path)


def test_local_git_binds_the_checkout_and_blanks_the_token(tmp_path: Path) -> None:
    request = RunRequest(
        run_id="abc",
        checkout=tmp_path,
        definition=PipelineDefinition(provider="github"),
        event="pull_request",
        github_token="ghp_token",
    )
    event = tmp_path / "event.json"
    args = build_args(request, None, None, None, event, local_git=True)
    assert "--bind" in args
    assert ["--eventpath", str(event)] == args[args.index("--eventpath") : args.index("--eventpath") + 2]
    assert "GITHUB_TOKEN=" in args
    assert "GITHUB_TOKEN" not in args
    assert "--bind" not in build_args(request, None, None)


async def test_event_is_json(worktree: Path) -> None:
    pr = await describe(worktree)
    assert pr is not None
    assert json.loads(pull_request_event(pr))["pull_request"]["head"]["sha"] == pr.head_sha

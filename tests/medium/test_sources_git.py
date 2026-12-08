"""SourceManager against real git repositories (no network)."""

from pathlib import Path

import pytest

from openpipe.errors import PathNotAllowedError, SourceError
from openpipe.models import Repository, RunSource
from openpipe.services import Services
from tests.git_helpers import commit, git, make_repo


WORKFLOW = {".github/workflows/ci.yml": "name: CI\non: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps: [{run: ls}]\n"}


@pytest.fixture
def origin(tmp_path: Path) -> Path:
    return make_repo(tmp_path / "origin", WORKFLOW)


async def test_git_checkout_uses_detached_worktrees(services: Services, origin: Path) -> None:
    manager = services.sources
    source = RunSource(kind="git", url=str(origin), ref="main")
    first = await manager.prepare("run-a", source)
    second = await manager.prepare("run-b", source)  # concurrent runs get separate trees
    assert first.path != second.path
    assert (first.path / ".github/workflows/ci.yml").is_file()
    assert first.commit is not None
    assert first.commit.email == "ada@example.com"
    assert git(first.path, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD"  # detached
    await first.cleanup()
    assert not first.path.exists()
    assert second.path.exists()
    await second.cleanup()
    await second.cleanup()  # idempotent


async def test_ref_resolution_branches_tags_shas_and_errors(services: Services, origin: Path) -> None:
    git(origin, "tag", "v1")
    sha = commit(origin, "later.txt")
    git(origin, "checkout", "-q", "-b", "dev")
    dev_sha = commit(origin, "dev.txt")
    manager = services.sources
    mirror = await manager.fetch_mirror("k", str(origin))
    assert await manager.resolve_ref(mirror, "dev") == dev_sha
    assert await manager.resolve_ref(mirror, "main") == sha
    assert await manager.resolve_ref(mirror, sha) == sha
    assert await manager.resolve_ref(mirror, "v1") != sha
    assert await manager.resolve_ref(mirror, None)
    with pytest.raises(SourceError, match="ref not found"):
        await manager.resolve_ref(mirror, "nope")
    assert set(await manager.mirror_heads(mirror)) == {"main", "dev"}
    assert set(await manager.list_heads(str(origin))) == {"main", "dev"}


async def test_commits_between(services: Services, origin: Path) -> None:
    base = git(origin, "rev-parse", "HEAD")
    commit(origin, "a.txt", message="one")
    tip = commit(origin, "b.txt", message="two")
    mirror = await services.sources.fetch_mirror("c", str(origin))
    commits = await services.sources.commits_between(mirror, base, tip)
    assert [c.message for c in commits] == ["two", "one"]
    assert [c.message for c in await services.sources.commits_between(mirror, "deadbeef", tip)] == ["two"]
    assert [c.message for c in await services.sources.commits_between(mirror, None, tip)] == ["two"]


async def test_mirror_follows_remote_head_and_updates(services: Services, origin: Path) -> None:
    git(origin, "checkout", "-q", "-b", "trunk")
    await services.sources.fetch_mirror("k", str(origin))
    sha = commit(origin, "n.txt")
    mirror = await services.sources.fetch_mirror("k", str(origin))
    assert await services.sources.resolve_ref(mirror, None) == sha


async def test_git_errors_are_source_errors(services: Services, tmp_path: Path) -> None:
    with pytest.raises(SourceError, match="git fetch failed|git ls-remote failed"):
        await services.sources.fetch_mirror("bad", str(tmp_path / "missing"))
    with pytest.raises(SourceError, match="without url"):
        await services.sources.prepare("r", RunSource(kind="git"))
    with pytest.raises(SourceError, match="without path"):
        await services.sources.prepare("r", RunSource(kind="local"))


async def test_local_snapshot_initialises_git_and_ignores_heavy_dirs(services: Services, projects: Path) -> None:
    project = projects / "p"
    (project / "node_modules").mkdir(parents=True)
    (project / "node_modules" / "big.js").write_text("x")
    (project / ".gitlab-ci-local").mkdir()
    (project / ".gitlab-ci.yml").write_text("job:\n  script: [ls]\n")
    checkout = await services.sources.prepare("snap", RunSource(kind="local", path=str(project)))
    assert (checkout.path / ".git").exists()
    assert not (checkout.path / "node_modules").exists()
    assert not (project / ".git").exists()  # the original is never touched
    assert checkout.commit is not None
    assert git(checkout.path, "log", "--format=%an") == "OpenPipe"
    await checkout.cleanup()
    assert not checkout.path.exists()


async def test_local_snapshot_of_git_repo_honours_ref(services: Services, projects: Path) -> None:
    repo = make_repo(projects / "g", WORKFLOW)
    first = git(repo, "rev-parse", "HEAD")
    commit(repo, "second.txt")
    checkout = await services.sources.prepare("s", RunSource(kind="local", path=str(repo), ref=first))
    assert checkout.commit is not None
    assert checkout.commit.sha == first
    assert not (checkout.path / "second.txt").exists()
    await checkout.cleanup()
    with pytest.raises(SourceError, match="checkout failed"):
        await services.sources.prepare("s2", RunSource(kind="local", path=str(repo), ref="nope"))
    assert not services.sources.run_dir("s2").exists()


async def test_local_path_outside_roots_is_rejected(services: Services, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    with pytest.raises(PathNotAllowedError):
        await services.sources.prepare("r", RunSource(kind="local", path=str(outside)))


def test_token_only_reaches_github_https_via_environment(services: Services, settings_values: dict[str, object]) -> None:
    services.settings.patch({"git.token": "ghp_TOKEN"})
    github = services.sources._env("https://github.com/a/b")  # noqa: SLF001
    assert github["GIT_CONFIG_KEY_0"] == "http.extraHeader"
    assert "Basic" in github["GIT_CONFIG_VALUE_0"]
    for target in ("https://gitlab.com/a/b", "git@github.com:a/b", None, "/tmp/x"):  # noqa: S108
        assert "GIT_CONFIG_COUNT" not in services.sources._env(target)  # noqa: SLF001
    assert services.sources.key_for(Repository(id="r", name="r", kind="git"), "u") == "r"
    assert services.sources.key_for(None, "u").startswith("adhoc-")


async def test_patch_is_applied_on_top_of_the_checkout_and_a_bad_one_cleans_up(
    services: Services, origin: Path, tmp_path: Path
) -> None:
    work = tmp_path / "work"
    git(tmp_path, "clone", "-q", str(origin), str(work))
    (work / "new.txt").write_text("hello\n")
    (work / ".github/workflows/ci.yml").write_text("name: CI2\non: push\njobs: {}\n")
    git(work, "add", "-N", "new.txt")
    patch = git(work, "diff", "--binary") + "\n"
    source = RunSource(kind="git", url=str(origin), ref="main", patch=patch)
    checkout = await services.sources.prepare("run-p", source)
    assert (checkout.path / "new.txt").read_text() == "hello\n"
    assert "CI2" in (checkout.path / ".github/workflows/ci.yml").read_text()
    assert git(checkout.path, "status", "--porcelain")  # applied, never committed
    assert "new.txt" in git(checkout.path, "ls-files").splitlines()  # visible to tools that only copy tracked files
    await checkout.cleanup()

    broken = RunSource(
        kind="git", url=str(origin), ref="main", patch="diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n"
    )
    with pytest.raises(SourceError):
        await services.sources.prepare("run-q", broken)
    assert not services.sources.run_dir("run-q").exists()


async def test_checkouts_see_origin_refs_so_tools_comparing_against_the_default_branch_work(
    services: Services, origin: Path
) -> None:
    """gitlab-ci-local runs `git diff --name-only origin/<default>` for `rules:changes` - it must resolve."""
    git(origin, "checkout", "-q", "-b", "dev")
    commit(origin, "dev.txt")
    git(origin, "checkout", "-q", "main")
    checkout = await services.sources.prepare("run-o", RunSource(kind="git", url=str(origin), ref="dev"))
    assert git(checkout.path, "rev-parse", "origin/main") == git(origin, "rev-parse", "main")
    assert git(checkout.path, "rev-parse", "origin/dev") == git(origin, "rev-parse", "dev")
    assert git(checkout.path, "symbolic-ref", "--short", "refs/remotes/origin/HEAD") == "origin/main"
    assert "dev.txt" in git(checkout.path, "diff", "--name-only", "origin/main", "HEAD")  # what rules:changes does
    await checkout.cleanup()

    git(origin, "branch", "-q", "-D", "dev")  # a deleted branch must not linger as a stale remote ref
    second = await services.sources.prepare("run-o2", RunSource(kind="git", url=str(origin), ref="main"))
    assert not git(second.path, "for-each-ref", "refs/remotes/origin/dev")
    await second.cleanup()


async def test_local_snapshots_get_an_origin_default_branch_too(services: Services, tmp_path: Path) -> None:
    local = make_repo(tmp_path / "projects" / "plain", WORKFLOW)  # `projects` is the fixture's allowed local root
    checkout = await services.sources.prepare("run-l", RunSource(kind="local", path=str(local)))
    assert git(checkout.path, "symbolic-ref", "--short", "refs/remotes/origin/HEAD") == "origin/main"
    assert git(checkout.path, "diff", "--name-only", "origin/main") == ""
    await checkout.cleanup()


async def test_host_github_login_feeds_github_clones_and_runs(services: Services) -> None:
    services.settings.patch({"git.use_host_credentials": True})
    services.sources.github._environ = {"GH_TOKEN": "gho_host"}  # noqa: SLF001

    assert await services.sources.github_token() == "gho_host"
    assert await services.sources._token_for("https://github.com/a/b") == "gho_host"  # noqa: SLF001
    assert await services.sources._token_for("https://gitlab.com/a/b") == ""  # noqa: SLF001
    env = services.sources._env("https://github.com/a/b", "gho_host")  # noqa: SLF001
    assert env["GIT_CONFIG_KEY_0"] == "http.extraHeader"

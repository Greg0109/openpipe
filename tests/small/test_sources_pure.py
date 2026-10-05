"""Pure helpers of the source layer: path safety, slugs, parsing, docker mode resolution."""

from pathlib import Path

import pytest

from openpipe.docker_engine import resolve_mode
from openpipe.errors import PathNotAllowedError, SourceError
from openpipe.sources import parse_commit, parse_ls_remote, redact, slug_from_target, slugify, validate_local_path


def test_validate_local_path_accepts_roots_and_children(tmp_path: Path) -> None:
    child = tmp_path / "a" / "b"
    child.mkdir(parents=True)
    assert validate_local_path(str(child), [str(tmp_path)]) == child.resolve()
    assert validate_local_path(str(tmp_path), [str(tmp_path)]) == tmp_path.resolve()


def test_validate_local_path_rejects_traversal_symlinks_and_relative(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "link").symlink_to(outside)
    with pytest.raises(PathNotAllowedError):
        validate_local_path(str(root / ".." / "outside"), [str(root)])
    with pytest.raises(PathNotAllowedError):
        validate_local_path(str(root / "link"), [str(root)])
    with pytest.raises(PathNotAllowedError):
        validate_local_path(str(root), [])
    with pytest.raises(SourceError, match="absolute"):
        validate_local_path("relative/dir", [str(root)])
    with pytest.raises(SourceError, match="not a directory"):
        validate_local_path(str(root / "missing"), [str(root)])


def test_sibling_prefix_is_not_inside_root(tmp_path: Path) -> None:
    (tmp_path / "root").mkdir()
    (tmp_path / "root-evil").mkdir()
    with pytest.raises(PathNotAllowedError):
        validate_local_path(str(tmp_path / "root-evil"), [str(tmp_path / "root")])


@pytest.mark.parametrize(
    ("target", "slug"),
    [
        ("https://github.com/greg0109/openpipe.git", "greg0109-openpipe"),
        ("git@github.com:Org/Repo.git", "org-repo"),
        ("/home/me/Projects/my app/", "projects-my-app"),
        ("", "repo"),
    ],
)
def test_slug_from_target(target: str, slug: str) -> None:
    assert slug_from_target(target) == slug


def test_slugify_and_redact() -> None:
    assert slugify("Hello World!") == "hello-world"
    assert redact("fatal: https://user:pw@github.com/x") == "fatal: https://***@github.com/x"


def test_parse_ls_remote_and_commit() -> None:
    out = "aaa\trefs/heads/main\nbbb\trefs/heads/feat/x\nccc\trefs/tags/v1\n"
    assert parse_ls_remote(out) == {"main": "aaa", "feat/x": "bbb"}
    commit = parse_commit("abc123\x1fabc\x1fmsg\x1fAda\x1fada@x.io\x1f2026-01-01T00:00:00+00:00\x1e")
    assert (commit.short_sha, commit.email, commit.message) == ("abc", "ada@x.io", "msg")


def test_resolve_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    assert resolve_mode("dind") == "dind"
    assert resolve_mode("socket") == "socket"
    assert resolve_mode("auto", "tcp://x") == "socket"
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.setattr("openpipe.docker_engine.DEFAULT_SOCKET", Path("/nonexistent/docker.sock"))
    assert resolve_mode("auto") == "dind"

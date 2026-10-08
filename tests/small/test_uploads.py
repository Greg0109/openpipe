"""Packing a working tree and unpacking it safely on the server."""

import io
import subprocess
import tarfile
from pathlib import Path

import pytest

from openpipe.errors import NotFoundError, SourceError, ValidationFailedError
from openpipe.uploads import UploadStore, git_origin, pack_tree


def names(data: bytes) -> set[str]:
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        return set(archive.getnames())


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)  # noqa: S603, S607


def tar_with(entries: list[tuple[str, bytes | None, str | None]]) -> io.BytesIO:
    """Build a tar.gz from (name, content, symlink target) entries."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, content, link in entries:
            info = tarfile.TarInfo(name)
            if link:
                info.type = tarfile.SYMTYPE
                info.linkname = link
                archive.addfile(info)
            else:
                info.size = len(content or b"")
                archive.addfile(info, io.BytesIO(content or b""))
    buffer.seek(0)
    return buffer


def test_pack_git_tree_includes_uncommitted_and_untracked_but_not_ignored(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    (tmp_path / ".gitignore").write_text("secret.env\n")
    (tmp_path / "tracked.txt").write_text("v1")
    git(tmp_path, "add", ".")
    git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
    (tmp_path / "tracked.txt").write_text("v2 uncommitted")
    (tmp_path / "new.txt").write_text("untracked")
    (tmp_path / "secret.env").write_text("TOKEN=1")
    (tmp_path / "gone.txt").write_text("x")
    git(tmp_path, "add", "gone.txt")
    (tmp_path / "gone.txt").unlink()

    data = pack_tree(tmp_path)

    assert names(data) == {".gitignore", "tracked.txt", "new.txt"}
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        assert archive.extractfile("tracked.txt").read() == b"v2 uncommitted"  # type: ignore[union-attr]


def test_pack_plain_directory_skips_heavy_dirs(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("a")
    (tmp_path / "node_modules" / "x").mkdir(parents=True)
    (tmp_path / "node_modules" / "x" / "i.js").write_text("i")
    (tmp_path / ".git").mkdir()

    assert names(pack_tree(tmp_path)) == {"src/a.py"}


def test_pack_requires_directory(tmp_path: Path) -> None:
    with pytest.raises(ValidationFailedError):
        pack_tree(tmp_path / "missing")


def test_git_origin(tmp_path: Path) -> None:
    assert git_origin(tmp_path) is None
    git(tmp_path, "init", "-q")
    assert git_origin(tmp_path) is None
    git(tmp_path, "remote", "add", "origin", "git@github.com:a/b.git")
    assert git_origin(tmp_path) == "git@github.com:a/b.git"


def test_save_unpacks_and_delete_removes(tmp_path: Path) -> None:
    store = UploadStore(tmp_path / "uploads")
    upload_id = store.save(tar_with([("dir/a.txt", b"hello", None)]), max_bytes=0)

    assert (store.path(upload_id) / "dir" / "a.txt").read_text() == "hello"
    store.delete(upload_id)
    with pytest.raises(NotFoundError):
        store.path(upload_id)
    store.delete(upload_id)  # idempotent
    store.delete("../etc")  # ignored


def test_save_rejects_parent_traversal(tmp_path: Path) -> None:
    store = UploadStore(tmp_path / "uploads")
    with pytest.raises(SourceError):
        store.save(tar_with([("../evil.txt", b"x", None)]), max_bytes=0)
    assert not list((tmp_path / "uploads").iterdir())  # nothing left behind
    assert not (tmp_path / "evil.txt").exists()


def test_save_keeps_absolute_paths_inside_the_upload(tmp_path: Path) -> None:
    store = UploadStore(tmp_path / "uploads")
    upload_id = store.save(tar_with([("/abs/evil.txt", b"x", None)]), max_bytes=0)
    assert (store.path(upload_id) / "abs" / "evil.txt").read_text() == "x"
    assert not Path("/abs").exists()


def test_save_rejects_symlink_leaving_the_tree(tmp_path: Path) -> None:
    store = UploadStore(tmp_path / "uploads")
    with pytest.raises(SourceError):
        store.save(tar_with([("link", None, "/etc/passwd")]), max_bytes=0)


def test_save_enforces_size_limit(tmp_path: Path) -> None:
    store = UploadStore(tmp_path / "uploads")
    with pytest.raises(SourceError, match="larger"):
        store.save(tar_with([("big.bin", b"x" * 2048, None)]), max_bytes=1024)


def test_save_rejects_garbage_and_bad_ids(tmp_path: Path) -> None:
    store = UploadStore(tmp_path / "uploads")
    with pytest.raises(SourceError, match="invalid archive"):
        store.save(io.BytesIO(b"not a tarball"), max_bytes=0)
    with pytest.raises(ValidationFailedError):
        store.path("../../etc")

"""
Uploaded working trees: run a pipeline on files that exist only on the client.

* Client side (:func:`pack_tree`): ``git ls-files -co --exclude-standard`` (tracked + untracked, minus ignored),
  or a plain walk with :data:`SKIP_DIRS` skipped for a directory that is not a git repository, written to a ``tar.gz``.
* Server side (:class:`UploadStore`): the archive is unpacked into ``<workspace>/uploads/<id>`` with the ``data``
  tar filter (no absolute paths, no ``..``, no links leaving the tree, no device files). The runs then snapshot
  that directory exactly like a local path, so a retry works as long as the upload exists.
"""

import io
import logging
import os
import re
import shutil
import subprocess  # nosec B404
import tarfile
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

from openpipe.errors import NotFoundError, SourceError, ValidationFailedError


logger = logging.getLogger(__name__)

UPLOAD_ID_RE = re.compile(r"^[0-9a-f]{32}$")
SKIP_DIRS = frozenset({".git", ".gitlab-ci-local", "node_modules", ".venv", "__pycache__"})
MAX_MEMBERS = 200_000
MEGABYTE = 1024 * 1024
GIT_LS_TIMEOUT = 60


def _git_files(root: Path) -> list[str] | None:
    """Return the tracked and untracked, non-ignored files of the git work tree at ``root`` (``None``: not git)."""
    try:
        result = subprocess.run(  # noqa: S603  # nosec B603 B607
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],  # noqa: S607
            capture_output=True,
            check=False,
            timeout=GIT_LS_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return [name for name in result.stdout.decode(errors="surrogateescape").split("\0") if name]


def git_origin(root: Path) -> str | None:
    """Return the ``origin`` URL of the git work tree at ``root`` (``None`` when there is none)."""
    try:
        result = subprocess.run(  # noqa: S603  # nosec B603 B607
            ["git", "-C", str(root), "remote", "get-url", "origin"],  # noqa: S607
            capture_output=True,
            check=False,
            timeout=GIT_LS_TIMEOUT,
            text=True,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (result.stdout.strip() or None) if result.returncode == 0 else None


def _walk_files(root: Path) -> Iterator[str]:
    for current, dirs, files in os.walk(root):
        dirs[:] = [name for name in dirs if name not in SKIP_DIRS]
        for name in files:
            yield (Path(current) / name).relative_to(root).as_posix()


def pack_tree(root: Path) -> bytes:
    """
    Pack the working tree at ``root`` (uncommitted and untracked files included) into a ``tar.gz``.

    Raises:
        ValidationFailedError: ``root`` is not a directory.
    """
    if not root.is_dir():
        message = f"not a directory: {root}"
        raise ValidationFailedError(message)
    names = _git_files(root)
    if names is None:
        names = list(_walk_files(root))
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name in sorted(set(names)):
            path = root / name
            # `git ls-files` also lists files deleted in the work tree and submodule directories: skip them.
            if path.is_symlink() or path.is_file():
                archive.add(path, arcname=name, recursive=False)
    return buffer.getvalue()


class UploadStore:
    """Unpacked uploads below ``root`` (one directory per upload id)."""

    def __init__(self, root: Path) -> None:
        """Store uploads below ``root``."""
        self._root = root

    def path(self, upload_id: str) -> Path:
        """
        Return the directory of ``upload_id``.

        Raises:
            ValidationFailedError: ``upload_id`` is not a valid id.
            NotFoundError: the upload does not exist (anymore).
        """
        if not UPLOAD_ID_RE.fullmatch(upload_id):
            message = "invalid upload id"
            raise ValidationFailedError(message)
        path = self._root / upload_id
        if not path.is_dir():
            message = f"upload not found (expired or deleted): {upload_id}"
            raise NotFoundError(message)
        return path

    def save(self, data: BinaryIO, max_bytes: int) -> str:
        """
        Unpack the ``tar.gz`` in ``data`` and return the new upload id.

        Args:
            data: the archive.
            max_bytes: limit for the unpacked size (0 = unlimited).

        Raises:
            SourceError: the archive is unreadable, unsafe or too large.
        """
        upload_id = uuid.uuid4().hex
        dest = self._root / upload_id
        dest.mkdir(parents=True)
        try:
            self._extract(data, dest, max_bytes)
        except (tarfile.TarError, OSError, EOFError) as error:
            shutil.rmtree(dest, ignore_errors=True)
            message = f"invalid archive: {error}"
            raise SourceError(message) from error
        except SourceError:
            shutil.rmtree(dest, ignore_errors=True)
            raise
        logger.info("upload_saved", extra={"upload_id": upload_id})
        return upload_id

    @staticmethod
    def _extract(data: BinaryIO, dest: Path, max_bytes: int) -> None:
        total = 0
        with tarfile.open(fileobj=data, mode="r:gz") as archive:
            for count, member in enumerate(archive, start=1):
                total += max(member.size, 0)
                if count > MAX_MEMBERS:
                    message = f"archive has more than {MAX_MEMBERS} entries"
                    raise SourceError(message)
                if max_bytes and total > max_bytes:
                    message = f"archive is larger than {max_bytes // MEGABYTE} MB unpacked (paths.max_upload_mb)"
                    raise SourceError(message)
                if not (member.isfile() or member.isdir() or member.issym()):
                    message = f"unsupported entry in archive: {member.name}"
                    raise SourceError(message)
                try:
                    archive.extract(member, dest, filter="data")
                except tarfile.FilterError as error:
                    message = f"unsafe entry in archive: {error}"
                    raise SourceError(message) from error

    def delete(self, upload_id: str) -> None:
        """Remove an upload (no error when it is already gone)."""
        if UPLOAD_ID_RE.fullmatch(upload_id):
            shutil.rmtree(self._root / upload_id, ignore_errors=True)

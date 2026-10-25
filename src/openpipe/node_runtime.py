"""Provide a Node.js binary for job containers that ship without one (act does not mount GitHub's runner Node)."""

import asyncio
import logging
import platform
import re
import tarfile
import tempfile
import urllib.request
from pathlib import Path


logger = logging.getLogger(__name__)

NODE_DIST = "https://nodejs.org/dist"
_ARCHES = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}
_TIMEOUT_SECONDS = 120
NODE_MOUNT = "/usr/local/bin/node"

_JOB_KEY = re.compile(r"^(\s*)(?:runs-on|steps):")
_CONTAINER = re.compile(r"^(\s*)container:[ \t]*(.*?)[ \t]*$")
_OPTIONS = re.compile(r"^(\s*)options:[ \t]*(.*?)[ \t]*$")


def node_arch(machine: str | None = None) -> str:
    """Map ``platform.machine()`` to the architecture name used by nodejs.org linux builds."""
    machine = (machine or platform.machine()).lower()
    try:
        return _ARCHES[machine]
    except KeyError:
        message = f"no Node.js build for architecture '{machine}'"
        raise ValueError(message) from None


def node_url(version: str, arch: str) -> str:
    """Return the official linux tarball URL of a Node.js release."""
    version = version.removeprefix("v")
    return f"{NODE_DIST}/v{version}/node-v{version}-linux-{arch}.tar.xz"


def _download(version: str, arch: str, target: Path) -> None:
    url = node_url(version, arch)
    member = f"node-v{version.removeprefix('v')}-linux-{arch}/bin/node"
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        archive = Path(tmp) / "node.tar.xz"
        with urllib.request.urlopen(url, timeout=_TIMEOUT_SECONDS) as response, archive.open("wb") as out:  # noqa: S310
            while chunk := response.read(1 << 20):
                out.write(chunk)
        with tarfile.open(archive) as tar:
            source = tar.extractfile(member)
            if source is None:
                message = f"{member} not found in {url}"
                raise RuntimeError(message)
            partial = Path(tmp) / "node"
            partial.write_bytes(source.read())
        partial.chmod(0o755)
        partial.replace(target)


async def ensure_node(directory: Path, version: str, machine: str | None = None) -> Path:
    """Return the path of a linux ``node`` binary of ``version``, downloading it once into ``directory``."""
    arch = node_arch(machine)
    target = directory / f"node-v{version.removeprefix('v')}-linux-{arch}"
    if target.is_file():
        return target
    logger.info("node_download", extra={"version": version, "arch": arch})
    await asyncio.to_thread(_download, version, arch, target)
    return target


def mount_node_in_workflow(text: str, node_path: Path) -> str | None:
    """Add a read-only bind mount of ``node_path`` to every job-level ``container:``."""
    return add_container_options(text, f"-v {node_path}:{NODE_MOUNT}:ro")


def add_container_options(text: str, mount: str) -> str | None:
    """
    Append the docker run flags ``mount`` to the ``options`` of every job-level ``container:`` of a workflow document.

    act ignores ``--container-options`` for such jobs and only honours ``container.options``. The edit is textual so
    comments and key order survive; returns ``None`` when nothing changed.
    """
    lines = text.split("\n")
    job_indents = {len(m.group(1)) for line in lines if (m := _JOB_KEY.match(line))}
    out: list[str] = []
    changed = False
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        match = _CONTAINER.match(line)
        if not match or len(match.group(1)) not in job_indents:
            out.append(line)
            continue
        indent, value = match.group(1), match.group(2)
        if value and not value.startswith(("#", "{", "|", ">")):  # `container: image[ # comment]`
            image = re.sub(r"\s+#.*$", "", value)
            out += [f"{indent}container:", f"{indent}  image: {image}", f"{indent}  options: {mount}"]
            changed = True
            continue
        out.append(line)
        body = next((x for x in lines[index:] if x.strip() and not x.lstrip().startswith("#")), "")
        child = body[: len(body) - len(body.lstrip())]
        if value or len(child) <= len(indent):  # flow mapping / nothing nested: leave untouched
            continue
        end = index
        while end < len(lines) and (not lines[end].strip() or lines[end].startswith(child)):
            end += 1
        block = lines[index:end]
        for position, entry in enumerate(block):
            options = _OPTIONS.match(entry)
            if options and options.group(1) == child:
                if options.group(2) and not options.group(2).startswith(("|", ">")):
                    block[position] = f"{child}options: {options.group(2)} {mount}"
                    changed = True
                break
        else:
            block.insert(0, f"{child}options: {mount}")
            changed = True
        out += block
        index = end
    return "\n".join(out) if changed else None


def mount_node_in_checkout(checkout: Path, node_path: Path) -> list[str]:
    """Apply :func:`mount_node_in_workflow` to the workflow files of a (per-run) checkout; returns the files changed."""
    return add_container_options_in_checkout(checkout, f"-v {node_path}:{NODE_MOUNT}:ro")


def add_container_options_in_checkout(checkout: Path, mount: str) -> list[str]:
    """Apply :func:`add_container_options` to the workflow files of a (per-run) checkout; returns the files changed."""
    changed: list[str] = []
    directory = checkout / ".github" / "workflows"
    for path in sorted(directory.glob("*.y*ml")) if directory.is_dir() else []:
        updated = add_container_options(path.read_text(encoding="utf-8"), mount)
        if updated is not None:
            path.write_text(updated, encoding="utf-8")
            changed.append(path.name)
    return changed

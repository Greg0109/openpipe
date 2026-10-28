"""Move service ``ports:`` of a GitHub workflow off host ports that are already taken.

act publishes ``services.<id>.ports: ["5432:5432"]`` on the shared Docker daemon; when something else (a local
postgres, another run, a dev stack) holds the host port the job dies with "port is already allocated". The run's
checkout copy is rewritten to publish a free host port instead, and ``localhost:<port>`` references in the workflow
follow. References that go through ``job.services.<id>.ports[...]`` need nothing.
"""

import logging
import re
import socket
from collections.abc import Callable
from pathlib import Path

from openpipe.docker_engine import docker_env, run_capture


logger = logging.getLogger(__name__)

_PORTS_KEY = re.compile(r"^(\s*)ports\s*:\s*(#.*)?$")
_PORT_ITEM = re.compile(
    r"""^(?P<head>\s*-\s*["']?)(?P<bind>\d{1,3}(?:\.\d{1,3}){3}:)?(?P<host>\d+):(?P<rest>\d+(?:/\w+)?["']?\s*)$"""
)
_PUBLISHED = re.compile(r":(\d+)(?:-(\d+))?->")


def host_port_in_use(port: int) -> bool:
    """Whether a process on this machine already listens on (or holds) ``port``."""
    for family, address in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):  # noqa: S104
        try:
            with socket.socket(family, socket.SOCK_STREAM) as probe:
                probe.bind((address, port))
        except OSError as error:
            if error.errno in {98, 48, 10048}:  # EADDRINUSE (Linux, macOS, Windows)
                return True
    return False


def free_host_port() -> int:
    """Ask the OS for an unused TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("", 0))
        return int(probe.getsockname()[1])


async def docker_published_ports(host: str = "") -> set[int]:
    """Host ports published by running containers on the Docker daemon (empty when docker cannot be queried)."""
    code, out, _ = await run_capture(["docker", "ps", "--format", "{{.Ports}}"], env=docker_env(host))
    if code != 0:
        return set()
    ports: set[int] = set()
    for first, last in _PUBLISHED.findall(out):
        ports.update(range(int(first), int(last or first) + 1))
    return ports


def _follow_references(lines: list[str], start: int, end: int, job_moved: dict[int, int]) -> None:
    """Point ``localhost:<old>`` references of lines ``start:end`` at the moved ports, then forget them."""
    for old, new in job_moved.items():
        for number in range(start, end):
            lines[number] = re.sub(rf"\b(localhost|127\.0\.0\.1|0\.0\.0\.0):{old}\b", rf"\1:{new}", lines[number])
    job_moved.clear()


def remap_ports(
    text: str, busy: Callable[[int], bool], free: Callable[[], int], claimed: set[int] | None = None
) -> tuple[str, dict[int, int]]:
    """
    Rewrite service ``host:container`` ports of ``text`` that are busy or claimed by an earlier job.

    Jobs of one run can start together (act runs independent jobs concurrently), so a host port already published by
    another job counts as taken even while it is still free on the machine. ``claimed`` is shared across the workflow
    files of a run; ``localhost:<port>`` references follow, inside the job that moved. Returns the new text and the
    ``{old: new}`` host ports moved.
    """
    claimed = claimed if claimed is not None else set()
    lines = text.splitlines(keepends=True)
    moved: dict[int, int] = {}
    job_start = 0
    job_moved: dict[int, int] = {}
    ports_indent: int | None = None
    in_jobs = False

    for index, line in enumerate(lines):
        stripped = line.strip()
        if re.match(r"^jobs\s*:", line):
            in_jobs = True
        elif in_jobs and re.match(r"^ {2}[\w.-]+\s*:", line):
            _follow_references(lines, job_start, index, job_moved)
            job_start = index
            ports_indent = None
        key = _PORTS_KEY.match(line.rstrip("\n"))
        if key:
            ports_indent = len(key.group(1))
            continue
        if ports_indent is None or not stripped or stripped.startswith("#"):
            continue
        if len(line) - len(line.lstrip()) < ports_indent or not stripped.startswith("-"):
            ports_indent = None
            continue
        item = _PORT_ITEM.match(line.rstrip("\n"))
        if not item:
            continue
        host = int(item["host"])
        if host not in job_moved:
            if host in claimed or busy(host):
                job_moved[host] = free()
                moved[host] = job_moved[host]
            else:
                claimed.add(host)
                continue
        newline = line[len(line.rstrip("\n")) :]
        lines[index] = f"{item['head']}{item['bind'] or ''}{job_moved[host]}:{item['rest']}{newline}"
    _follow_references(lines, job_start, len(lines), job_moved)
    return "".join(lines), moved


def remap_ports_in_checkout(
    checkout: Path, busy: Callable[[int], bool], free: Callable[[], int] = free_host_port
) -> dict[int, int]:
    """Apply :func:`remap_ports` to the GitHub workflows of ``checkout``; returns ``{old: new}`` host ports."""
    moved: dict[int, int] = {}
    claimed: set[int] = set()
    directory = checkout / ".github" / "workflows"
    for path in sorted(directory.glob("*.y*ml")) if directory.is_dir() else []:
        text = path.read_text(encoding="utf-8")
        result, changed = remap_ports(text, busy, free, claimed)
        if changed:
            path.write_text(result, encoding="utf-8")
            moved.update(changed)
    return moved

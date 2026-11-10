"""
Scoped runs: narrow the steps of a pipeline to the files that changed.

A repository's ``scope_rules`` say which steps can be narrowed and how (``pytest {files}``). For a run with
``scope: changed`` the files changed in the checkout (against the merge base with the default branch, plus
uncommitted and untracked work) select what each of those steps runs.
"""

import posixpath
import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path, PurePosixPath

from openpipe.errors import SourceError
from openpipe.models import ScopeMap, ScopeRule
from openpipe.runners.pull_request import run_git


NOTHING_TO_RUN = "echo 'openpipe: no changed file selected for this step'"


@dataclass
class ScopePlan:
    """The outcome of scoping one run."""

    changed: list[str] = field(default_factory=list)
    full_because: str | None = None  # the changed file that forces a full run
    commands: dict[int, str] = field(default_factory=dict)  # rule index -> replacement command
    selected: dict[int, list[str]] = field(default_factory=dict)  # rule index -> files it runs on

    @property
    def files(self) -> list[str]:
        """Every file some rule runs on."""
        return sorted({name for names in self.selected.values() for name in names})


@lru_cache(maxsize=256)
def _glob_regex(pattern: str) -> re.Pattern[str]:
    out, index = [], 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            out.append("(?:.*/)?")
            index += 3
        elif pattern.startswith("**", index):
            out.append(".*")
            index += 2
        elif pattern[index] == "*":
            out.append("[^/]*")
            index += 1
        elif pattern[index] == "?":
            out.append("[^/]")
            index += 1
        else:
            out.append(re.escape(pattern[index]))
            index += 1
    return re.compile("".join(out))


def glob_match(path: str, pattern: str) -> bool:
    """Match ``path`` against a glob where ``**`` crosses directories and ``*`` / ``?`` do not."""
    return _glob_regex(pattern).fullmatch(path) is not None


def _mapped(path: str, mapping: ScopeMap) -> str | None:
    if not glob_match(path, mapping.pattern):
        return None
    pure = PurePosixPath(path)
    return mapping.to.format(
        path=path, dir=posixpath.dirname(path), name=pure.name, stem=pure.stem, suffix=pure.suffix
    )


def select_files(rule: ScopeRule, changed: list[str], exists: Callable[[str], bool]) -> list[str]:
    """Return the files ``rule`` runs on: matching changed files, and the files its ``map`` points to."""
    chosen = {name for name in changed if any(glob_match(name, pattern) for pattern in rule.files)}
    for name in changed:
        for mapping in rule.map:
            target = _mapped(name, mapping)
            if target and exists(target):
                chosen.add(target)
    return sorted(chosen)


def plan_scope(
    changed: list[str], rules: list[ScopeRule], full_on: list[str], exists: Callable[[str], bool]
) -> ScopePlan:
    """Decide the replacement command of every rule (none at all when a changed file forces a full run)."""
    plan = ScopePlan(changed=changed)
    plan.full_because = next((name for name in changed if any(glob_match(name, p) for p in full_on)), None)
    if plan.full_because:
        return plan
    for index, rule in enumerate(rules):
        files = select_files(rule, changed, exists)
        plan.selected[index] = files
        plan.commands[index] = rule.command.replace("{files}", shlex.join(files)) if files else NOTHING_TO_RUN
    return plan


def explicit_files(checkout: Path, files: list[str]) -> list[str]:
    """Return ``files`` normalised (relative, posix, sorted, unique); ``SourceError`` for a path outside or missing."""
    out: set[str] = set()
    for name in files:
        pure = PurePosixPath(name.strip().replace("\\", "/"))
        if not name.strip() or pure.is_absolute() or ".." in pure.parts:
            message = f"file '{name}' must be a path relative to the repository root"
            raise SourceError(message)
        normal = posixpath.normpath(str(pure))
        if not (checkout / normal).is_file():
            message = f"file '{normal}' does not exist in the checkout"
            raise SourceError(message)
        out.add(normal)
    return sorted(out)


async def changed_files(checkout: Path) -> list[str]:
    """
    List the files that differ from the merge base with the default branch, uncommitted and untracked ones included.

    On the default branch itself that is just the uncommitted work. Deleted files are left out.
    """
    try:
        head = await run_git(checkout, "rev-parse", "HEAD")
        try:
            base = await run_git(checkout, "merge-base", "HEAD", "refs/remotes/origin/HEAD")
        except SourceError:
            base = head
        plain = ("-c", "core.quotepath=off")
        tracked = await run_git(checkout, *plain, "diff", "--name-only", "--no-renames", "--diff-filter=d", base)
        untracked = await run_git(checkout, *plain, "ls-files", "--others", "--exclude-standard")
    except SourceError as error:
        message = f"cannot list the changed files: {error}"
        raise SourceError(message) from error
    return sorted({name for name in [*tracked.splitlines(), *untracked.splitlines()] if name})

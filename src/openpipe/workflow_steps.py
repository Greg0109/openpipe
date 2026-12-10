"""Remove steps that cannot work locally from the workflow files of a (per-run) checkout."""

import json
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import yaml


AWS_CONFIGURE_CREDENTIALS = "aws-actions/configure-aws-credentials"

_ITEM = re.compile(r"^(\s*)-(\s+)\S")
_REGION = re.compile(r"""^\s*aws-region:\s*['"]?([a-z]{2}(?:-[a-z]+)+-\d)['"]?\s*(?:#.*)?$""")
_USES = re.compile(r"""^\s*(?:-\s+)?uses:\s*['"]?([^\s'"#]+)""")


def _uses(block: list[str], key_indent: int) -> str | None:
    """Return the ``uses:`` value of a list item's own keys (first line is the ``- `` line)."""
    for position, line in enumerate(block):
        indent = len(line) - len(line.lstrip())
        if position == 0 or indent == key_indent:
            if match := _USES.match(line):
                return match.group(1)
        elif indent < key_indent and line.strip():
            break
    return None


def _own_key(block: list[str], key_indent: int, name: str) -> str | None:
    """Return the single-line value of a list item's own ``name:`` key (first line is the ``- `` line)."""
    pattern = re.compile(rf"^\s*(?:-\s+)?{name}:\s*(.+?)\s*$")
    for position, line in enumerate(block):
        indent = len(line) - len(line.lstrip())
        if (position == 0 or indent == key_indent) and (match := pattern.match(line)):
            return match.group(1)
    return None


def _stub(block: list[str], dash: int, key_indent: int) -> list[str] | None:
    """
    Return a no-op step standing in for ``block``, or ``None`` when the step has no ``id``.

    Later steps read ``steps.<id>.outcome`` / ``.outputs`` (a Slack notification, say), and actionlint rejects those
    when the step is gone; the stub keeps the id, name and ``if`` so the workflow stays valid.
    """
    step_id = _own_key(block, key_indent, "id")
    if not step_id:
        return None
    pad = " " * dash
    inner = " " * key_indent
    stub = [f"{pad}- id: {step_id}"]
    values = {key: _own_key(block, key_indent, key) for key in ("name", "if")}
    stub.extend(f"{inner}{key}: {value}" for key, value in values.items() if value)
    stub.append(f"{inner}run: echo 'skipped by OpenPipe (cannot run locally)'")
    return stub


def remove_steps(text: str, prefixes: list[str]) -> tuple[str, list[str]] | None:
    """
    Drop every list item whose ``uses:`` starts with one of ``prefixes``; ``None`` when nothing matched.

    A step with an ``id`` becomes a no-op step with that id instead (:func:`_stub`), so ``steps.<id>`` stays defined.

    The edit is textual so comments, ``on:`` and key order survive. Returns the new text and the removed ``uses``.
    """
    lines = text.split("\n")
    out: list[str] = []
    removed: list[str] = []
    index = 0
    while index < len(lines):
        match = _ITEM.match(lines[index])
        if not match:
            out.append(lines[index])
            index += 1
            continue
        dash = len(match.group(1))
        end = index + 1
        while end < len(lines) and (not lines[end].strip() or len(lines[end]) - len(lines[end].lstrip()) > dash):
            end += 1
        while end > index + 1 and not lines[end - 1].strip():  # keep the blank lines between items
            end -= 1
        block = lines[index:end]
        used = _uses(block, dash + len(match.group(2)) + 1)
        if used and any(used.startswith(prefix) for prefix in prefixes):
            removed.append(used)
            out.extend(_stub(block, dash, dash + len(match.group(2)) + 1) or [])
        else:
            out.extend(block)
        index = end
    return ("\n".join(out), removed) if removed else None


def skip_steps_in_checkout(checkout: Path, prefixes: list[str]) -> list[str]:
    """Apply :func:`remove_steps` to the GitHub workflows of ``checkout``; returns the ``uses`` values removed."""
    removed: list[str] = []
    directory = checkout / ".github" / "workflows"
    for path in sorted(directory.glob("*.y*ml")) if directory.is_dir() else []:
        result = remove_steps(path.read_text(encoding="utf-8"), prefixes)
        if result is not None:
            path.write_text(result[0], encoding="utf-8")
            removed += result[1]
    return removed


def job_closure(text: str, chosen: Collection[str], *, with_needs: bool = True) -> set[str] | None:
    """Return the chosen jobs plus their ``needs:``, transitively (``None`` when the YAML or a job is unusable)."""
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError:
        return None
    jobs = document.get("jobs") if isinstance(document, dict) else None
    if not isinstance(jobs, dict) or not set(chosen) <= set(jobs):
        return None
    keep: set[str] = set()
    pending = list(chosen)
    while pending:
        name = pending.pop()
        if name in keep:
            continue
        keep.add(name)
        if not with_needs:
            continue
        job = jobs.get(name)
        needs = job.get("needs", []) if isinstance(job, dict) else []
        pending += [needs] if isinstance(needs, str) else [str(n) for n in needs or []]
    return keep if keep <= set(jobs) else None


def _drop_job_keys(lines: list[str], job_indent: int, keys: tuple[str, ...] = ("needs", "if")) -> list[str]:
    """Remove the job-level ``keys`` (inline value, block list or folded text) from every job of the ``jobs:`` body."""
    out: list[str] = []
    child: int | None = None  # indent of the keys of the current job
    needs_indent: int | None = None  # inside a `needs:` value being dropped
    for line in lines:
        stripped = line.strip()
        depth = len(line) - len(line.lstrip())
        real = bool(stripped) and not stripped.startswith("#")
        if real and depth == job_indent:
            child = needs_indent = None
        elif real and child is None:
            child = depth
        if needs_indent is not None:
            if not stripped or depth > needs_indent or (depth == needs_indent and stripped.startswith("-")):
                continue
            needs_indent = None
        if real and child == depth and re.match(rf"(?:{'|'.join(keys)})\s*:", stripped):
            needs_indent = depth
            continue
        out.append(line)
    return out


_NEEDS_RESULT = re.compile(r"""\bneeds(?:\.[\w-]+|\[\s*['"][^'"]+['"]\s*\])\.result\b""")


def assume_needs_succeeded(text: str) -> str:
    """Replace every ``needs.<job>.result`` by ``'success'``: a job run alone behaves as if its dependencies passed."""
    return _NEEDS_RESULT.sub("'success'", text)


def keep_jobs(text: str, keep: Collection[str], *, drop_needs: bool = False) -> str | None:
    """
    Drop every job of the ``jobs:`` mapping that is not in ``keep``; ``None`` when the layout is not recognised.

    ``drop_needs`` also removes the ``needs:`` AND the job-level ``if:`` of the jobs that stay, so they run alone and
    cannot be skipped by a condition that reads the (now absent) ``needs`` context.
    Textual, like :func:`remove_steps`, so comments and key order survive.
    """
    lines = text.split("\n")
    start = next((i for i, line in enumerate(lines) if re.match(r"jobs\s*:\s*(#.*)?$", line)), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if lines[i].strip() and lines[i][0] not in " \t#"), len(lines))
    body = lines[start + 1 : end]
    indent = next(
        (len(line) - len(line.lstrip()) for line in body if line.strip() and not line.lstrip().startswith("#")), None
    )
    if indent is None:
        return None
    out: list[str] = []
    keeping = True
    for line in body:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and len(line) - len(line.lstrip()) == indent:
            match = re.match(r"""["']?([^"':\s]+)["']?\s*:""", stripped)
            if not match:
                return None
            keeping = match.group(1) in keep
        if keeping:
            out.append(line)
    if drop_needs:
        out = _drop_job_keys(out, indent)
    return "\n".join([*lines[: start + 1], *out, *lines[end:]])


def aws_region_of_steps(text: str) -> str | None:
    """
    Return the literal ``aws-region`` input of the first ``aws-actions/configure-aws-credentials`` step, if any.

    The action exports it as ``AWS_REGION``; later ``aws`` calls without ``--region`` depend on it.
    """
    lines = text.split("\n")
    for index, line in enumerate(lines):
        match = _ITEM.match(line)
        if not match:
            continue
        dash = len(match.group(1))
        end = index + 1
        while end < len(lines) and (not lines[end].strip() or len(lines[end]) - len(lines[end].lstrip()) > dash):
            end += 1
        block = lines[index:end]
        used = _uses(block, dash + len(match.group(2)) + 1)
        if used and used.startswith(AWS_CONFIGURE_CREDENTIALS):
            for entry in block:
                if region := _REGION.match(entry):
                    return region.group(1)
    return None


def uses_aws_credentials_action(checkout: Path) -> bool:
    """Whether a GitHub workflow of ``checkout`` has an ``aws-actions/configure-aws-credentials`` step."""
    directory = checkout / ".github" / "workflows"
    for path in sorted(directory.glob("*.y*ml")) if directory.is_dir() else []:
        if any(AWS_CONFIGURE_CREDENTIALS in line and _USES.match(line) for line in path.read_text("utf-8").split("\n")):
            return True
    return False


def aws_region_in_checkout(checkout: Path) -> str | None:
    """Return the first literal ``aws-region`` of the configure-aws-credentials steps in the GitHub workflows."""
    directory = checkout / ".github" / "workflows"
    for path in sorted(directory.glob("*.y*ml")) if directory.is_dir() else []:
        if region := aws_region_of_steps(path.read_text(encoding="utf-8")):
            return region
    return None


# --- per-run step plans: skip some steps of a job, or replace what a step runs ----------------------------------------

_JOBS_KEY = re.compile(r"^jobs:\s*(?:#.*)?$")
_STEPS_KEY = re.compile(r"^(\s+)steps:\s*(?:#.*)?$")
_NAME_KEY = re.compile(r"""^\s*(?:-\s+)?name:\s*(?:"([^"]*)"|'([^']*)'|([^#]*?))\s*(?:#.*)?$""")
_RUN_KEY = re.compile(r"^(\s*)(-\s+)?run:")
_SHELL_KEY = re.compile(r"^(\s*)(-\s+)?shell:")


@dataclass
class StepEdit:
    """Result of :func:`edit_job_steps`."""

    text: str
    job_found: bool = False
    names: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    replaced: list[str] = field(default_factory=list)
    no_run: list[str] = field(default_factory=list)  # asked to replace, but the step has no ``run:`` (an action)


def _indent_of(line: str) -> int:
    return len(line) - len(line.lstrip())


def _blank_or_comment(line: str) -> bool:
    return not line.strip() or line.lstrip().startswith("#")


def _job_range(lines: list[str], job_key: str) -> tuple[int, int, int] | None:
    """``(first line after the job key, end, job key indent)`` of ``jobs.<job_key>``."""
    jobs_at = next((i for i, line in enumerate(lines) if _JOBS_KEY.match(line)), None)
    if jobs_at is None:
        return None
    start = None
    job_indent = None
    for index in range(jobs_at + 1, len(lines)):
        line = lines[index]
        if _blank_or_comment(line):
            continue
        indent = _indent_of(line)
        if indent == 0:
            break  # next top-level key: the jobs section is over
        if job_indent is None:
            job_indent = indent
        if indent == job_indent:
            if start is not None:
                return start + 1, index, job_indent
            if re.match(rf"""^\s*['"]?{re.escape(job_key)}['"]?:\s*(?:#.*)?$""", line):
                start = index
    if start is not None and job_indent is not None:
        return start + 1, len(lines), job_indent
    return None


def _step_blocks(
    lines: list[str], begin: int, end: int, job_indent: int
) -> tuple[int, int, list[tuple[int, int]]] | None:
    """Return ``(first step line, end of steps, [(item start, item end)])`` of the job's ``steps:`` list."""
    steps_at = next(
        (i for i in range(begin, end) if (m := _STEPS_KEY.match(lines[i])) and len(m.group(1)) > job_indent), None
    )
    if steps_at is None:
        return None
    steps_indent = _indent_of(lines[steps_at])
    first = next((i for i in range(steps_at + 1, end) if not _blank_or_comment(lines[i])), None)
    if first is None or not lines[first].lstrip().startswith("- "):
        return None
    item_indent = _indent_of(lines[first])
    stop = end
    for index in range(first, end):
        line = lines[index]
        if _blank_or_comment(line):
            continue
        indent = _indent_of(line)
        if indent < item_indent or (indent == steps_indent and not line.lstrip().startswith("- ")):
            stop = index
            break
    while stop > first and _blank_or_comment(lines[stop - 1]):
        stop -= 1
    starts = [
        i for i in range(first, stop) if _indent_of(lines[i]) == item_indent and lines[i].lstrip().startswith("- ")
    ]
    blocks = [(start, starts[n + 1] if n + 1 < len(starts) else stop) for n, start in enumerate(starts)]
    return first, stop, blocks


def _step_name(block: list[str]) -> str | None:
    dash = _ITEM.match(block[0])
    key_indent = len(dash.group(1)) + 1 + len(dash.group(2)) if dash else 0
    for position, line in enumerate(block):
        if _blank_or_comment(line):
            continue
        if position and _indent_of(line) != key_indent:
            continue
        if match := _NAME_KEY.match(line):
            return (match.group(1) or match.group(2) or match.group(3) or "").strip()
    return None


PIPEFAIL_LINE = "(set -o pipefail) 2>/dev/null && set -o pipefail"


def _replace_run(block: list[str], command: str) -> list[str] | None:
    """Return ``block`` with its ``run:`` replaced by ``command`` (a block scalar); ``None`` without a ``run:``."""
    dash = _ITEM.match(block[0])
    key_indent = len(dash.group(1)) + 1 + len(dash.group(2)) if dash else 0
    for position, line in enumerate(block):
        match = _RUN_KEY.match(line)
        if not match or (position and _indent_of(line) != key_indent):
            continue
        end = position + 1
        while end < len(block) and (not block[end].strip() or _indent_of(block[end]) > key_indent):
            end += 1
        while end > position + 1 and not block[end - 1].strip():
            end -= 1
        prefix = f"{match.group(1)}{match.group(2) or ''}"
        lines = command.strip("\n").split("\n")
        if not any(
            _SHELL_KEY.match(other) and (index == 0 or _indent_of(other) == key_indent)
            for index, other in enumerate(block)
        ):
            # the default shell is ``bash -e``, without pipefail: ``cmd | grep`` would then pass whatever ``cmd`` did.
            # A runner image without bash falls back to ``sh -e`` (dash/busybox), where ``set -o pipefail`` is a fatal
            # error that kills the step before the command runs: probe in a subshell, enable only where supported.
            lines.insert(0, PIPEFAIL_LINE)
        body = [f"{' ' * (key_indent + 2)}{text}".rstrip() for text in lines]
        return [*block[:position], f"{prefix}run: |", *body, *block[end:]]
    return None


def edit_job_steps(text: str, job_key: str, skip: Collection[str], commands: Mapping[str, str]) -> StepEdit:
    """
    Drop the steps of ``jobs.<job_key>`` whose ``name`` is in ``skip`` and replace the ``run:`` of those named in
    ``commands``. Names match case-insensitively. Textual (comments and key order survive); the caller edits a
    throwaway checkout copy, never the user's files.
    """
    lines = text.split("\n")
    located = _job_range(lines, job_key)
    if located is None:
        return StepEdit(text=text)
    begin, end, job_indent = located
    blocks = _step_blocks(lines, begin, end, job_indent)
    result = StepEdit(text=text, job_found=True)
    if blocks is None:
        return result
    _, _, items = blocks
    wanted_skip = {name.casefold() for name in skip}
    wanted_cmd = {name.casefold(): command for name, command in commands.items()}
    out = lines[: items[0][0]] if items else lines
    for start, stop in items:
        block = lines[start:stop]
        name = _step_name(block)
        if name:
            result.names.append(name)
        if name and name.casefold() in wanted_skip:
            result.skipped.append(name)
            continue
        if name and name.casefold() in wanted_cmd:
            replaced = _replace_run(block, wanted_cmd[name.casefold()])
            if replaced is None:
                result.no_run.append(name)
            else:
                result.replaced.append(name)
                block = replaced
        out.extend(block)
    out.extend(lines[items[-1][1] :] if items else [])
    result.text = "\n".join(out)
    return result


def apply_step_plans(checkout: Path, plans: list[tuple[str, list[str], dict[str, str]]]) -> list[str]:
    """
    Apply ``(job id, skip, commands)`` plans to the GitHub workflows of ``checkout``; return the problems found.

    A GitHub job id is ``<workflow file>/<job key>`` (as listed by detect). Nothing is left half applied silently:
    every unknown job or step name is reported, with the step names that do exist.
    """
    problems: list[str] = []
    directory = checkout / ".github" / "workflows"
    for job_id, skip, commands in plans:
        file_name, _, job_key = job_id.rpartition("/")
        files = [directory / file_name] if file_name else sorted(directory.glob("*.y*ml")) if directory.is_dir() else []
        for path in files:
            if not path.is_file():
                continue
            edit = edit_job_steps(path.read_text(encoding="utf-8"), job_key or job_id, skip, commands)
            if not edit.job_found:
                continue
            path.write_text(edit.text, encoding="utf-8")
            available = ", ".join(edit.names) or "none have a name"
            skipped = {done.casefold() for done in edit.skipped}
            replaced = {done.casefold() for done in edit.replaced}
            no_run = {done.casefold() for done in edit.no_run}
            problems.extend(
                f"{job_id}: no step named '{name}' to skip (steps: {available})"
                for name in skip
                if name.casefold() not in skipped
            )
            for name in commands:
                if name.casefold() in no_run:
                    problems.append(f"{job_id}: step '{name}' uses an action and has no command to replace")
                elif name.casefold() not in replaced:
                    problems.append(f"{job_id}: no step named '{name}' to run (steps: {available})")
            break
        else:
            problems.append(f"{job_id}: job not found in the workflows")
    return problems


_SCRIPT_KEY = re.compile(r"^(\s*)script:\s*(?:#.*)?$")
_SCRIPT_ITEM = re.compile(r"""^(\s*)-\s+(?P<quote>['"]?)(?P<text>.*?)(?P=quote)\s*$""")


def _gitlab_job_range(lines: list[str], job_key: str) -> tuple[int, int] | None:
    """``(first line after the key, end)`` of the top-level job ``job_key``."""
    key = re.compile(rf"""^['"]?{re.escape(job_key)}['"]?:\s*(?:#.*)?$""")
    start = next((i for i, line in enumerate(lines) if key.match(line)), None)
    if start is None:
        return None
    for index in range(start + 1, len(lines)):
        if lines[index].strip() and _indent_of(lines[index]) == 0 and not lines[index].lstrip().startswith("#"):
            return start + 1, index
    return start + 1, len(lines)


def replace_script_lines(text: str, job_key: str, commands: Mapping[str, str]) -> tuple[str, list[str]]:
    """
    Replace single-line ``script:`` items of the top-level job ``job_key`` of a ``.gitlab-ci.yml``.

    ``commands`` maps the exact script line (case-insensitive) to its replacement. Items written as block scalars,
    or inherited through ``extends``/anchors, are not touched. Returns the new text and the lines replaced.
    """
    lines = text.split("\n")
    located = _gitlab_job_range(lines, job_key)
    if located is None:
        return text, []
    wanted = {line.strip().casefold(): command for line, command in commands.items()}
    replaced: list[str] = []
    script_indent: int | None = None
    for index in range(*located):
        line = lines[index]
        if _blank_or_comment(line):
            continue
        if key := _SCRIPT_KEY.match(line):
            script_indent = len(key.group(1))
            continue
        indent = _indent_of(line)
        left_script = script_indent is not None and (
            indent < script_indent or (indent == script_indent and not line.lstrip().startswith("- "))
        )
        if left_script:
            script_indent = None
        item = _SCRIPT_ITEM.match(line) if script_indent is not None else None
        command = wanted.get(item.group("text").strip().casefold()) if item else None
        if item and command is not None:
            lines[index] = f"{item.group(1)}- {json.dumps(command)}"
            replaced.append(item.group("text").strip())
    return "\n".join(lines), replaced


# Jobs that change something outside the machine keep their conditions even when the rules are bypassed.
_SHIPS = re.compile(r"deploy|release|publish|promote|rollback|push", re.IGNORECASE)
# A condition about the outcome of the run, not about the repository, or a job switched off on purpose: keep it.
_OUTCOME = re.compile(r"\b(?:failure|cancelled)\s*\(")
_OFF = re.compile(r"^\s*(?:\$\{\{\s*)?false\s*(?:\}\})?\s*$", re.IGNORECASE)


def _ships(key: str, job: Mapping) -> bool:
    permissions = job.get("permissions")
    writes = permissions == "write-all" or (isinstance(permissions, dict) and "write" in permissions.values())
    named = f"{key} {job.get('name', '')} {job.get('uses', '')}"  # `uses`: a reusable workflow (deploy.yml, ...)
    return writes or "environment" in job or bool(_SHIPS.search(named))


def _needs(job: object) -> list[str]:
    needs = job.get("needs") if isinstance(job, dict) else None
    if isinstance(needs, str):
        return [needs]
    return [str(item) for item in needs] if isinstance(needs, list) else []


def _downstream(jobs: Mapping, roots: Collection[str]) -> set[str]:
    """Return the jobs that need (directly or through other jobs) one of ``roots``."""
    found: set[str] = set()
    grew = True
    while grew:
        grew = False
        for key, job in jobs.items():
            if str(key) not in found and any(need in roots or need in found for need in _needs(job)):
                found.add(str(key))
                grew = True
    return found


def ignore_job_rules(text: str) -> tuple[str, list[str], list[str]]:
    """
    Remove the job-level ``if:`` that would skip a job: ``(new text, jobs unlocked, jobs that keep theirs)``.

    Jobs that deploy or publish (by name, reusable workflow, ``environment:`` or write permissions), jobs that react
    to a failure and jobs switched off with ``if: false`` keep their condition. A deploy/publish job that needs an
    unlocked job (directly or not) gets ``if: false``: it only ran because that job was skipped before. When such a
    job cannot be edited, nothing in the workflow is unlocked. Step-level ``if:`` is never touched.
    """
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError:
        return text, [], []
    jobs = document.get("jobs") if isinstance(document, dict) else None
    if not isinstance(jobs, dict):
        return text, [], []
    lines = text.split("\n")
    unlocked: list[str] = []
    kept: list[str] = []
    for key, job in jobs.items():
        if not isinstance(job, dict) or "if" not in job:
            continue
        found = _job_range(lines, str(key))
        condition = str(job["if"])
        if found is None or _ships(str(key), job) or _OUTCOME.search(condition) or _OFF.match(condition):
            kept.append(str(key))
            continue
        begin, end, indent = found
        lines[begin:end] = _drop_job_keys(lines[begin:end], indent, ("if",))
        unlocked.append(str(key))
    for key in sorted(_downstream(jobs, unlocked)):
        job = jobs[key] if key in jobs else next(j for k, j in jobs.items() if str(k) == key)
        if not isinstance(job, dict) or not _ships(key, job):
            continue
        found = _job_range(lines, key)
        if found is None:  # a deploy job that cannot be held back: unlock nothing
            return text, [], sorted({*unlocked, *kept, key})
        begin, end, indent = found
        body = _drop_job_keys(lines[begin:end], indent, ("if",))
        child = next((_indent_of(line) for line in body if not _blank_or_comment(line)), indent + 2)
        lines[begin:end] = [f"{' ' * child}if: false  # openpipe: it needs a job whose `if:` was ignored", *body]
        if key not in kept:
            kept.append(key)
    return "\n".join(lines), unlocked, kept


def ignore_job_rules_in_checkout(checkout: Path) -> tuple[list[str], list[str]]:
    """Apply :func:`ignore_job_rules` to every workflow of a (throwaway) checkout."""
    unlocked: list[str] = []
    kept: list[str] = []
    directory = checkout / ".github" / "workflows"
    for path in sorted(directory.glob("*.y*ml")) if directory.is_dir() else []:
        text, now_unlocked, now_kept = ignore_job_rules(path.read_text(encoding="utf-8", errors="replace"))
        if now_unlocked:
            path.write_text(text, encoding="utf-8")
        unlocked += [f"{path.name}/{job}" for job in now_unlocked]
        kept += [f"{path.name}/{job}" for job in now_kept]
    return unlocked, kept

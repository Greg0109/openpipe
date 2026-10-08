"""Remove steps that cannot work locally from the workflow files of a (per-run) checkout."""

import re
from pathlib import Path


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


def remove_steps(text: str, prefixes: list[str]) -> tuple[str, list[str]] | None:
    """
    Drop every list item whose ``uses:`` starts with one of ``prefixes``; ``None`` when nothing matched.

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

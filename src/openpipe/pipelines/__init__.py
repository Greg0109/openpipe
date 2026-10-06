"""Pipeline detection and parsing for GitHub Actions and GitLab CI."""

import json
import logging
import shutil
from pathlib import Path

from openpipe.docker_engine import run_capture
from openpipe.errors import SourceError
from openpipe.models import PipelineDefinition, Provider
from openpipe.pipelines.github import parse_github, workflow_files
from openpipe.pipelines.gitlab import GITLAB_FILE, merge_list_json, parse_gitlab


logger = logging.getLogger(__name__)

LIST_TIMEOUT = 60.0


def detect_providers(root: Path) -> list[Provider]:
    """Return the providers whose definition files exist below ``root`` (github first)."""
    providers: list[Provider] = []
    if workflow_files(root):
        providers.append("github")
    if (root / GITLAB_FILE).is_file():
        providers.append("gitlab")
    return providers


async def _gitlab_list_json(root: Path) -> list[dict] | None:
    if shutil.which("gitlab-ci-local") is None:
        return None
    code, out, _ = await run_capture(["gitlab-ci-local", "--cwd", ".", "--list-json"], limit=LIST_TIMEOUT, cwd=root)
    start = out.find("[")
    if code != 0 or start < 0:
        return None
    try:
        data = json.loads(out[start:])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, list) else None


async def load_definition(root: Path, provider: Provider | None = None) -> PipelineDefinition:
    """
    Detect and parse the pipeline in ``root``.

    Args:
        root: checkout directory.
        provider: force one provider when both are present (default: GitHub first).

    Raises:
        SourceError: nothing recognisable (or the requested provider) is present.
    """
    available = detect_providers(root)
    if not available:
        message = "no pipeline found (.github/workflows/*.yml or .gitlab-ci.yml)"
        raise SourceError(message)
    chosen = provider or available[0]
    if chosen not in available:
        message = f"no {chosen} pipeline found in this source"
        raise SourceError(message)
    if chosen == "github":
        definition = parse_github(root)
    else:
        definition = parse_gitlab(root)
        listed = await _gitlab_list_json(root)
        if listed is not None:
            definition = merge_list_json(definition, listed)
    definition.available_providers = available
    return definition

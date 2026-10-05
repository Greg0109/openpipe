"""Parser for ``.gitlab-ci.yml`` (best effort; ``gitlab-ci-local --list-json`` is preferred when available)."""

import copy
import logging
from pathlib import Path
from typing import Any

import yaml

from openpipe.models import PipelineDefinition, PipelineJob


logger = logging.getLogger(__name__)

GITLAB_FILE = ".gitlab-ci.yml"
DEFAULT_STAGES = [".pre", "build", "test", "deploy", ".post"]
RESERVED = frozenset(
    {
        "stages",
        "variables",
        "default",
        "include",
        "workflow",
        "image",
        "services",
        "cache",
        "before_script",
        "after_script",
        "spec",
    }
)
_MAX_PREVIEW = 12


class _Loader(yaml.SafeLoader):
    """Safe loader that tolerates GitLab's custom ``!reference`` tag."""


def _reference(loader: yaml.SafeLoader, node: yaml.Node) -> list[Any]:
    return ["!reference", *loader.construct_sequence(node)]  # type: ignore[arg-type]


_Loader.add_constructor("!reference", _reference)


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def resolve_extends(name: str, jobs: dict[str, Any], _seen: tuple[str, ...] = ()) -> dict[str, Any]:
    """Return job ``name`` with its ``extends`` chain merged (cycles and unknown parents are ignored)."""
    job = jobs.get(name)
    if not isinstance(job, dict) or name in _seen:
        return {}
    parents = job.get("extends")
    parents = [parents] if isinstance(parents, str) else list(parents or [])
    merged: dict[str, Any] = {}
    for parent in parents:
        merged = _merge(merged, resolve_extends(str(parent), jobs, (*_seen, name)))
    return _merge(merged, {k: v for k, v in job.items() if k != "extends"})


def _image(value: Any) -> str | None:  # noqa: ANN401
    if isinstance(value, dict):
        value = value.get("name")
    return str(value) if value else None


def _needs(value: Any) -> list[str]:  # noqa: ANN401
    names: list[str] = []
    for item in value or []:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict) and item.get("job"):
            names.append(str(item["job"]))
    return names


def _script(job: dict[str, Any]) -> list[str]:
    script = job.get("script")
    lines = [script] if isinstance(script, str) else [str(s) for s in (script or []) if isinstance(s, str)]
    return [line.strip().splitlines()[0] for line in lines if line.strip()][:_MAX_PREVIEW]


def _allow_failure(value: Any) -> bool:  # noqa: ANN401
    return value is True


def parse_gitlab_text(text: str, file: str = GITLAB_FILE) -> PipelineDefinition:
    """Parse the contents of a ``.gitlab-ci.yml`` document."""
    definition = PipelineDefinition(provider="gitlab", files=[file])
    try:
        document = yaml.load(text, Loader=_Loader)  # noqa: S506 - subclass of SafeLoader
    except yaml.YAMLError as error:
        definition.warnings.append(f"{file}: invalid YAML ({error.__class__.__name__})")
        return definition
    if not isinstance(document, dict):
        definition.warnings.append(f"{file}: not a pipeline mapping")
        return definition
    if "include" in document:
        definition.warnings.append(
            "`include` is not resolved by the built-in parser; jobs from includes may be missing"
        )
    defaults = document.get("default") if isinstance(document.get("default"), dict) else {}
    stages = [str(s) for s in document.get("stages") or DEFAULT_STAGES]
    for name, raw in document.items():
        if name in RESERVED or str(name).startswith(".") or not isinstance(raw, dict):
            continue
        job = resolve_extends(str(name), document)
        stage = str(job.get("stage") or "test")
        if stage not in stages:
            stages.append(stage)
        definition.jobs.append(
            PipelineJob(
                id=str(name),
                name=str(name),
                stage=stage,
                needs=_needs(job.get("needs")),
                image=_image(job.get("image") or defaults.get("image") or document.get("image")),
                steps=_script(job),
                allow_failure=_allow_failure(job.get("allow_failure")),
                when=str(job.get("when") or "on_success"),
            )
        )
    definition.stages = stages
    return definition


def parse_gitlab(root: Path) -> PipelineDefinition:
    """Parse ``<root>/.gitlab-ci.yml``."""
    return parse_gitlab_text((root / GITLAB_FILE).read_text(encoding="utf-8", errors="replace"))


def merge_list_json(parsed: PipelineDefinition, listed: list[dict[str, Any]]) -> PipelineDefinition:
    """
    Combine the parser's result with ``gitlab-ci-local --list-json`` output.

    The tool's list is authoritative for which jobs exist (it resolves ``include``/``extends``/``rules``);
    the parser contributes what the list lacks (image, script preview).
    """
    by_name = {job.id: job for job in parsed.jobs}
    jobs: list[PipelineJob] = []
    stages = list(parsed.stages)
    for item in listed:
        name = str(item["name"])
        known = by_name.get(name)
        stage = str(item.get("stage") or (known.stage if known else "test"))
        if stage not in stages:
            stages.append(stage)
        jobs.append(
            PipelineJob(
                id=name,
                name=name,
                stage=stage,
                needs=_needs(item.get("needs")),
                image=known.image if known else None,
                steps=known.steps if known else [],
                allow_failure=bool(item.get("allow_failure", False)),
                when=str(item.get("when") or "on_success"),
            )
        )
    result = parsed.model_copy(update={"jobs": jobs, "stages": stages})
    result.warnings = [w for w in parsed.warnings if "`include`" not in w]
    return result

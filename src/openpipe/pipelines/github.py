"""Parser for GitHub Actions workflow files (``.github/workflows/*.yml|yaml``)."""

import logging
from pathlib import Path
from typing import Any

import yaml

from openpipe.models import PipelineDefinition, PipelineJob, WorkflowInfo


logger = logging.getLogger(__name__)

WORKFLOW_DIR = ".github/workflows"
_MAX_PREVIEW = 12


def workflow_files(root: Path) -> list[Path]:
    """Return the workflow files below ``root`` (sorted)."""
    directory = root / WORKFLOW_DIR
    if not directory.is_dir():
        return []
    return sorted(p for p in directory.iterdir() if p.is_file() and p.suffix in {".yml", ".yaml"})


def _events(on: Any) -> list[str]:  # noqa: ANN401
    if isinstance(on, str):
        return [on]
    if isinstance(on, list):
        return [str(item) for item in on]
    if isinstance(on, dict):
        return [str(key) for key in on]
    return []


def _step_label(step: Any) -> str:  # noqa: ANN401
    if not isinstance(step, dict):
        return str(step)
    if step.get("name"):
        return str(step["name"])
    if step.get("uses"):
        return f"uses: {step['uses']}"
    run = str(step.get("run", "")).strip()
    return run.splitlines()[0] if run else "step"


def _image(job: dict[str, Any]) -> str | None:
    container = job.get("container")
    if isinstance(container, str):
        return container
    if isinstance(container, dict) and container.get("image"):
        return str(container["image"])
    runs_on = job.get("runs-on")
    if isinstance(runs_on, list):
        runs_on = runs_on[0] if runs_on else None
    if isinstance(runs_on, dict):
        runs_on = runs_on.get("labels")
        runs_on = runs_on[0] if isinstance(runs_on, list) and runs_on else runs_on
    return str(runs_on) if runs_on else None


def _as_list(value: Any) -> list[str]:  # noqa: ANN401
    if value is None:
        return []
    return [str(v) for v in value] if isinstance(value, list) else [str(value)]


def parse_workflow(file: str, text: str) -> tuple[WorkflowInfo, list[PipelineJob], list[str]]:
    """Parse one workflow document; returns ``(info, jobs, warnings)``. Job ids are ``<file>/<job>``."""
    warnings: list[str] = []
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError as error:
        return WorkflowInfo(name=Path(file).name, file=file), [], [f"{file}: invalid YAML ({error.__class__.__name__})"]
    if not isinstance(document, dict):
        return WorkflowInfo(name=Path(file).name, file=file), [], [f"{file}: not a workflow mapping"]
    on = document.get("on", document.get(True))  # YAML 1.1 parses the bare key `on` as boolean True
    name = str(document.get("name") or Path(file).name)
    info = WorkflowInfo(name=name, file=file, events=_events(on))
    jobs: list[PipelineJob] = []
    filename = Path(file).name
    for job_id, job in (document.get("jobs") or {}).items():
        if not isinstance(job, dict):
            continue
        steps = [_step_label(step) for step in (job.get("steps") or [])][:_MAX_PREVIEW]
        if "uses" in job:  # reusable workflow call
            steps = [f"uses: {job['uses']}"]
        jobs.append(
            PipelineJob(
                id=f"{filename}/{job_id}",
                name=str(job.get("name") or job_id),
                stage=name,
                needs=[f"{filename}/{need}" for need in _as_list(job.get("needs"))],
                image=_image(job),
                steps=steps,
                allow_failure=bool(job.get("continue-on-error") is True),
                when=str(job["if"]) if job.get("if") is not None else None,
                container=bool(job.get("container")),
            )
        )
    return info, jobs, warnings


def parse_github(root: Path) -> PipelineDefinition:
    """Parse every workflow below ``root`` into one :class:`PipelineDefinition`."""
    definition = PipelineDefinition(provider="github")
    for path in workflow_files(root):
        relative = path.relative_to(root).as_posix()
        info, jobs, warnings = parse_workflow(relative, path.read_text(encoding="utf-8", errors="replace"))
        definition.files.append(relative)
        definition.workflows.append(info)
        definition.stages.append(info.name)
        definition.jobs.extend(jobs)
        definition.warnings.extend(warnings)
    definition.stages = list(dict.fromkeys(definition.stages))
    return definition

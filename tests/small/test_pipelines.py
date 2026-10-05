"""Pipeline parsers (GitHub workflows, .gitlab-ci.yml)."""

from pathlib import Path

import pytest

from openpipe.errors import SourceError
from openpipe.pipelines import detect_providers, load_definition
from openpipe.pipelines.github import parse_github, parse_workflow
from openpipe.pipelines.gitlab import merge_list_json, parse_gitlab_text, resolve_extends


def _github_repo(root: Path, fixtures: Path) -> Path:
    target = root / ".github" / "workflows"
    target.mkdir(parents=True)
    (target / "ci.yml").write_text((fixtures / "pipelines/github/ci.yml").read_text())
    return root


def test_github_workflow_is_parsed(tmp_path: Path, fixtures_dir: Path) -> None:
    definition = parse_github(_github_repo(tmp_path, fixtures_dir))
    assert definition.provider == "github"
    assert definition.files == [".github/workflows/ci.yml"]
    assert definition.workflows[0].name == "CI"
    assert definition.workflows[0].events == ["push", "pull_request"]
    jobs = {j.id: j for j in definition.jobs}
    assert set(jobs) == {"ci.yml/build", "ci.yml/test", "ci.yml/fail"}
    assert jobs["ci.yml/test"].needs == ["ci.yml/build"]
    assert jobs["ci.yml/build"].steps == ["Say hello", "Second step"]
    assert jobs["ci.yml/build"].image == "ubuntu-latest"
    assert jobs["ci.yml/fail"].when == "${{ github.event_name == 'nothing' }}"
    assert definition.stages == ["CI"]


@pytest.mark.parametrize(
    ("text", "warning"),
    [("a: [", "invalid YAML"), ("- 1", "not a workflow")],
)
def test_github_invalid_documents_warn(text: str, warning: str) -> None:
    info, jobs, warnings = parse_workflow("w.yml", text)
    assert jobs == []
    assert warning in warnings[0]
    assert info.file == "w.yml"


def test_github_variants() -> None:
    text = """
name: V
on: {push: {branches: [main]}, workflow_dispatch: }
jobs:
  a:
    runs-on: [self-hosted, linux]
    container: {image: node:20}
    continue-on-error: true
    steps:
      - uses: actions/checkout@v4
      - run: |
          make build
          make test
  b:
    uses: ./.github/workflows/other.yml
    needs: a
  c:
    runs-on: {group: g, labels: [big]}
    steps: [{run: ""}]
"""
    info, jobs, _ = parse_workflow("v.yml", text)
    assert info.events == ["push", "workflow_dispatch"]
    by_id = {j.id: j for j in jobs}
    assert by_id["v.yml/a"].image == "node:20"
    assert by_id["v.yml/a"].allow_failure is True
    assert by_id["v.yml/a"].steps == ["uses: actions/checkout@v4", "make build"]
    assert by_id["v.yml/b"].steps == ["uses: ./.github/workflows/other.yml"]
    assert by_id["v.yml/c"].image == "big"
    assert by_id["v.yml/c"].steps == ["step"]


def test_gitlab_pipeline_is_parsed(fixtures_dir: Path) -> None:
    definition = parse_gitlab_text((fixtures_dir / "pipelines/gitlab/gitlab-ci.yml").read_text())
    jobs = {j.id: j for j in definition.jobs}
    assert set(jobs) == {"build-job", "unit", "lint"}  # `.hidden` and `variables` are not jobs
    assert jobs["build-job"].image == "alpine:3.20"  # inherited through extends
    assert jobs["build-job"].steps == ['echo "building $GREETING"', 'echo "to stderr" >&2']
    assert jobs["unit"].needs == ["build-job"]
    assert jobs["lint"].allow_failure is True
    assert definition.stages == ["build", "test"]


def test_gitlab_include_reference_and_cycles_are_tolerated() -> None:
    text = """
include: [{local: a.yml}]
default: {image: ruby:3}
.a: {extends: .b, script: [x]}
.b: {extends: .a, variables: {A: 1}}
job:
  extends: [.a]
  stage: custom
  needs: [{job: other, artifacts: true}, plain]
  allow_failure: {exit_codes: 1}
  script:
    - !reference [.setup, script]
    - echo hi
"""
    definition = parse_gitlab_text(text)
    assert "include" in definition.warnings[0]
    job = definition.jobs[0]
    assert (job.stage, job.image, job.needs) == ("custom", "ruby:3", ["other", "plain"])
    assert job.allow_failure is False
    assert definition.stages[-1] == "custom"
    assert resolve_extends("missing", {}) == {}


@pytest.mark.parametrize("text", ["a: [", "- 1"])
def test_gitlab_invalid_documents_warn(text: str) -> None:
    assert parse_gitlab_text(text).warnings


def test_merge_list_json_is_authoritative() -> None:
    parsed = parse_gitlab_text("include: x\nstages: [build]\nbuild:\n  stage: build\n  image: alpine\n  script: [a]\n")
    listed = [
        {"name": "build", "stage": "build", "when": "on_success", "allow_failure": False},
        {"name": "deploy", "stage": "deploy", "when": "manual", "allow_failure": True, "needs": [{"job": "build"}]},
    ]
    merged = merge_list_json(parsed, listed)
    by_id = {j.id: j for j in merged.jobs}
    assert by_id["build"].image == "alpine"
    assert by_id["deploy"].needs == ["build"]
    assert by_id["deploy"].when == "manual"
    assert merged.stages == ["build", "deploy"]
    assert merged.warnings == []


async def test_load_definition_detects_and_prefers(tmp_path: Path, fixtures_dir: Path) -> None:
    with pytest.raises(SourceError, match="no pipeline"):
        await load_definition(tmp_path)
    _github_repo(tmp_path, fixtures_dir)
    (tmp_path / ".gitlab-ci.yml").write_text("job:\n  script: [a]\n")
    assert detect_providers(tmp_path) == ["github", "gitlab"]
    assert (await load_definition(tmp_path)).provider == "github"
    gitlab = await load_definition(tmp_path, "gitlab")
    assert gitlab.provider == "gitlab"
    assert gitlab.available_providers == ["github", "gitlab"]
    only = tmp_path / "only"
    only.mkdir()
    (only / ".gitlab-ci.yml").write_text("job:\n  script: [a]\n")
    with pytest.raises(SourceError, match="no github"):
        await load_definition(only, "github")

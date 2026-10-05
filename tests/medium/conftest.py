"""Shared pytest-bdd steps for the API features."""

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pytest_bdd import given, parsers, then, when

from openpipe.services import Services
from tests.fakes import FakeRunner


GITHUB_WORKFLOW = """name: CI
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo build
  test:
    runs-on: ubuntu-latest
    needs: build
    steps:
      - run: echo test
"""
GITLAB_PIPELINE = "stages: [build]\nbuild-job:\n  stage: build\n  script: [echo hi]\n"


@pytest.fixture
def context() -> dict[str, Any]:
    """Scratch space shared between the steps of a scenario."""
    return {}


@pytest.fixture
def projects(settings_values: dict[str, object]) -> Path:
    """The (single) allowed local root."""
    return Path(settings_values["paths.local_roots"][0])  # type: ignore[index]


@pytest.fixture
def fake_runners(services: Services) -> dict[str, FakeRunner]:
    """Replace the real runners by fakes."""
    fakes = {"github": FakeRunner("github"), "gitlab": FakeRunner("gitlab")}
    services.runners.update(fakes)
    return fakes


def wait_for_run(client: TestClient, run_id: str, final: bool = True, timeout: float = 20.0) -> dict[str, Any]:
    """Poll until the run reaches a final (or any non-queued) status."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] in {"success", "failed", "cancelled", "error"} or (not final and run["status"] == "running"):
            return run
        time.sleep(0.05)
    message = f"run {run_id} did not finish: {run}"
    raise AssertionError(message)


@given(parsers.parse('a local project "{name}" with a {provider} pipeline'), target_fixture="project_path")
def _local_project(projects: Path, name: str, provider: str) -> Path:
    root = projects / name
    if provider == "github":
        (root / ".github" / "workflows").mkdir(parents=True)
        (root / ".github" / "workflows" / "ci.yml").write_text(GITHUB_WORKFLOW)
    else:
        root.mkdir()
        (root / ".gitlab-ci.yml").write_text(GITLAB_PIPELINE)
    return root


@given("a repository for the local project", target_fixture="repo_id")
def _local_repo(client: TestClient, project_path: Path) -> str:
    response = client.post("/api/repositories", json={"path": str(project_path)})
    assert response.status_code == 201
    return response.json()["id"]


@given("fake runners are installed")
def _fakes(fake_runners: dict[str, FakeRunner]) -> None:
    return


@given(parsers.parse('the {provider} runner {outcome}'))
def _outcome(fake_runners: dict[str, FakeRunner], provider: str, outcome: str) -> None:
    fake_runners[provider].outcome = {"fails": "failed", "hangs": "hang", "errors": "error", "crashes": "crash"}[outcome]


@when(parsers.parse('I GET "{path}"'), target_fixture="response")
def _get(client: TestClient, path: str) -> Any:
    return client.get(path)


@when(parsers.parse('I DELETE "{path}"'), target_fixture="response")
def _delete(client: TestClient, path: str) -> Any:
    return client.delete(path)


@then(parsers.parse("the response status is {code:d}"))
def _status(response: Any, code: int) -> None:
    assert response.status_code == code, response.text


@then(parsers.parse('the response detail mentions "{text}"'))
def _detail(response: Any, text: str) -> None:
    assert text in response.json()["detail"]


@then(parsers.parse('the JSON field "{path}" equals {value}'))
def _json_equals(response: Any, path: str, value: str) -> None:
    import json  # noqa: PLC0415

    node: Any = response.json()
    for part in path.split("."):
        node = node[int(part)] if isinstance(node, list) else node[part]
    assert node == json.loads(value)


JsonCheck = Callable[[Any], bool]

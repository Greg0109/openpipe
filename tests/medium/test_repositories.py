"""Repository API scenarios."""

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from pytest_bdd import given, parsers, scenarios, when


scenarios("repositories.feature")


@given(parsers.parse("a repository from {payload}"))
def _given_repo(client: TestClient, payload: str) -> None:
    assert client.post("/api/repositories", json=json.loads(payload)).status_code == 201


@when(parsers.parse("I create a repository from {payload}"), target_fixture="response")
def _create(client: TestClient, payload: str) -> Any:
    return client.post("/api/repositories", json=json.loads(payload))


@when("I register the local project as a repository", target_fixture="response")
def _create_local(client: TestClient, project_path: Path) -> Any:
    return client.post("/api/repositories", json={"path": str(project_path)})


@when(parsers.parse('I PATCH "{path}" with {payload}'), target_fixture="response")
def _patch(client: TestClient, path: str, payload: str) -> Any:
    return client.patch(path, json=json.loads(payload))


@when("I GET the pipeline of the repository", target_fixture="response")
def _pipeline(client: TestClient, repo_id: str) -> Any:
    return client.get(f"/api/repositories/{repo_id}/pipeline")


@when(parsers.parse('I POST "{path}" for the local project'), target_fixture="response")
def _detect(client: TestClient, path: str, project_path: Path) -> Any:
    return client.post(path, json={"path": str(project_path)})

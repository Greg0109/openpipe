"""System and setup status scenarios."""

import json
from typing import Any

from fastapi.testclient import TestClient
from pytest_bdd import given, parsers, scenarios, then


scenarios("system.feature")


@given(parsers.parse("I PATCH settings with {payload}"))
def _patch(client: TestClient, payload: str) -> None:
    assert client.patch("/api/settings", json=json.loads(payload)).status_code == 200


@then("the system info lists the workspace below the data directory")
def _dirs(response: Any, settings_values: dict[str, object]) -> None:
    body = response.json()
    assert body["workspace_dir"] == str(settings_values["paths.workspace_dir"])
    assert body["state_dir"] == str(settings_values["paths.state_dir"])
    assert body["local_roots"] == settings_values["paths.local_roots"]
    assert set(body["tools"]) == {"git", "act", "gitlab_ci_local"}
    assert body["version"]

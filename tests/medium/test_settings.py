"""Settings API scenarios."""

import json
from typing import Any

from fastapi.testclient import TestClient
from pytest_bdd import parsers, scenarios, then, when


scenarios("settings.feature")


@when(parsers.parse("I PATCH settings with {payload}"), target_fixture="response")
def _patch(client: TestClient, payload: str) -> Any:
    return client.patch("/api/settings", json=json.loads(payload))


def _field(response: Any, key: str) -> dict[str, Any]:
    return next(f for f in response.json()["fields"] if f["key"] == key)


@then(parsers.parse('the settings include the key "{key}" in group "{group}"'))
def _has_key(response: Any, key: str, group: str) -> None:
    assert _field(response, key)["group"] == group


@then(parsers.parse('the setting "{key}" has value {value:d}'))
def _value(response: Any, key: str, value: int) -> None:
    assert _field(response, key)["value"] == value


@then(parsers.parse('the secret "{key}" is masked but reported as set'))
def _masked(response: Any, key: str) -> None:
    field = _field(response, key)
    assert field["value"] == ""
    assert field["is_set"] is True
    assert "ghp_secret" not in response.text

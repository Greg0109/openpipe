"""``/api/settings/aws-login`` wiring: status, start/409, cancel, and the SSE stream."""

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from openpipe.api.aws_login import _aws_login_stream
from openpipe.aws_login import AwsLoginSession
from openpipe.services import Services


def _install_fake(services: Services, lines: list[str], *, blocks: bool = False) -> AwsLoginSession:
    async def fake_stream(argv: list[str], cwd: Path, env: dict[str, str], on_line) -> int:
        for line in lines:
            on_line("stdout", line)
        if blocks:
            await asyncio.sleep(999)
        return 0

    session = AwsLoginSession(services.settings, stream=fake_stream)
    services.aws_login = session
    return session


def test_status_is_idle_before_any_login(client: TestClient) -> None:
    body = client.get("/api/settings/aws-login").json()
    assert body == {"state": "idle", "profile": "", "url": None, "code": None}


def test_start_then_start_again_is_a_conflict(client: TestClient, services: Services) -> None:
    _install_fake(services, ["waiting..."], blocks=True)
    first = client.post("/api/settings/aws-login/start", json={"profile": "sploro"})
    assert first.status_code == 200
    assert first.json() == {"state": "running", "profile": "sploro", "url": None, "code": None}

    second = client.post("/api/settings/aws-login/start", json={"profile": "sploro"})
    assert second.status_code == 409
    assert "already running" in second.json()["detail"]
    client.post("/api/settings/aws-login/cancel")


def test_cancel_stops_the_running_login(client: TestClient, services: Services) -> None:
    _install_fake(services, ["waiting..."], blocks=True)
    client.post("/api/settings/aws-login/start", json={"profile": "sploro"})

    cancelled = client.post("/api/settings/aws-login/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json() == {"state": "cancelled", "profile": "sploro", "url": None, "code": None}

    status = client.get("/api/settings/aws-login").json()
    assert status["state"] == "cancelled"


def test_events_stream_carries_the_device_code_and_the_final_result(
    client: TestClient, services: Services
) -> None:
    lines = [
        "please open https://device.sso.example.com/",
        "and enter code ABCD-1234",
    ]
    _install_fake(services, lines)
    client.post("/api/settings/aws-login/start", json={"profile": "sploro"})

    with client.stream("GET", "/api/settings/aws-login/events") as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())

    assert "event: device_code" in body
    assert '"code": "ABCD-1234"' in body
    assert "event: done" in body
    assert '"state": "ok"' in body


def test_status_reports_the_device_code_once_seen(client: TestClient, services: Services) -> None:
    _install_fake(services, ["open https://device.sso.example.com/", "code DEFG-5678"])
    client.post("/api/settings/aws-login/start", json={"profile": "sploro"})
    with client.stream("GET", "/api/settings/aws-login/events") as response:
        "".join(response.iter_text())  # drain to completion

    status = client.get("/api/settings/aws-login").json()
    assert status == {
        "state": "ok",
        "profile": "sploro",
        "url": "https://device.sso.example.com/",
        "code": "DEFG-5678",
    }


async def test_a_reconnecting_stream_still_sees_a_device_code_an_earlier_connection_already_consumed(
    services: Services,
) -> None:
    """Regression: `asyncio.Queue` has no replay, so a dialog closed-then-reopened mid-login used to get stuck on
    "waiting for the device code" forever even though it was already shown once (see `AwsLoginSession.device_code`
    and `_aws_login_stream`'s replay-before-draining-the-queue fix). Drives `_aws_login_stream` directly rather than
    through a live HTTP connection, since the login is deliberately still "running" (never reaches "done") and a
    real streamed response has no clean way to abandon it mid-flight from a synchronous test client."""
    session = _install_fake(services, ["open https://device.sso.example.com/", "code ZZZZ-9999"], blocks=True)
    session.start("sploro")
    await asyncio.sleep(0.05)

    # An earlier connection pulls the device_code event (and the log lines before it) off the shared queue, then
    # disconnects (its generator is simply dropped here) before a "done" event ever arrives.
    first = _aws_login_stream(services)
    seen = ""
    async for chunk in first:
        seen += chunk
        if "device_code" in seen:
            break
    assert "ZZZZ-9999" in seen
    await first.aclose()

    # A second, later connection must still see it even though the queue itself has nothing left to replay.
    second = _aws_login_stream(services)
    replayed = await anext(second)
    assert "event: device_code" in replayed
    assert "ZZZZ-9999" in replayed
    await second.aclose()

    await session.cancel()

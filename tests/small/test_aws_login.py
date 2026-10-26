"""Unit tests for the device-code AWS SSO login session (``aws_login.py``)."""

import asyncio
from pathlib import Path

import pytest

from openpipe.aws_login import AwsLoginSession, LoginEvent
from openpipe.errors import ConflictError
from openpipe.settings_store import DictSource, SettingsStore


def _settings(tmp_path: Path, **values: object) -> SettingsStore:
    return SettingsStore(DictSource(values), tmp_path / "overrides.json", environ={})


def _drain(queue: asyncio.Queue[LoginEvent]) -> list[LoginEvent]:
    events = []
    while not queue.empty():
        events.append(queue.get_nowait())
    return events


def fake_stream(lines: list[str], exit_code: int = 0):
    """Build a fake ``stream_process`` that feeds ``lines`` to ``on_line`` as stdout, then returns ``exit_code``."""

    async def run(argv: list[str], cwd: Path, env: dict[str, str], on_line) -> int:
        for line in lines:
            on_line("stdout", line)
        return exit_code

    return run


async def test_emits_device_code_once_both_url_and_code_seen(tmp_path: Path) -> None:
    lines = [
        "Attempting to automatically open the SSO authorization page in your default browser.",
        "If the browser does not open, please open the following URL:",
        "https://device.sso.eu-west-1.amazonaws.com/",
        "Then enter the code:",
        "WXYZ-ABCD",
        "Successfully logged into Start URL",
    ]
    session = AwsLoginSession(_settings(tmp_path, **{"cloud.aws_profile": "sploro"}), home=tmp_path, stream=fake_stream(lines))
    queue = session.start()
    await asyncio.sleep(0.05)
    events = _drain(queue)

    kinds = [e["kind"] for e in events]
    assert kinds.count("device_code") == 1
    assert kinds.count("log") == len(lines) + 1  # + the "$ aws sso login ..." announcement line
    device = next(e for e in events if e["kind"] == "device_code")
    assert device["data"] == {"url": "https://device.sso.eu-west-1.amazonaws.com/", "code": "WXYZ-ABCD"}
    assert events[-1] == {"kind": "done", "data": {"state": "ok"}}
    assert session.state == "ok"
    assert session.profile == "sploro"


async def test_keeps_streaming_raw_lines_when_the_regex_never_matches(tmp_path: Path) -> None:
    lines = ["doing some setup...", "still working", "done, no code was printed in this fake run"]
    session = AwsLoginSession(_settings(tmp_path), home=tmp_path, stream=fake_stream(lines, exit_code=0))
    queue = session.start("sploro")
    await asyncio.sleep(0.05)
    events = _drain(queue)

    assert not any(e["kind"] == "device_code" for e in events)
    log_lines = [e["data"]["line"] for e in events if e["kind"] == "log"]
    assert all(line in log_lines for line in lines)
    assert session.state == "ok"


async def test_nonzero_exit_code_is_reported_as_failed(tmp_path: Path) -> None:
    session = AwsLoginSession(_settings(tmp_path), home=tmp_path, stream=fake_stream(["boom"], exit_code=1))
    queue = session.start("sploro")
    await asyncio.sleep(0.05)
    events = _drain(queue)

    assert events[-1] == {"kind": "done", "data": {"state": "failed"}}
    assert session.state == "failed"


async def test_device_code_is_retained_on_the_session_after_the_queue_drains(tmp_path: Path) -> None:
    """A second SSE connection can't replay an `asyncio.Queue` another connection already drained."""
    lines = ["open https://device.sso.eu-west-1.amazonaws.com/", "code: PQRS-7890"]
    session = AwsLoginSession(_settings(tmp_path, **{"cloud.aws_profile": "sploro"}), home=tmp_path, stream=fake_stream(lines))
    queue = session.start()
    await asyncio.sleep(0.05)
    _drain(queue)  # simulate an earlier SSE connection consuming every event, then disconnecting

    assert session.device_code == {"url": "https://device.sso.eu-west-1.amazonaws.com/", "code": "PQRS-7890"}


async def test_device_code_is_cleared_by_a_fresh_start(tmp_path: Path) -> None:
    session = AwsLoginSession(
        _settings(tmp_path),
        home=tmp_path,
        stream=fake_stream(["open https://device.sso.example/", "code: AAAA-1111"]),
    )
    queue = session.start("sploro")
    await asyncio.sleep(0.05)
    _drain(queue)
    assert session.device_code is not None

    session._stream = fake_stream(["still waiting, no code in this run yet"])  # noqa: SLF001
    session.start("sploro")
    await asyncio.sleep(0.05)
    assert session.device_code is None


async def test_start_while_running_raises_conflict(tmp_path: Path) -> None:
    async def never_returns(argv: list[str], cwd: Path, env: dict[str, str], on_line) -> int:
        await asyncio.sleep(999)
        return 0

    session = AwsLoginSession(_settings(tmp_path), home=tmp_path, stream=never_returns)
    session.start("sploro")
    assert session.running
    with pytest.raises(ConflictError):
        session.start("other-profile")
    await session.cancel()


async def test_cancel_stops_the_subprocess_and_marks_cancelled(tmp_path: Path) -> None:
    killed = asyncio.Event()

    async def blocks_until_cancelled(argv: list[str], cwd: Path, env: dict[str, str], on_line) -> int:
        on_line("stdout", "waiting for the device code to be approved...")
        try:
            await asyncio.sleep(999)
        except asyncio.CancelledError:
            killed.set()
            raise
        return 0

    session = AwsLoginSession(_settings(tmp_path), home=tmp_path, stream=blocks_until_cancelled)
    queue = session.start("sploro")
    await asyncio.sleep(0.05)
    assert session.running

    await session.cancel()

    assert killed.is_set()
    assert session.state == "cancelled"
    events = _drain(queue)
    assert events[-1] == {"kind": "done", "data": {"state": "cancelled"}}


async def test_blank_profile_falls_back_to_the_configured_default(tmp_path: Path) -> None:
    session = AwsLoginSession(
        _settings(tmp_path, **{"cloud.aws_profile": "configured"}), home=tmp_path, stream=fake_stream(["ok"])
    )
    session.start()
    assert session.profile == "configured"
    await asyncio.sleep(0.05)


async def test_syncs_aws_config_from_the_source_dir_when_configured(tmp_path: Path) -> None:
    source = tmp_path / "host-aws"
    source.mkdir()
    (source / "config").write_text("[profile sploro]\nsso_start_url = https://example\n")
    home = tmp_path / "container-home"
    home.mkdir()

    session = AwsLoginSession(_settings(tmp_path, **{"cloud.aws_source_dir": str(source)}), home=home, stream=fake_stream(["ok"]))
    session.start("sploro")
    await asyncio.sleep(0.05)

    assert (home / ".aws" / "config").read_text() == (source / "config").read_text()


class _RecordingToken:
    def __init__(self) -> None:
        self.forced = 0

    async def state(self, *, force: bool = False) -> str:
        self.forced += force
        return "ok"


async def test_successful_login_force_refreshes_the_token_state(tmp_path: Path) -> None:
    token = _RecordingToken()
    session = AwsLoginSession(
        _settings(tmp_path, **{"cloud.aws_profile": "sploro"}),
        home=tmp_path,
        stream=fake_stream(["Successfully logged into Start URL"]),
        token=token,  # type: ignore[arg-type]
    )
    session.start()
    await asyncio.sleep(0.05)
    assert session.state == "ok"
    assert token.forced == 1

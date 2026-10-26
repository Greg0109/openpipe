"""Unit tests for the cached AWS SSO session checker (``aws_token.py``)."""

import os
from pathlib import Path

import pytest

from openpipe.aws_token import AwsTokenChecker
from openpipe.settings_store import DictSource, SettingsStore


def _settings(tmp_path: Path, **values: object) -> SettingsStore:
    return SettingsStore(DictSource(values), tmp_path / "overrides.json", environ={})


def fake_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, body: str) -> None:
    script = tmp_path / name
    script.write_text(f"#!/bin/sh\n{body}\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")


@pytest.mark.asyncio
async def test_exit_zero_is_ok(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_cli(tmp_path, monkeypatch, "aws", "exit 0")
    checker = AwsTokenChecker(_settings(tmp_path, **{"cloud.aws_profile": "sploro"}))
    assert await checker.state() == "ok"


@pytest.mark.asyncio
async def test_nonzero_exit_is_needs_login(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_cli(tmp_path, monkeypatch, "aws", "echo 'SSO session expired' >&2; exit 255")
    checker = AwsTokenChecker(_settings(tmp_path, **{"cloud.aws_profile": "sploro"}))
    assert await checker.state() == "needs_login"


@pytest.mark.asyncio
async def test_missing_aws_binary_with_a_configured_profile_is_needs_login(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))  # empty dir: no `aws` anywhere on PATH
    checker = AwsTokenChecker(_settings(tmp_path, **{"cloud.aws_profile": "sploro"}))
    assert await checker.state() == "needs_login"


@pytest.mark.asyncio
async def test_missing_aws_binary_with_no_profile_configured_is_unknown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))  # empty dir: no `aws` anywhere on PATH, no profile setting either
    checker = AwsTokenChecker(_settings(tmp_path))
    assert await checker.state() == "unknown"


@pytest.mark.asyncio
async def test_blank_profile_but_a_configured_default_profile_is_checked_for_real(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_cli(
        tmp_path,
        monkeypatch,
        "aws",
        'if [ "$1" = configure ]; then echo default; else exit 0; fi',
    )
    checker = AwsTokenChecker(_settings(tmp_path))
    assert await checker.state() == "ok"


@pytest.mark.asyncio
async def test_result_is_cached_until_force(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    log = tmp_path / "calls.log"
    fake_cli(tmp_path, monkeypatch, "aws", f'echo called >> "{log}"; exit 0')
    checker = AwsTokenChecker(_settings(tmp_path, **{"cloud.aws_profile": "sploro"}), ttl=60)

    assert await checker.state() == "ok"
    assert await checker.state() == "ok"
    assert log.read_text().count("called") == 1  # second call served from cache, no new subprocess

    assert await checker.state(force=True) == "ok"
    assert log.read_text().count("called") == 2


@pytest.mark.asyncio
async def test_cache_expires_after_the_ttl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    log = tmp_path / "calls.log"
    fake_cli(tmp_path, monkeypatch, "aws", f'echo called >> "{log}"; exit 0')
    checker = AwsTokenChecker(_settings(tmp_path, **{"cloud.aws_profile": "sploro"}), ttl=0.0)

    assert await checker.state() == "ok"
    assert await checker.state() == "ok"
    assert log.read_text().count("called") == 2  # ttl of 0 never serves from cache


@pytest.mark.asyncio
async def test_copies_the_mounted_aws_config_before_checking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_cli(tmp_path, monkeypatch, "aws", "exit 0")
    source = tmp_path / "host-aws"
    source.mkdir()
    (source / "config").write_text("[profile sploro]\n")
    home = tmp_path / "home"
    checker = AwsTokenChecker(
        _settings(tmp_path, **{"cloud.aws_profile": "sploro", "cloud.aws_source_dir": str(source)}), home=home
    )
    assert await checker.state() == "ok"
    assert (home / ".aws" / "config").read_text() == "[profile sploro]\n"

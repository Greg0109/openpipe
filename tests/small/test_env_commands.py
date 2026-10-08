"""Unit tests for per-repository environment commands."""

import os
from pathlib import Path

import pytest

from openpipe.env_commands import (
    cloud_environment,
    detect_aws_profile,
    detect_aws_region,
    parse_env_output,
    registry_commands,
    resolve_env_commands,
    sync_aws_config,
)
from openpipe.models import RegistryLogin


def test_parse_env_output_handles_export_quotes_and_noise() -> None:
    text = "export A=1\nB='two words'\n# comment\nnot a var\nC=\"x\"\nD=a=b\n"
    assert parse_env_output(text) == {"A": "1", "B": "two words", "C": "x", "D": "a=b"}


@pytest.mark.asyncio
async def test_resolve_merges_later_commands_and_warns_on_failure() -> None:
    env, warnings = await resolve_env_commands(
        ["echo A=1; echo B=2", "echo B=3", "echo boom >&2; exit 3", "echo nothing"]
    )
    assert env == {"A": "1", "B": "3"}
    assert len(warnings) == 2
    assert "boom" in warnings[0]
    assert "no KEY=value" in warnings[1]


def fake_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, body: str) -> None:
    script = tmp_path / name
    script.write_text(f"#!/bin/sh\n{body}\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")


def codeartifact(**kwargs: object) -> RegistryLogin:
    return RegistryLogin(provider="aws-codeartifact", domain="d", domain_owner="123456789012", **kwargs)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_codeartifact_uses_the_profile_and_exports_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_cli(
        tmp_path,
        monkeypatch,
        "aws",
        'if [ "$1" = codeartifact ]; then echo "tok en $*"; else echo "export AWS_ACCESS_KEY_ID=AKIA-$*"; fi',
    )
    login = codeartifact(variable="TOK", export_credentials=True)
    env, warnings = await resolve_env_commands(registry_commands(login, {"aws_profile": "p", "aws_region": "eu-west-1"}))
    assert warnings == []
    assert env["TOK"].endswith("--profile p --region eu-west-1")
    assert env["AWS_ACCESS_KEY_ID"].endswith("--profile p --region eu-west-1")


@pytest.mark.asyncio
async def test_login_profile_overrides_the_settings_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_cli(tmp_path, monkeypatch, "aws", 'echo "$*"')
    env, _ = await resolve_env_commands(registry_commands(codeartifact(profile="mine"), {"aws_profile": "default"}))
    assert "--profile mine" in env["CODEARTIFACT_TOKEN"]
    assert "default" not in env["CODEARTIFACT_TOKEN"]


@pytest.mark.asyncio
async def test_gcp_and_azure_logins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_cli(tmp_path, monkeypatch, "gcloud", 'echo "gcp $*"')
    fake_cli(tmp_path, monkeypatch, "az", 'echo "az $*"')
    gcp = registry_commands(RegistryLogin(provider="gcp-artifact-registry"), {"gcp_account": "me@x.io"})
    azure = registry_commands(RegistryLogin(provider="azure-artifacts"), {"azure_subscription": "sub"})
    env, warnings = await resolve_env_commands([*gcp, *azure])
    assert warnings == []
    assert env["GCP_ARTIFACT_TOKEN"] == "gcp auth print-access-token --account me@x.io"
    assert env["AZURE_ARTIFACTS_TOKEN"].startswith("az account get-access-token --resource 499b84ac")
    assert env["AZURE_ARTIFACTS_TOKEN"].endswith("--subscription sub")


@pytest.mark.asyncio
async def test_registry_failure_is_a_warning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_cli(tmp_path, monkeypatch, "aws", "echo 'SSO session expired' >&2; exit 255")
    env, warnings = await resolve_env_commands(registry_commands(codeartifact()))
    assert env == {}
    assert "SSO session expired" in warnings[0]


@pytest.mark.asyncio
async def test_cloud_settings_become_the_command_environment() -> None:
    extra = cloud_environment({"aws_profile": "p", "aws_region": "r", "gcp_account": "g", "azure_subscription": "s"})
    env, _ = await resolve_env_commands(["env | grep -E '^(AWS_PROFILE|AWS_REGION|CLOUDSDK_CORE_ACCOUNT)='"], extra)
    assert env == {"AWS_PROFILE": "p", "AWS_REGION": "r", "CLOUDSDK_CORE_ACCOUNT": "g"}


def test_registry_validation() -> None:
    with pytest.raises(ValueError, match="domain"):
        RegistryLogin(provider="aws-codeartifact")
    with pytest.raises(ValueError, match="variable"):
        codeartifact(variable="1 bad")
    assert RegistryLogin(provider="azure-artifacts").variable == "AZURE_ARTIFACTS_TOKEN"


def test_sync_aws_config_copies_config_and_only_newer_sso_cache(tmp_path: Path) -> None:
    source, home = tmp_path / "host", tmp_path / "home"
    (source / "sso" / "cache").mkdir(parents=True)
    (source / "config").write_text("[profile p]\n")
    (source / "sso" / "cache" / "a.json").write_text("host-a")
    (source / "sso" / "cache" / "b.json").write_text("host-b")
    sync_aws_config(source, home)
    assert (home / ".aws" / "config").read_text() == "[profile p]\n"
    assert (home / ".aws" / "sso" / "cache" / "a.json").read_text() == "host-a"

    # the CLI refreshed a.json inside the container (newer); the host re-logged-in b.json (newer)
    os.utime(source / "sso" / "cache" / "a.json", (1, 1))
    (home / ".aws" / "sso" / "cache" / "a.json").write_text("refreshed")
    (home / ".aws" / "sso" / "cache" / "b.json").write_text("stale")
    os.utime(home / ".aws" / "sso" / "cache" / "b.json", (1, 1))
    sync_aws_config(source, home)
    assert (home / ".aws" / "sso" / "cache" / "a.json").read_text() == "refreshed"
    assert (home / ".aws" / "sso" / "cache" / "b.json").read_text() == "host-b"


def test_sync_aws_config_without_sso_cache(tmp_path: Path) -> None:
    (tmp_path / "host").mkdir()
    (tmp_path / "host" / "config").write_text("x")
    sync_aws_config(tmp_path / "host", tmp_path / "home")
    assert (tmp_path / "home" / ".aws" / "config").read_text() == "x"


def test_git_urls_of_one_repository_normalize_alike() -> None:
    from openpipe.api.runs import normalize_git_url

    forms = [
        "https://github.com/Acme/App.git",
        "https://token@github.com/acme/app",
        "git@github.com:acme/app.git",
        "ssh://git@github.com/acme/app.git/",
    ]
    assert {normalize_git_url(form) for form in forms} == {"github.com/acme/app"}
    assert normalize_git_url("https://github.com/acme/other") != "github.com/acme/app"


def test_a_run_by_url_finds_the_registered_repository() -> None:
    from types import SimpleNamespace

    from openpipe.api.runs import repository_for_url

    local = SimpleNamespace(id="local", url=None, path=None)
    remote = SimpleNamespace(id="remote", url="git@github.com:acme/app.git", path=None)
    svc = SimpleNamespace(db=SimpleNamespace(list_repositories=lambda: [local, remote]))
    assert repository_for_url(svc, "https://github.com/acme/app.git") is remote  # type: ignore[arg-type]
    assert repository_for_url(svc, "https://github.com/acme/else.git") is None  # type: ignore[arg-type]


def test_a_local_checkout_matches_by_its_origin_remote(tmp_path) -> None:
    from types import SimpleNamespace

    from openpipe.api.runs import local_origin_url, repository_for_url

    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text(
        '[core]\n\tbare = false\n[remote "origin"]\n\turl = git@github.com:acme/app.git\n\tfetch = +refs/*\n',
        encoding="utf-8",
    )
    assert local_origin_url(str(tmp_path)) == "git@github.com:acme/app.git"
    assert local_origin_url(str(tmp_path / "missing")) is None
    local = SimpleNamespace(id="local", url=None, path=str(tmp_path))
    svc = SimpleNamespace(db=SimpleNamespace(list_repositories=lambda: [local]))
    assert repository_for_url(svc, "https://github.com/acme/app.git") is local  # type: ignore[arg-type]
    assert repository_for_url(svc, "https://github.com/acme/other.git") is None  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_detect_aws_profile_prefers_env_then_default_then_single(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert await detect_aws_profile({"AWS_PROFILE": "from-env", "PATH": ""}) == "from-env"
    fake_cli(tmp_path, monkeypatch, "aws", "printf 'one\\ndefault\\n'")
    assert await detect_aws_profile({"PATH": os.environ["PATH"]}) == ""
    fake_cli(tmp_path, monkeypatch, "aws", "printf 'only\\n'")
    assert await detect_aws_profile({"PATH": os.environ["PATH"]}) == "only"
    fake_cli(tmp_path, monkeypatch, "aws", "printf 'a\\nb\\n'")
    assert await detect_aws_profile({"PATH": os.environ["PATH"]}) == ""


@pytest.mark.asyncio
async def test_detect_aws_region_uses_environment_then_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert await detect_aws_region("p", {"AWS_REGION": "us-east-1"}) == "us-east-1"
    fake_cli(tmp_path, monkeypatch, "aws", 'echo "eu-west-1 $*" | cut -d" " -f1')
    assert await detect_aws_region("p", {"PATH": os.environ["PATH"]}) == "eu-west-1"

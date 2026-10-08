"""Per-repository environment commands: host shell commands whose dotenv output feeds the pipeline environment."""

import logging
import os
import re
import shlex
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path

from openpipe.docker_engine import run_capture
from openpipe.models import RegistryLogin


logger = logging.getLogger(__name__)

COMMAND_TIMEOUT = 60.0
AZURE_DEVOPS_RESOURCE = "499b84ac-1321-427f-aa17-267ca6975798"  # Azure DevOps / Artifacts
_LINE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def parse_env_output(text: str) -> dict[str, str]:
    """Parse ``KEY=value`` / ``export KEY=value`` lines; surrounding quotes are stripped, other lines are ignored."""
    env: dict[str, str] = {}
    for raw in text.splitlines():
        match = _LINE.match(raw.strip())
        if not match:
            continue
        value = match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:  # noqa: PLR2004
            value = value[1:-1]
        env[match.group(1)] = value
    return env


def _aws_flags(login: RegistryLogin, defaults: Mapping[str, str]) -> list[str]:
    flags = []
    if profile := login.profile or defaults.get("aws_profile", ""):
        flags += ["--profile", profile]
    if region := login.region or defaults.get("aws_region", ""):
        flags += ["--region", region]
    return flags


def aws_export_command(defaults: Mapping[str, str]) -> str:
    """Shell command printing the credentials of the ``cloud.aws_*`` profile as dotenv lines."""
    flags = []
    if defaults.get("aws_profile"):
        flags += ["--profile", defaults["aws_profile"]]
    if defaults.get("aws_region"):
        flags += ["--region", defaults["aws_region"]]
    return shlex.join(["aws", "configure", "export-credentials", "--format", "env", *flags])


def _token_command(argv: list[str], variable: str) -> str:
    """Shell that prints ``VARIABLE=<stdout of argv>`` and fails (without printing) when ``argv`` fails."""
    return f'token=$({shlex.join(argv)}) && printf "%s=%s\\n" {shlex.quote(variable)} "$token"'


def registry_commands(login: RegistryLogin, defaults: Mapping[str, str] | None = None) -> list[str]:
    """
    Build the shell commands that print the registry token (and optionally AWS credentials) as dotenv lines.

    ``defaults`` carries the ``cloud.*`` settings (``aws_profile``, ``aws_region``, ``gcp_account``,
    ``azure_subscription``) for what the login leaves blank.
    """
    defaults = defaults or {}
    if login.provider == "aws-codeartifact":
        flags = _aws_flags(login, defaults)
        token = ["aws", "codeartifact", "get-authorization-token", "--domain", login.domain]
        token += ["--domain-owner", login.domain_owner, "--query", "authorizationToken", "--output", "text", *flags]
        commands = [_token_command(token, login.variable)]
        if login.export_credentials:
            commands.insert(0, shlex.join(["aws", "configure", "export-credentials", "--format", "env", *flags]))
        return commands
    if login.provider == "gcp-artifact-registry":
        argv = ["gcloud", "auth", "print-access-token"]
        if account := login.profile or defaults.get("gcp_account", ""):
            argv += ["--account", account]
        return [_token_command(argv, login.variable)]
    argv = ["az", "account", "get-access-token", "--resource", AZURE_DEVOPS_RESOURCE, "--query", "accessToken"]
    argv += ["--output", "tsv"]
    if subscription := login.profile or defaults.get("azure_subscription", ""):
        argv += ["--subscription", subscription]
    return [_token_command(argv, login.variable)]


def cloud_environment(defaults: Mapping[str, str]) -> dict[str, str]:
    """Environment variables derived from the ``cloud.*`` settings, so plain ``aws``/``gcloud``/``az`` just work."""
    env = {}
    if defaults.get("aws_profile"):
        env["AWS_PROFILE"] = defaults["aws_profile"]
    if defaults.get("aws_region"):
        env["AWS_REGION"] = env["AWS_DEFAULT_REGION"] = defaults["aws_region"]
    if defaults.get("gcp_account"):
        env["CLOUDSDK_CORE_ACCOUNT"] = defaults["gcp_account"]
    if defaults.get("azure_subscription"):
        env["AZURE_SUBSCRIPTION_ID"] = defaults["azure_subscription"]
    return env


async def detect_aws_profile(environ: Mapping[str, str] | None = None) -> str:
    """
    Pick the AWS profile to use when none is configured: ``AWS_PROFILE``, else the only profile of the AWS config.

    Blank means "let the AWS CLI's default credential chain decide" (``default`` profile, environment keys, ...).
    """
    environ = os.environ if environ is None else environ
    if profile := environ.get("AWS_PROFILE", "").strip():
        return profile
    code, out, _ = await run_capture(["aws", "configure", "list-profiles"], dict(environ))
    profiles = [line.strip() for line in out.splitlines() if line.strip()] if code == 0 else []
    if "default" in profiles:
        return ""
    return profiles[0] if len(profiles) == 1 else ""


async def detect_aws_region(profile: str, environ: Mapping[str, str] | None = None) -> str:
    """Return the region the AWS CLI has configured for ``profile`` (blank when none)."""
    environ = os.environ if environ is None else environ
    if region := (environ.get("AWS_REGION") or environ.get("AWS_DEFAULT_REGION") or "").strip():
        return region
    argv = ["aws", "configure", "get", "region", *(["--profile", profile] if profile else [])]
    code, out, _ = await run_capture(argv, dict(environ))
    return out.strip() if code == 0 else ""


def sync_aws_config(source: Path, home: Path) -> None:
    """
    Copy ``config`` and the SSO login cache of a read-only ``~/.aws`` mount into ``home/.aws``.

    The AWS CLI refreshes SSO tokens by rewriting its cache, which a read-only mount forbids. Cache files are only
    overwritten when the source is newer, so a fresh ``aws sso login`` on the host wins over an older refreshed copy.
    """
    target = home / ".aws"
    target.mkdir(parents=True, exist_ok=True)
    if (source / "config").is_file():
        shutil.copyfile(source / "config", target / "config")
    cache = source / "sso" / "cache"
    if not cache.is_dir():
        return
    (target / "sso" / "cache").mkdir(parents=True, exist_ok=True)
    for file in cache.glob("*.json"):
        copy = target / "sso" / "cache" / file.name
        if not copy.exists() or copy.stat().st_mtime < file.stat().st_mtime:
            shutil.copyfile(file, copy)


async def resolve_env_commands(
    commands: Sequence[str], extra_env: Mapping[str, str] | None = None
) -> tuple[dict[str, str], list[str]]:
    """
    Run each command with ``sh -c`` and merge the variables it prints (later commands win).

    Returns ``(env, warnings)``. A failing command only yields a warning, so a missing ``aws`` login never blocks a run.
    ``extra_env`` is added to the environment of every command.
    Values are never logged or put in warnings; stderr (not stdout) is quoted, truncated.
    """
    env: dict[str, str] = {}
    warnings: list[str] = []
    for command in commands:
        environment = {**os.environ, **(extra_env or {})}
        code, out, err = await run_capture(["sh", "-c", command], environment, limit=COMMAND_TIMEOUT)
        if code != 0:
            detail = err.strip().splitlines()[-1][:200] if err.strip() else f"exit code {code}"
            warnings.append(f"env command `{command}` failed: {detail}")
            continue
        parsed = parse_env_output(out)
        if not parsed:
            warnings.append(f"env command `{command}` printed no KEY=value lines")
        env.update(parsed)
    logger.info("env_commands_resolved", extra={"commands": len(commands), "variables": len(env)})
    return env, warnings

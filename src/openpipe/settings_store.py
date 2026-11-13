"""
Settings schema plus a JSON overrides file layered on top of Dynaconf.

Precedence (lowest to highest): ``settings.yml`` -> environment (``OPENPIPE_...``) -> UI overrides.
A key set through an environment variable is *locked*: it is reported as such and cannot be patched.
The store never mutates the global Dynaconf object; consumers ask :meth:`SettingsStore.get` at use time.
"""

import json
import logging
import os
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol

from openpipe.errors import ConflictError, ValidationFailedError
from openpipe.models import SettingsField


logger = logging.getLogger(__name__)

ENV_PREFIX = "OPENPIPE"
SECRET_TYPES = frozenset({"password"})


class SettingsSource(Protocol):
    """Read-only configuration source (Dynaconf satisfies this)."""

    def get(self, key: str, default: Any = None) -> Any:
        """Return the value of a dotted ``key``."""
        ...


class DictSource:
    """Dict-backed :class:`SettingsSource` used by tests and the CLI."""

    def __init__(self, values: Mapping[str, Any]) -> None:
        """Store a flat ``{dotted key: value}`` mapping."""
        self._values = dict(values)

    def get(self, key: str, default: Any = None) -> Any:
        """Return the value of ``key`` or ``default``."""
        return self._values.get(key, default)


def _field(
    key: str,
    group: str,
    label: str,
    description: str,
    kind: str,
    **extra: Any,
) -> dict[str, Any]:
    return {"key": key, "group": group, "label": label, "description": description, "type": kind, **extra}


SCHEMA: list[dict[str, Any]] = [
    _field(
        "runner.paused",
        "Runner",
        "Pause OpenPipe",
        "Refuse every new run (API, CLI, retries) and stop the watcher from triggering runs. Runs already in progress "
        "finish. Commits pushed while paused are not run after resuming.",
        "bool",
    ),
    _field(
        "docker.mode",
        "Docker",
        "Engine mode",
        "auto, dind (own dockerd) or socket (mounted host socket).",
        "select",
        options=["auto", "dind", "socket"],
        restart_required=True,
    ),
    _field("docker.host", "Docker", "Docker host", "DOCKER_HOST override, e.g. unix:///var/run/docker.sock.", "string"),
    _field(
        "runner.max_concurrent_runs",
        "Runner",
        "Concurrent runs",
        "How many runs execute in parallel.",
        "int",
        min=1,
        max=16,
        restart_required=True,
    ),
    _field(
        "runner.run_timeout_minutes",
        "Runner",
        "Run timeout",
        "A run is killed after this long.",
        "int",
        min=1,
        max=1440,
        unit="minutes",
    ),
    _field(
        "runner.retries",
        "Runner",
        "Automatic retries",
        "Rerun a run that ended failed or error (flaky job, runner glitch) up to this many times, inside the same "
        "run, so callers waiting on it keep waiting. Cancelled and timed-out runs are never retried. 0 = off.",
        "int",
        min=0,
        max=10,
    ),
    _field(
        "runner.retry_delay_seconds",
        "Runner",
        "Retry delay",
        "Wait before each automatic retry.",
        "int",
        min=0,
        max=3600,
        unit="seconds",
    ),
    _field(
        "runner.keep_runs", "Runner", "Runs to keep", "Older runs and their logs are pruned.", "int", min=1, max=10000
    ),
    _field(
        "runner.act_platform_image", "Runner", "act platform image", "Image used for ubuntu-latest (act -P).", "string"
    ),
    _field(
        "runner.node_for_containers",
        "Runner",
        "Node.js in job containers",
        "Mount a Node.js binary into jobs with a `container:` image so JavaScript actions can run.",
        "bool",
    ),
    _field(
        "runner.node_version", "Runner", "Node.js version", "Node.js release mounted into job containers.", "string"
    ),
    _field(
        "runner.cache_dependencies",
        "Runner",
        "Cache dependency downloads",
        "Keep the pip, poetry, uv, npm and pnpm download caches in docker volumes shared by all jobs and runs, so "
        "jobs do not download the same packages again (act, jobs running as root).",
        "bool",
    ),
    _field(
        "runner.fail_fast",
        "Runner",
        "Fail fast",
        "Cancel the whole run as soon as one job fails, without waiting for the jobs still running. The failed job "
        "keeps its status; unfinished jobs are marked cancelled. Off = every job that can run, runs.",
        "bool",
    ),
    _field(
        "runner.remap_busy_ports",
        "Runner",
        "Remap busy service ports",
        "When a workflow service publishes a host port that is already in use (`ports: - 5432:5432`), publish a free "
        'port instead of failing with "port is already allocated". `localhost:<port>` references in the workflow '
        "are rewritten too (act, GitHub workflows).",
        "bool",
    ),
    _field(
        "runner.parallel_jobs",
        "Runner",
        "Run jobs in parallel",
        "Execute the jobs of one run at the same time (act and gitlab-ci-local). Off = one job at a time, which "
        "avoids clashes on fixed host ports (postgres 5432, redis 6379): all jobs share one Docker daemon.",
        "bool",
    ),
    _field(
        "runner.max_parallel_jobs",
        "Runner",
        "Parallel job limit",
        "Jobs executed at once when parallel jobs are on. 0 = the runner's default (CPU count for act).",
        "int",
        min=0,
        max=64,
    ),
    _field("runner.act_extra_args", "Runner", "act extra arguments", "Additional arguments passed to act.", "list"),
    _field(
        "runner.gitlab_ci_local_extra_args",
        "Runner",
        "gitlab-ci-local extra arguments",
        "Additional arguments passed to gitlab-ci-local.",
        "list",
    ),
    _field(
        "kstack.url",
        "Kstack",
        "kstack URL",
        "Base URL of the kstack daemon. Repositories declaring `kstack: {app: pmo|financial}` get a dev stack before "
        "their jobs (KSTACK_<APP>_URL variables). Empty = off.",
        "string",
    ),
    _field(
        "kstack.endpoints",
        "Kstack",
        "kstack endpoints",
        "kstack daemons tried in order; the first one answering GET /health is used. Empty = `kstack.url` alone.",
        "list",
    ),
    _field(
        "kstack.container_host",
        "Kstack",
        "Container host",
        "Host that replaces localhost and *.localhost in the stack URLs given to jobs, which run in containers "
        "(the original host stays available as KSTACK_<APP>_HOST).",
        "string",
    ),
    _field(
        "kstack.token",
        "Kstack",
        "kstack token",
        "Bearer token, only for a non-loopback kstack (never logged).",
        "password",
    ),
    _field("git.token", "Git", "GitHub token", "Token for private GitHub repositories (never logged).", "password"),
    _field("git.user_name", "Git", "Commit author name", "Used when OpenPipe has to create a git commit.", "string"),
    _field("git.user_email", "Git", "Commit author email", "Used when OpenPipe has to create a git commit.", "string"),
    _field(
        "git.clone_depth",
        "Git",
        "Clone depth",
        "History fetched per branch (0 = full history).",
        "int",
        min=0,
        max=100000,
    ),
    _field(
        "cloud.aws_profile",
        "Cloud",
        "AWS profile",
        "AWS CLI profile (e.g. SSO) for registry logins and env commands; run `aws sso login` on the host.",
        "string",
    ),
    _field("cloud.aws_region", "Cloud", "AWS region", "Default region for AWS logins, e.g. eu-west-1.", "string"),
    _field(
        "cloud.aws_auto_credentials",
        "Cloud",
        "Export AWS credentials automatically",
        "Runs get the host's AWS credentials (`aws configure export-credentials`) and the "
        "`aws-actions/configure-aws-credentials` step is skipped. Automatic: applies when a profile is set or a "
        "workflow uses that action; a blank profile is detected (AWS_PROFILE, the default or only profile).",
        "bool",
    ),
    _field("cloud.gcp_account", "Cloud", "Google Cloud account", "gcloud account (blank = the active one).", "string"),
    _field(
        "cloud.azure_subscription",
        "Cloud",
        "Azure subscription",
        "Subscription id or name for Azure Artifacts (blank = default).",
        "string",
    ),
    _field(
        "cloud.aws_source_dir",
        "Cloud",
        "AWS config mount",
        "Read-only mount of the host's ~/.aws; its config and SSO login are copied into the container before runs.",
        "string",
        restart_required=True,
    ),
    _field(
        "security.api_token",
        "Security",
        "API token",
        "When set, the API and the MCP endpoint require `Authorization: Bearer <token>` (the UI asks for it).",
        "password",
    ),
    _field(
        "security.token_remote_only",
        "Security",
        "Token for remote clients only",
        "Skip the API token for requests from this machine addressed as localhost (loopback peer and Host, no proxy "
        "headers). Do not enable behind a proxy or tailnet forward that lets clients choose the Host header.",
        "bool",
    ),
    _field("watcher.enabled", "Watcher", "Enable watcher", "Poll followed repositories for new commits.", "bool"),
    _field(
        "watcher.interval_seconds",
        "Watcher",
        "Poll interval",
        "How often followed repositories are checked.",
        "int",
        min=10,
        max=86400,
        unit="seconds",
    ),
    _field("paths.data_dir", "Paths", "Data directory", "Root of all persistent data.", "string", readonly=True),
    _field(
        "paths.workspace_dir",
        "Paths",
        "Workspace directory",
        "Git mirrors and per-run checkouts.",
        "string",
        readonly=True,
    ),
    _field(
        "paths.state_dir",
        "Paths",
        "State directory",
        "SQLite database, run logs and overrides.",
        "string",
        readonly=True,
    ),
    _field(
        "paths.max_upload_mb",
        "Paths",
        "Max upload size",
        "Largest unpacked working tree accepted by `POST /api/runs/upload` (0 = unlimited).",
        "int",
        min=0,
        max=100000,
        unit="MB",
    ),
    _field("paths.local_roots", "Paths", "Local roots", "Local repositories must live below one of these.", "list"),
    _field(
        "logging.log_level",
        "Interface",
        "Log level",
        "Verbosity of the server log.",
        "select",
        options=["DEBUG", "INFO", "WARNING", "ERROR"],
        restart_required=True,
    ),
    _field("setup.completed", "Interface", "Setup completed", "Hide the setup wizard.", "bool"),
]
SCHEMA_BY_KEY: dict[str, dict[str, Any]] = {field["key"]: field for field in SCHEMA}


def env_var_name(key: str) -> str:
    """Return the environment variable that sets the dotted ``key``."""
    return f"{ENV_PREFIX}_" + key.upper().replace(".", "__")


def _as_list(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("["):
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, list):
                return [str(item) for item in parsed]
        return [part.strip() for part in text.replace("\n", ",").split(",") if part.strip()]
    if isinstance(raw, list | tuple):
        return [str(item).strip() for item in raw if str(item).strip()]
    message = "expected a list of strings"
    raise ValueError(message)


def _as_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str) and raw.strip().lower() in {"true", "false", "1", "0", "yes", "no"}:
        return raw.strip().lower() in {"true", "1", "yes"}
    message = "expected true or false"
    raise ValueError(message)


def _as_int(field: Mapping[str, Any], raw: Any) -> int:
    if isinstance(raw, bool):
        message = "expected an integer"
        raise TypeError(message)
    try:
        value = int(raw)
    except (TypeError, ValueError) as error:
        message = "expected an integer"
        raise ValueError(message) from error
    if "min" in field and value < field["min"]:
        message = f"must be at least {field['min']}"
        raise ValueError(message)
    if "max" in field and value > field["max"]:
        message = f"must be at most {field['max']}"
        raise ValueError(message)
    return value


def _as_select(field: Mapping[str, Any], raw: Any) -> str:
    value = str(raw)
    if value not in field["options"]:
        message = f"must be one of {', '.join(field['options'])}"
        raise ValueError(message)
    return value


_COERCERS: dict[str, Callable[[Mapping[str, Any], Any], Any]] = {
    "string": lambda _f, raw: "" if raw is None else str(raw).strip(),
    "password": lambda _f, raw: "" if raw is None else str(raw),
    "int": _as_int,
    "bool": lambda _f, raw: _as_bool(raw),
    "select": _as_select,
    "list": lambda _f, raw: _as_list(raw),
}


def coerce(field: Mapping[str, Any], raw: Any) -> Any:
    """Validate ``raw`` against ``field`` and return the normalised value (raises ``ValueError``)."""
    return _COERCERS[field["type"]](field, raw)


class SettingsStore:
    """Effective settings = source defaults, environment, then the persisted UI overrides."""

    def __init__(
        self,
        source: SettingsSource,
        overrides_path: Path,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        """Create a store reading ``source`` and persisting overrides to ``overrides_path``."""
        self._source = source
        self._path = overrides_path
        self._environ = os.environ if environ is None else environ
        self._lock = threading.RLock()

    @property
    def overrides_path(self) -> Path:
        """Location of the JSON overrides file."""
        return self._path

    def is_locked(self, key: str) -> bool:
        """Whether ``key`` is fixed by an environment variable or declared read-only."""
        field = SCHEMA_BY_KEY.get(key, {})
        return bool(field.get("readonly")) or env_var_name(key) in self._environ

    def _load(self) -> dict[str, Any]:
        if not self._path.is_file():
            return {}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            logger.warning("settings_overrides_unreadable", extra={"path": str(self._path)})
            return {}
        return data if isinstance(data, dict) else {}

    def _default(self, key: str) -> Any:
        value = self._source.get(key)
        field = SCHEMA_BY_KEY.get(key)
        if field is None or value is None:
            return value
        try:
            return coerce(field, value) if field["type"] != "password" else str(value)
        except (TypeError, ValueError):
            return value

    def get(self, key: str, default: Any = None) -> Any:
        """Return the effective value of ``key``."""
        with self._lock:
            overrides = self._load()
            if key in overrides and not self.is_locked(key):
                return overrides[key]
        value = self._default(key)
        return default if value is None else value

    def get_str(self, key: str) -> str:
        """Return the effective value of ``key`` as a string."""
        return str(self.get(key, "") or "")

    def get_int(self, key: str) -> int:
        """Return the effective value of ``key`` as an integer."""
        return int(self.get(key, 0) or 0)

    def get_bool(self, key: str) -> bool:
        """Return the effective value of ``key`` as a boolean."""
        return bool(self.get(key, False))

    def get_list(self, key: str) -> list[str]:
        """Return the effective value of ``key`` as a list of strings."""
        return _as_list(self.get(key, []))

    def fields(self) -> list[SettingsField]:
        """Return every schema field with its effective value (secrets masked)."""
        with self._lock:
            overrides = self._load()
        result: list[SettingsField] = []
        for schema in SCHEMA:
            key = schema["key"]
            locked = self.is_locked(key)
            value = overrides[key] if key in overrides and not locked else self._default(key)
            entry = {k: v for k, v in schema.items() if k != "readonly"}
            entry["locked"] = locked
            entry["default"] = self._default(key) if key in overrides else None
            if schema["type"] in SECRET_TYPES:
                entry["is_set"] = bool(value)
                value = ""
                entry["default"] = ""
            elif entry["default"] is None:
                entry["default"] = value
            entry["value"] = value
            result.append(SettingsField(**entry))
        return result

    def patch(self, changes: Mapping[str, Any]) -> list[SettingsField]:
        """
        Validate and persist ``changes`` (flat ``{dotted key: value}``).

        Raises:
            ValidationFailedError: unknown key or invalid value (nothing is saved).
            ConflictError: a key is locked by an environment variable (nothing is saved).
        """
        errors: dict[str, str] = {}
        locked = [key for key in changes if key in SCHEMA_BY_KEY and self.is_locked(key)]
        if locked:
            message = "locked by environment: " + ", ".join(
                f"{key} ({env_var_name(key)})" if not SCHEMA_BY_KEY[key].get("readonly") else f"{key} (read-only)"
                for key in locked
            )
            raise ConflictError(message)
        accepted: dict[str, Any] = {}
        for key, raw in changes.items():
            field = SCHEMA_BY_KEY.get(key)
            if field is None:
                errors[key] = "unknown setting"
                continue
            if field["type"] == "password" and raw == "":
                continue  # blank means "leave unchanged"; null clears
            try:
                accepted[key] = coerce(field, raw)
            except (TypeError, ValueError) as error:
                errors[key] = str(error)
        if errors:
            raise ValidationFailedError("; ".join(f"{key}: {message}" for key, message in errors.items()))
        with self._lock:
            overrides = self._load()
            overrides.update(accepted)
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(overrides, indent=2, sort_keys=True), encoding="utf-8")
            tmp.chmod(0o600)
            tmp.replace(self._path)
        logger.info("settings_overrides_saved", extra={"keys": sorted(accepted)})
        return self.fields()

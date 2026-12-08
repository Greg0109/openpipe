"""Configuration for pytest."""

import inspect
import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openpipe.app import create_app
from openpipe.services import Services, build_services
from openpipe.settings_store import DictSource


FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True, scope="session")
def _quiet_logging_errors() -> None:
    """
    Never print ``--- Logging error ---`` into captured output.

    The application configures a stream handler at import time; by the time a late log record arrives (e.g. from a
    background thread of the in-process server) pytest/CliRunner may have closed that stream, which would pollute the
    output the CLI tests parse as JSON.
    """
    logging.raiseExceptions = False


@pytest.fixture
def fixtures_dir() -> Path:
    """Directory with captured tool output and sample pipelines."""
    return FIXTURES


@pytest.fixture
def settings_values(tmp_path: Path) -> dict[str, object]:
    """Isolated settings: every data directory lives below ``tmp_path``."""
    roots = tmp_path / "projects"
    roots.mkdir()
    return {
        "paths.data_dir": str(tmp_path / "data"),
        "paths.workspace_dir": str(tmp_path / "data" / "workspace"),
        "paths.state_dir": str(tmp_path / "data" / "state"),
        "paths.local_roots": [str(roots)],
        "docker.mode": "auto",
        "docker.host": "",
        "runner.max_concurrent_runs": 2,
        "runner.run_timeout_minutes": 5,
        "runner.retries": 0,
        "runner.retry_delay_seconds": 0,
        "runner.keep_runs": 50,
        "runner.act_platform_image": "alpine:3.20",
        "runner.node_for_containers": True,
        "runner.node_version": "24.11.0",
        "runner.act_extra_args": [],
        "runner.gitlab_ci_local_extra_args": [],
        "git.token": "",
        "git.use_host_credentials": False,  # never pick up the developer's own gh login
        "git.user_name": "OpenPipe",
        "git.user_email": "openpipe@localhost",
        "git.clone_depth": 0,
        "watcher.enabled": False,
        "watcher.interval_seconds": 60,
        "setup.completed": False,
        "logging.log_level": "INFO",
    }


@pytest.fixture
def services(settings_values: dict[str, object]) -> Iterator[Services]:
    """Services wired to a temp directory, without watcher and with the default (real) runners."""
    built = build_services(DictSource(settings_values), environ={})
    yield built
    built.db.close()


@pytest.fixture
def client(services: Services) -> Iterator[TestClient]:
    """API client against an isolated app (runners can be swapped through ``services.runners``)."""
    with TestClient(create_app(services=services, enable_watcher=False)) as test_client:
        yield test_client


@pytest.fixture
def anyio_backend() -> str:
    """Run async tests on asyncio only."""
    return "asyncio"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Run every ``async def`` test through the anyio plugin."""
    for item in items:
        if inspect.iscoroutinefunction(getattr(item, "function", None)):
            item.add_marker(pytest.mark.anyio)

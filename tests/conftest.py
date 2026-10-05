"""Configuration for pytest."""

import inspect
from pathlib import Path

import pytest



FIXTURES = Path(__file__).parent / "fixtures"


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
        "runner.keep_runs": 50,
        "runner.act_platform_image": "alpine:3.20",
        "runner.act_extra_args": [],
        "runner.gitlab_ci_local_extra_args": [],
        "git.token": "",
        "git.user_name": "OpenPipe",
        "git.user_email": "openpipe@localhost",
        "git.clone_depth": 0,
        "watcher.enabled": False,
        "watcher.interval_seconds": 60,
        "setup.completed": False,
        "logging.log_level": "INFO",
    }


@pytest.fixture
def anyio_backend() -> str:
    """Run async tests on asyncio only."""
    return "asyncio"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Run every ``async def`` test through the anyio plugin."""
    for item in items:
        if inspect.iscoroutinefunction(getattr(item, "function", None)):
            item.add_marker(pytest.mark.anyio)

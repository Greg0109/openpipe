"""Service container: wires settings, persistence, sources, runners, run manager and watcher."""

import logging
import shutil
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from openpipe.db import Database
from openpipe.logs import LogStore
from openpipe.models import PipelineDefinition, Provider, Repository, RunSource
from openpipe.pipelines import load_definition
from openpipe.run_manager import RunManager
from openpipe.runners.act import ActRunner
from openpipe.runners.base import Runner
from openpipe.runners.gitlab_ci_local import GitlabCiLocalRunner
from openpipe.settings_store import SettingsSource, SettingsStore
from openpipe.sources import SourceManager
from openpipe.watcher import Watcher


logger = logging.getLogger(__name__)


@dataclass
class Services:
    """Everything the API, CLI and background tasks share."""

    settings: SettingsStore
    db: Database
    logs: LogStore
    sources: SourceManager
    runners: dict[Provider, Runner]
    run_manager: RunManager
    watcher: Watcher
    workspace_dir: Path
    state_dir: Path

    async def detect(
        self, source: RunSource, repo: Repository | None = None, provider: Provider | None = None
    ) -> PipelineDefinition:
        """Check ``source`` out into a temporary directory, parse its pipeline and clean up."""
        checkout = await self.sources.prepare(f"detect-{uuid.uuid4().hex}", source, repo)
        try:
            return await load_definition(checkout.path, provider)
        finally:
            await checkout.cleanup()

    def close(self) -> None:
        """Release resources (database)."""
        self.db.close()


def build_services(
    source: SettingsSource,
    environ: Mapping[str, str] | None = None,
    env_name: str = "default",
    runners: dict[Provider, Runner] | None = None,
) -> Services:
    """Create the services from a settings ``source`` (Dynaconf or a test double)."""
    state_dir = Path(str(source.get("paths.state_dir"))).expanduser().resolve()
    workspace_dir = Path(str(source.get("paths.workspace_dir"))).expanduser().resolve()
    state_dir.mkdir(parents=True, exist_ok=True)
    workspace_dir.mkdir(parents=True, exist_ok=True)
    settings = SettingsStore(source, state_dir / f"settings-overrides-{env_name}.json", environ)
    db = Database(state_dir / "openpipe.db")
    logs = LogStore(state_dir / "runs")
    sources = SourceManager(settings, workspace_dir)
    active: dict[Provider, Runner] = (
        runners if runners is not None else {"github": ActRunner(), "gitlab": GitlabCiLocalRunner()}
    )
    manager = RunManager(db, logs, sources, active, settings, scratch_dir=state_dir / "tmp")
    watcher = Watcher(db, sources, manager)
    return Services(settings, db, logs, sources, active, manager, watcher, workspace_dir, state_dir)


def prune_stale_worktrees(workspace_dir: Path) -> None:
    """Remove git worktree metadata of checkouts that vanished (best effort, startup only)."""
    git = shutil.which("git")
    repos = workspace_dir / "repos"
    if git is None or not repos.is_dir():
        return
    import subprocess  # noqa: PLC0415

    for mirror in repos.iterdir():
        if (mirror / "HEAD").exists():
            subprocess.run([git, "worktree", "prune"], cwd=mirror, check=False, capture_output=True)  # noqa: S603

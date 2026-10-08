"""Pausing OpenPipe refuses new runs and silences the watcher."""

from pathlib import Path

from fastapi.testclient import TestClient

from openpipe.models import Repository
from openpipe.services import Services
from tests.fakes import FakeRunner
from tests.git_helpers import commit, make_repo
from tests.medium.test_sources_git import WORKFLOW


def test_paused_refuses_runs_and_shows_in_system(client: TestClient, tmp_path: Path) -> None:
    assert client.get("/api/system").json()["paused"] is False
    assert client.patch("/api/settings", json={"runner.paused": True}).status_code == 200
    assert client.get("/api/system").json()["paused"] is True
    response = client.post("/api/runs", json={"path": str(tmp_path)})
    assert response.status_code == 409
    assert "paused" in response.json()["detail"]
    client.patch("/api/settings", json={"runner.paused": False})
    assert client.get("/api/system").json()["paused"] is False


async def test_watcher_skips_while_paused_and_does_not_replay(services: Services, tmp_path: Path) -> None:
    origin = make_repo(tmp_path / "origin", WORKFLOW)
    services.runners["github"] = FakeRunner("github")
    await services.run_manager.start()
    services.db.save_repository(Repository(id="o", name="o", kind="git", url=str(origin), branches=["main"]))
    await services.watcher.poll_once()
    services.settings.patch({"runner.paused": True})
    commit(origin, "while-paused.txt")
    assert await services.watcher.poll_once() == 0
    services.settings.patch({"runner.paused": False})
    assert await services.watcher.poll_once() == 0  # the paused commit is not replayed
    assert services.db.all_runs() == []
    await services.run_manager.stop()

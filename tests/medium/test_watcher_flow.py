"""Watcher end to end with real git repositories and the fake runner."""

import asyncio
from pathlib import Path

import pytest

from openpipe.models import Repository
from openpipe.services import Services
from tests.fakes import FakeRunner
from tests.git_helpers import commit, make_repo
from tests.medium.test_sources_git import WORKFLOW


@pytest.fixture
def origin(tmp_path: Path) -> Path:
    return make_repo(tmp_path / "origin", WORKFLOW)


async def _wait_runs(services: Services, count: int) -> list:
    for _ in range(200):
        runs = services.db.all_runs()
        if len(runs) >= count and all(r.status in {"success", "failed", "error", "cancelled"} for r in runs):
            return runs
        await asyncio.sleep(0.05)
    message = "runs did not finish"
    raise AssertionError(message)


async def test_watcher_triggers_only_on_new_commits(services: Services, origin: Path) -> None:
    services.runners["github"] = FakeRunner("github")
    await services.run_manager.start()
    repo = Repository(id="o", name="o", kind="git", url=str(origin), branches=["main"])
    services.db.save_repository(repo)
    assert await services.watcher.poll_once() == 0  # first sight: only recorded
    stored = services.db.get_repository("o")
    assert stored is not None
    assert stored.heads["main"]
    assert stored.last_checked_at
    assert await services.watcher.poll_once() == 0  # nothing new
    commit(origin, "new.txt")
    assert await services.watcher.poll_once() == 1
    runs = await _wait_runs(services, 1)
    assert runs[0].trigger == "watcher"
    assert runs[0].source.ref == "main"
    assert runs[0].status == "success"
    await services.run_manager.stop()


async def test_commit_mode_filters_by_author(services: Services, origin: Path) -> None:
    services.runners["github"] = FakeRunner("github")
    await services.run_manager.start()
    repo = Repository(
        id="o", name="o", kind="git", url=str(origin), branches=["*"], follow_mode="commits", follow_authors=["me@x.io"]
    )
    services.db.save_repository(repo)
    await services.watcher.poll_once()
    commit(origin, "a.txt", author="Other <other@x.io>")
    assert await services.watcher.poll_once() == 0
    commit(origin, "b.txt", author="Me <me@x.io>")
    assert await services.watcher.poll_once() == 1
    await _wait_runs(services, 1)
    await services.run_manager.stop()


async def test_watcher_survives_broken_and_disabled_repositories(services: Services, tmp_path: Path) -> None:
    await services.run_manager.start()
    services.db.save_repository(Repository(id="bad", name="bad", kind="git", url=str(tmp_path / "missing")))
    services.db.save_repository(Repository(id="off", name="off", kind="git", url="x", auto_run=False))
    services.db.save_repository(Repository(id="empty", name="empty", kind="local"))
    assert await services.watcher.poll_once() == 0
    bad = services.db.get_repository("bad")
    assert bad is not None
    assert bad.last_checked_at
    await services.run_manager.stop()


async def test_run_forever_polls_until_cancelled(services: Services) -> None:
    calls: list[int] = []

    async def fake_poll() -> int:
        calls.append(1)
        return 0

    services.watcher.poll_once = fake_poll  # type: ignore[method-assign]
    task = asyncio.create_task(services.watcher.run_forever(lambda: True, lambda: 0.0))
    await asyncio.sleep(1.3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert calls

    async def broken() -> int:
        message = "x"
        raise RuntimeError(message)

    services.watcher.poll_once = broken  # type: ignore[method-assign]
    task = asyncio.create_task(services.watcher.run_forever(lambda: True, lambda: 0.0))
    await asyncio.sleep(0.2)
    assert not task.done()  # a failing cycle does not stop the loop
    task.cancel()
    idle = asyncio.create_task(services.watcher.run_forever(lambda: False, lambda: 0.0))
    await asyncio.sleep(0.1)
    idle.cancel()

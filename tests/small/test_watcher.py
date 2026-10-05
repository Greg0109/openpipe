"""Watcher decision logic (pure) and one polling cycle with fakes."""

import pytest

from openpipe.models import CommitInfo
from openpipe.watcher import Candidate, commits_match, plan, select_branches


def _commit(email: str = "a@x.io", author: str = "Ada") -> CommitInfo:
    return CommitInfo(sha="s", short_sha="s", message="m", author=author, email=email, date="d")


def test_select_branches_supports_globs_and_star() -> None:
    remote = {"main": "1", "dev": "2", "feat/x": "3"}
    assert select_branches(["*"], remote) == remote
    assert select_branches(["main"], remote) == {"main": "1"}
    assert select_branches(["feat/*", "dev"], remote) == {"dev": "2", "feat/x": "3"}
    assert select_branches(["nope"], remote) == {}


def test_first_sight_only_records_heads() -> None:
    candidates, heads = plan({}, {"main": "1"})
    assert candidates == []
    assert heads == {"main": "1"}


def test_new_sha_triggers_and_deleted_branches_are_forgotten() -> None:
    candidates, heads = plan({"main": "1", "gone": "9", "same": "5"}, {"main": "2", "same": "5", "new": "7"})
    assert candidates == [Candidate("main", "2", "1")]
    assert heads == {"main": "2", "same": "5", "new": "7"}


@pytest.mark.parametrize(
    ("authors", "expected"),
    [(["A@X.io"], True), (["ada"], True), (["bob@x.io"], False), ([], False), ([" "], False)],
)
def test_commits_match_by_email_or_name(authors: list[str], expected: bool) -> None:
    assert commits_match([_commit()], authors) is expected

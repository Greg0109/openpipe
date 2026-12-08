"""Unit tests for reusing the host's GitHub login (``host_credentials.py``)."""

from pathlib import Path

from openpipe.host_credentials import FOUND_TTL, MISSING_TTL, HostGithubToken
from openpipe.settings_store import DictSource, SettingsStore


def _settings(tmp_path: Path, **values: object) -> SettingsStore:
    base = {"git.token": "", "git.use_host_credentials": True}
    return SettingsStore(DictSource({**base, **values}), tmp_path / "overrides.json", environ={})


class FakeHost:
    """Answers for ``gh auth token`` and ``git credential fill``; records every call."""

    def __init__(self, gh: tuple[int, bytes] = (1, b""), git: tuple[int, bytes] = (1, b"")) -> None:
        self.answers = {"gh": gh, "git": git}
        self.calls: list[tuple[list[str], bytes | None, dict[str, str]]] = []

    async def __call__(self, argv: list[str], stdin: bytes | None, env: dict[str, str]) -> tuple[int, bytes]:
        self.calls.append((argv, stdin, env))
        return self.answers[argv[0]]


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def test_configured_token_wins_without_touching_the_host(tmp_path: Path) -> None:
    host = FakeHost(gh=(0, b"gho_host\n"))
    resolver = HostGithubToken(_settings(tmp_path, **{"git.token": "ghp_set"}), environ={}, run=host)
    assert await resolver.token() == "ghp_set"
    assert resolver.source == "git.token"
    assert host.calls == []


async def test_disabled_returns_nothing(tmp_path: Path) -> None:
    host = FakeHost(gh=(0, b"gho_host\n"))
    resolver = HostGithubToken(_settings(tmp_path, **{"git.use_host_credentials": False}), environ={"GH_TOKEN": "x"}, run=host)
    assert await resolver.token() == ""
    assert host.calls == []


async def test_environment_variables_come_first(tmp_path: Path) -> None:
    host = FakeHost(gh=(0, b"gho_host\n"))
    resolver = HostGithubToken(_settings(tmp_path), environ={"GITHUB_TOKEN": " env_tok "}, run=host)
    assert await resolver.token() == "env_tok"
    assert resolver.source == "GITHUB_TOKEN"
    assert host.calls == []


async def test_gh_cli_login_is_used_and_never_prompts(tmp_path: Path) -> None:
    host = FakeHost(gh=(0, b"gho_host\n"))
    resolver = HostGithubToken(_settings(tmp_path), environ={"GIT_ASKPASS": "/bin/askpass", "HOME": "/home/u"}, run=host)
    assert await resolver.token() == "gho_host"
    assert resolver.source == "gh"
    argv, _, env = host.calls[0]
    assert argv == ["gh", "auth", "token", "--hostname", "github.com"]
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GH_PROMPT_DISABLED"] == "1"
    assert "GIT_ASKPASS" not in env
    assert env["HOME"] == "/home/u"


async def test_git_credential_helper_is_the_fallback(tmp_path: Path) -> None:
    host = FakeHost(git=(0, b"protocol=https\nhost=github.com\nusername=me\npassword=gho_helper\n"))
    resolver = HostGithubToken(_settings(tmp_path), environ={}, run=host)
    assert await resolver.token() == "gho_helper"
    assert resolver.source == "git credential"
    argv, stdin, _ = host.calls[1]
    assert argv == ["git", "credential", "fill"]
    assert stdin == b"protocol=https\nhost=github.com\n\n"


async def test_nothing_found_is_cached_briefly(tmp_path: Path) -> None:
    host, clock = FakeHost(), Clock()
    resolver = HostGithubToken(_settings(tmp_path), environ={}, run=host, clock=clock)
    assert await resolver.token() == ""
    assert await resolver.token() == ""
    assert len(host.calls) == 2  # gh + git once
    host.answers["gh"] = (0, b"gho_later\n")
    clock.now += MISSING_TTL + 1
    assert await resolver.token() == "gho_later"


async def test_found_token_is_cached_until_forgotten(tmp_path: Path) -> None:
    host, clock = FakeHost(gh=(0, b"one\n")), Clock()
    resolver = HostGithubToken(_settings(tmp_path), environ={}, run=host, clock=clock)
    assert await resolver.token() == "one"
    host.answers["gh"] = (0, b"two\n")
    clock.now += FOUND_TTL - 1
    assert await resolver.token() == "one"
    resolver.forget()
    assert await resolver.token() == "two"


async def test_real_exec_reports_a_missing_binary() -> None:
    from openpipe.host_credentials import _exec  # noqa: PLC0415

    assert await _exec(["openpipe-no-such-binary"], None, {}) == (127, b"")
    assert await _exec(["sh", "-c", "cat; exit 3"], b"hi", {"PATH": "/usr/bin:/bin:/run/current-system/sw/bin"}) == (
        3,
        b"hi",
    )

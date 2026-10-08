"""CLI against an in-process server (typer CliRunner + TestClient)."""

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from openpipe import cli
from tests.fakes import FakeRunner
from tests.medium.conftest import GITHUB_WORKFLOW


runner = CliRunner()


@pytest.fixture
def project(projects: Path) -> Path:
    root = projects / "demo"
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yml").write_text(GITHUB_WORKFLOW)
    return root


@pytest.fixture(autouse=True)
def wired(client: TestClient, services, monkeypatch: pytest.MonkeyPatch) -> dict[str, FakeRunner]:
    fakes = {"github": FakeRunner("github"), "gitlab": FakeRunner("gitlab")}
    services.runners.update(fakes)
    monkeypatch.setattr(cli, "make_api", lambda _url: cli.Api(client))
    return fakes


def invoke(*args: str) -> tuple[int, str]:
    result = runner.invoke(cli.app, list(args))
    return result.exit_code, result.output


def test_run_follows_logs_and_exits_zero(project: Path) -> None:
    code, output = invoke("run", str(project))
    assert code == 0, output
    assert "hello from ci.yml/build" in output
    assert "success" in output


@pytest.mark.parametrize(("outcome", "code"), [("failed", 1), ("error", 2)])
def test_run_exit_codes(project: Path, wired: dict[str, FakeRunner], outcome: str, code: int) -> None:
    wired["github"].outcome = outcome
    assert invoke("run", str(project))[0] == code


def test_run_no_follow_and_listing(project: Path) -> None:
    code, output = invoke("run", str(project), "--no-follow")
    assert code == 0
    assert "queued" in output
    run_id = output.split()[1]
    for _ in range(100):
        _, listing = invoke("runs", "list", "--json")
        if json.loads(listing)["items"][0]["status"] == "success":
            break
        time.sleep(0.05)
    items = json.loads(listing)["items"]
    assert items[0]["id"].startswith(run_id)
    code, table = invoke("runs", "list")
    assert code == 0
    assert "success" in table
    assert invoke("runs", "show", items[0]["id"])[0] == 0
    assert json.loads(invoke("runs", "show", items[0]["id"], "--json")[1])["id"] == items[0]["id"]
    code, logs = invoke("runs", "logs", items[0]["id"])
    assert "hello from" in logs
    assert "hello from" in invoke("runs", "logs", items[0]["id"], "--follow")[1]
    assert invoke("runs", "retry", items[0]["id"])[0] == 0
    assert invoke("runs", "cancel", items[0]["id"])[0] == 1  # already finished -> 409


def test_unknown_run_and_unreachable_server(monkeypatch: pytest.MonkeyPatch) -> None:
    code, output = invoke("runs", "show", "nope")
    assert code == 1
    assert "not found" in output


def test_repos_lifecycle(project: Path) -> None:
    code, output = invoke(
        "repos",
        "add",
        "https://github.com/acme/widgets.git",
        "-b",
        "main",
        "-b",
        "dev",
        "--follow-commits",
        "--author",
        "me@x.io",
        "--no-auto-run",
    )
    assert code == 0, output
    assert "acme-widgets" in output
    assert invoke("repos", "add", str(project))[0] == 0
    code, table = invoke("repos", "list")
    assert "acme-widgets" in table
    assert "commits" in table
    assert json.loads(invoke("repos", "list", "--json")[1])
    assert invoke("repos", "add", "/nonexistent")[0] == 1
    assert invoke("repos", "remove", "acme-widgets")[0] == 0
    assert invoke("repos", "remove", "acme-widgets")[0] == 1


def test_settings_and_system() -> None:
    assert invoke("settings", "set", "runner.keep_runs", "30")[0] == 0
    assert invoke("settings", "get", "runner.keep_runs")[1].strip() == "30"
    assert "runner.keep_runs" in invoke("settings", "get")[1]
    assert invoke("settings", "get", "nope")[0] == 1
    assert invoke("settings", "set", "runner.keep_runs", "0")[0] == 1
    assert invoke("settings", "set", "git.token", "tok")[0] == 0
    assert invoke("settings", "get", "git.token")[1].strip() == "<set>"
    code, output = invoke("system")
    assert code == 0
    assert "docker" in output


def test_detect_remote(project: Path) -> None:
    code, output = invoke("detect", str(project))
    assert code == 0, output
    assert "ci.yml/build" in output
    assert json.loads(invoke("detect", str(project), "--json")[1])["provider"] == "github"
    assert invoke("detect", "unknown-repo-id")[0] == 1


def test_helpers() -> None:
    assert cli.parse_value("5") == 5
    assert cli.parse_value("abc") == "abc"
    assert cli.classify("https://github.com/a/b") == {"url": "https://github.com/a/b"}
    assert cli.classify("some-id") == {"repository_id": "some-id"}
    events = list(cli.parse_sse(iter([": hi", "event: log", 'data: {"a": 1}', "", "data: {}", ""])))
    assert events == [("log", {"a": 1}), ("message", {})]


NAMED_STEPS = """name: CI
on: push
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - name: Install
        run: echo install
      - name: Unit tests
        run: pytest
      - name: Coverage
        run: echo coverage
"""


def test_run_can_skip_and_replace_steps_of_a_job(projects: Path) -> None:
    root = projects / "named"
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yml").write_text(NAMED_STEPS)

    code, output = invoke(
        "run", str(root), "--job", "test", "--skip-step", "Coverage", "--step-command", "Unit tests=pytest tests/small/test_x.py"
    )

    assert code == 0, output
    flat = " ".join(output.split())  # the terminal wraps long lines
    assert "Step plan for test: skipping Coverage; Unit tests -> pytest tests/small/test_x.py" in flat


def test_step_options_need_a_job_and_a_well_formed_command(project: Path) -> None:
    assert invoke("run", str(project), "--skip-step", "Coverage")[0] == 1
    assert invoke("run", str(project), "--job", "test", "--step-command", "no equals sign")[0] == 1

"""Upload runs, API token and the MCP endpoint."""

import io
import json
import os
import subprocess
import tarfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from openpipe import cli
from openpipe.services import Services
from tests.fakes import FakeRunner
from tests.medium.conftest import GITHUB_WORKFLOW, wait_for_run


MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def archive_of(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, text in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(text.encode())
            archive.addfile(info, io.BytesIO(text.encode()))
    return buffer.getvalue()


WORKFLOW_FILES = {".github/workflows/ci.yml": GITHUB_WORKFLOW, "README.md": "hi"}


@pytest.fixture(autouse=True)
def fakes(fake_runners: dict[str, FakeRunner]) -> dict[str, FakeRunner]:
    return fake_runners


@pytest.fixture(autouse=True)
def _localhost(client: TestClient) -> None:
    """/mcp only accepts localhost and ``security.allowed_hosts`` in the Host header."""
    client.base_url = "http://localhost"  # type: ignore[assignment]


def post_upload(client: TestClient, files: dict[str, str] = WORKFLOW_FILES, **form: str) -> Any:
    return client.post("/api/runs/upload", files={"archive": ("t.tar.gz", archive_of(files), "application/gzip")}, data=form)


def test_upload_run_executes_the_uploaded_files(client: TestClient, services: Services, fakes: dict) -> None:
    response = post_upload(client, label="my-project")
    assert response.status_code == 202, response.text
    run = response.json()
    assert run["source"]["label"] == "my-project"
    assert run["source"]["path"] is None
    assert wait_for_run(client, run["id"])["status"] == "success"
    # the run checkout is gone but the upload stays for a retry
    assert services.sources.uploads.path(run["source"]["upload"]).is_dir()
    retried = client.post(f"/api/runs/{run['id']}/retry")
    assert wait_for_run(client, retried.json()["id"])["status"] == "success"


def test_deleting_the_last_run_removes_the_upload(client: TestClient, services: Services) -> None:
    first = post_upload(client).json()
    wait_for_run(client, first["id"])
    second = client.post(f"/api/runs/{first['id']}/retry").json()
    wait_for_run(client, second["id"])
    upload = first["source"]["upload"]

    assert client.delete(f"/api/runs/{first['id']}").status_code == 204
    assert services.sources.uploads.path(upload).is_dir()  # the retry still needs it
    assert client.delete(f"/api/runs/{second['id']}").status_code == 204
    assert not (services.sources.uploads._root / upload).exists()  # noqa: SLF001


def test_upload_without_pipeline_is_rejected_and_cleaned(client: TestClient, services: Services) -> None:
    response = post_upload(client, {"README.md": "no pipeline"})
    assert response.status_code == 422
    assert "no pipeline found" in response.json()["detail"]
    assert not list((services.workspace_dir / "uploads").iterdir())


def test_upload_rejects_unsafe_archive_and_oversize(client: TestClient, services: Services) -> None:
    assert post_upload(client, {"../evil": "x"}).status_code == 422
    services.settings.patch({"paths.max_upload_mb": 1})
    assert post_upload(client, {"big.bin": "x" * (2 * 1024 * 1024), **WORKFLOW_FILES}).status_code == 422


def test_upload_uses_registered_repository_of_origin(client: TestClient) -> None:
    repo = client.post("/api/repositories", json={"url": "https://github.com/acme/app.git", "kind": "git"}).json()
    run = post_upload(client, origin="git@github.com:acme/app.git").json()
    assert run["repository_id"] == repo["id"]


def test_cli_upload_flag(client: TestClient, projects: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "make_api", lambda _url: cli.Api(client))
    project = projects / "demo"
    (project / ".github" / "workflows").mkdir(parents=True)
    (project / ".github" / "workflows" / "ci.yml").write_text(GITHUB_WORKFLOW)

    result = CliRunner().invoke(cli.app, ["run", str(project), "--upload"])

    assert result.exit_code == 0, result.output
    assert "uploading demo" in result.output
    assert client.get("/api/runs").json()["items"][0]["source"]["upload"]


def test_cli_uploads_automatically_when_server_cannot_see_the_path(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "make_api", lambda _url: cli.Api(client))
    outside = tmp_path / "elsewhere"  # not below local_roots
    (outside / ".github" / "workflows").mkdir(parents=True)
    (outside / ".github" / "workflows" / "ci.yml").write_text(GITHUB_WORKFLOW)

    result = CliRunner().invoke(cli.app, ["run", str(outside), "--no-follow"])

    assert result.exit_code == 0, result.output
    assert client.get("/api/runs").json()["items"][0]["source"]["label"] == "elsewhere"


def test_cli_upload_refuses_ref(client: TestClient, projects: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "make_api", lambda _url: cli.Api(client))
    (projects / "demo").mkdir()
    result = CliRunner().invoke(cli.app, ["run", str(projects / "demo"), "--upload", "--ref", "main"])
    assert result.exit_code == 1
    assert "--ref" in result.output


# API token ----------------------------------------------------------------------------------------------------------


def test_api_token_protects_api_and_mcp_but_not_alive(client: TestClient, services: Services) -> None:
    assert client.get("/api/runs").status_code == 200  # open by default
    services.settings.patch({"security.api_token": "s3cret"})

    assert client.get("/alive").status_code == 204
    denied = client.get("/api/runs")
    assert denied.status_code == 401
    assert denied.headers["www-authenticate"] == "Bearer"
    assert client.get("/api/runs", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/api/runs", headers={"Authorization": "Bearer s3cret"}).status_code == 200
    assert client.get("/api/runs", headers={"X-OpenPipe-Token": "s3cret"}).status_code == 200
    assert client.get("/api/runs?token=s3cret").status_code == 401  # query token only for event streams
    assert client.post("/mcp", headers=MCP_HEADERS, json={}).status_code == 401


def test_token_can_be_skipped_for_localhost_only(client: TestClient, services: Services) -> None:
    services.settings.patch({"security.api_token": "s3cret", "security.token_remote_only": True})
    local = {"Host": "localhost:8000"}
    assert client.get("/api/runs", headers=local).status_code == 401  # peer "testclient" is not loopback
    from openpipe.app import is_local  # noqa: PLC0415

    class Fake:
        def __init__(self, host: str, peer: str = "127.0.0.1", **extra: str) -> None:
            self.client = type("C", (), {"host": peer})()
            self.headers = {"host": host, **extra}

    assert is_local(Fake("localhost:1234"))  # type: ignore[arg-type]
    assert is_local(Fake("127.0.0.1"))  # type: ignore[arg-type]
    assert is_local(Fake("[::1]:1234", peer="::1"))  # type: ignore[arg-type]
    assert not is_local(Fake("gnixosw-1.ts.net:1234"))  # type: ignore[arg-type]  # tailnet forward: loopback peer
    assert not is_local(Fake("localhost", peer="100.1.2.3"))  # type: ignore[arg-type]
    assert not is_local(Fake("localhost", **{"x-forwarded-for": "1.2.3.4"}))  # type: ignore[arg-type]


def test_query_token_is_accepted_for_event_streams(client: TestClient, services: Services) -> None:
    services.settings.patch({"security.api_token": "s3cret"})
    assert client.get("/api/runs/nope/events").status_code == 401
    # authorised: reaches the handler (404 for an unknown run, not 401)
    assert client.get("/api/runs/nope/events?token=s3cret").status_code == 404


# MCP ----------------------------------------------------------------------------------------------------------------


def rpc(client: TestClient, method: str, params: dict[str, Any] | None = None, headers: dict | None = None) -> Any:
    response = client.post(
        "/mcp",
        headers={**MCP_HEADERS, **(headers or {})},
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
    )
    assert response.status_code == 200, response.text
    return response.json()["result"]


def call_tool(client: TestClient, name: str, arguments: dict[str, Any], headers: dict | None = None) -> Any:
    return rpc(client, "tools/call", {"name": name, "arguments": arguments}, headers)


def test_mcp_lists_tools(client: TestClient) -> None:
    tools = {tool["name"] for tool in rpc(client, "tools/list")["tools"]}
    assert {"run_pipeline", "get_run", "get_run_logs", "list_runs", "cancel_run", "retry_run", "detect_pipeline"} <= tools


def test_mcp_run_pipeline_and_wait(client: TestClient, projects: Path) -> None:
    project = projects / "demo"
    (project / ".github" / "workflows").mkdir(parents=True)
    (project / ".github" / "workflows" / "ci.yml").write_text(GITHUB_WORKFLOW)

    result = call_tool(client, "run_pipeline", {"path": str(project), "wait_seconds": 20})

    assert result["isError"] is False
    run = result["structuredContent"]
    assert run["status"] == "success"
    assert any("hello from" in line for line in run["log_tail"])
    listed = call_tool(client, "list_runs", {})["structuredContent"]["result"]
    assert listed[0]["id"] == run["id"]
    logs = call_tool(client, "get_run_logs", {"run_id": run["id"], "lines": 2})["structuredContent"]
    assert len(logs["lines"]) == 2


def test_mcp_reports_api_errors_as_tool_errors(client: TestClient) -> None:
    result = call_tool(client, "get_run", {"run_id": "missing"})
    assert result["isError"] is True
    assert "run not found" in json.dumps(result["content"])
    both = call_tool(client, "run_pipeline", {"path": "/x", "url": "https://github.com/a/b"})
    assert both["isError"] is True


def test_mcp_works_with_token(client: TestClient, services: Services) -> None:
    services.settings.patch({"security.api_token": "s3cret"})
    headers = {"Authorization": "Bearer s3cret"}
    result = call_tool(client, "list_repositories", {}, headers)  # the tool calls /api with the same token
    assert result["isError"] is False


def test_mcp_rejects_unknown_host(client: TestClient) -> None:
    response = client.post("/mcp", headers={**MCP_HEADERS, "Host": "evil.example"}, json={})
    assert response.status_code == 421


# retry of single jobs -----------------------------------------------------------------------------------------------


def test_retry_only_some_jobs(client: TestClient, fakes: dict[str, FakeRunner]) -> None:
    first = post_upload(client).json()
    wait_for_run(client, first["id"])

    one = client.post(f"/api/runs/{first['id']}/retry", json={"jobs": ["build"]})
    assert one.status_code == 202, one.text
    assert one.json()["job"] == "ci.yml/build"
    finished = wait_for_run(client, one.json()["id"])
    assert [job["id"] for job in finished["jobs"] if job["status"] != "pending"] == ["ci.yml/build"]

    both = client.post(f"/api/runs/{first['id']}/retry", json={"jobs": ["ci.yml/build", "test"]}).json()
    assert both["job"] is None
    assert both["selected_jobs"] == ["ci.yml/build", "ci.yml/test"]
    wait_for_run(client, both["id"])


def test_retry_failed_only_and_validation(client: TestClient, fakes: dict[str, FakeRunner]) -> None:
    fakes["github"].outcome = "failed"
    failed = post_upload(client).json()
    assert wait_for_run(client, failed["id"])["status"] == "failed"

    again = client.post(f"/api/runs/{failed['id']}/retry", json={"failed_only": True})
    assert again.status_code == 202
    assert again.json()["job"] == "ci.yml/build"  # the only failed job
    assert client.post(f"/api/runs/{failed['id']}/retry", json={"jobs": ["nope"]}).status_code == 422

    fakes["github"].outcome = "success"
    ok = post_upload(client).json()
    wait_for_run(client, ok["id"])
    nothing = client.post(f"/api/runs/{ok['id']}/retry", json={"failed_only": True})
    assert nothing.status_code == 422
    assert "no failed" in nothing.json()["detail"]
    assert client.post(f"/api/runs/{ok['id']}/retry").status_code == 202  # no body: whole run


def test_cli_and_mcp_retry_jobs(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "make_api", lambda _url: cli.Api(client))
    first = post_upload(client).json()
    wait_for_run(client, first["id"])

    result = CliRunner().invoke(cli.app, ["runs", "retry", first["id"], "--job", "test"])
    assert result.exit_code == 0, result.output
    assert client.get("/api/runs").json()["items"][0]["job"] == "ci.yml/test"

    tool = call_tool(client, "retry_run", {"run_id": first["id"], "jobs": ["build"]})
    assert tool["isError"] is False
    assert tool["structuredContent"]["job"] == "ci.yml/build"


def test_mcp_run_pipeline_accepts_step_plans(client: TestClient, projects: Path) -> None:
    project = projects / "named"
    (project / ".github" / "workflows").mkdir(parents=True)
    (project / ".github" / "workflows" / "ci.yml").write_text(
        "name: CI\non: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n"
        "      - name: Unit tests\n        run: pytest\n"
    )
    plan = {"job": "ci.yml/test", "commands": {"Unit tests": "pytest tests/small/test_x.py"}}

    result = call_tool(client, "run_pipeline", {"path": str(project), "job": "test", "step_plans": [plan], "wait_seconds": 20})

    assert result["isError"] is False, result
    assert result["structuredContent"]["status"] == "success"
    logs = call_tool(client, "get_run_logs", {"run_id": result["structuredContent"]["id"], "lines": 50})
    assert "Step plan for ci.yml/test" in json.dumps(logs["structuredContent"])


# scoped runs --------------------------------------------------------------------------------------------------------


def _git(cwd: Path, *args: str) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@a", "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@a"}
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)  # noqa: S603, S607


def test_scoped_run_narrows_a_step_to_the_changed_files(
    client: TestClient, projects: Path, fake_runners: dict[str, FakeRunner]
) -> None:
    project = projects / "scoped"
    (project / ".github" / "workflows").mkdir(parents=True)
    (project / "tests").mkdir()
    (project / "src").mkdir()
    (project / ".github" / "workflows" / "ci.yml").write_text(
        "name: CI\non: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n"
        "      - name: Unit tests\n        run: pytest\n"
    )
    (project / "src" / "billing.py").write_text("a = 1\n")
    (project / "tests" / "test_billing.py").write_text("def test_a(): pass\n")
    (project / "tests" / "test_other.py").write_text("def test_b(): pass\n")
    _git(project, "init", "-q", "-b", "main")
    _git(project, "add", "-A")
    _git(project, "commit", "-qm", "base")
    (project / "src" / "billing.py").write_text("a = 2\n")  # uncommitted change
    rule = {
        "step": "Unit tests",
        "command": "pytest {files}",
        "files": ["tests/**/test_*.py"],
        "map": [{"pattern": "src/**/*.py", "to": "tests/test_{stem}.py"}],
    }
    repo = client.post("/api/repositories", json={"path": str(project), "scope_rules": [rule]})
    assert repo.status_code == 201, repo.text

    created = client.post("/api/runs", json={"repository_id": repo.json()["id"], "scope": "changed"})
    assert created.status_code == 202, created.text
    run = wait_for_run(client, created.json()["id"])

    assert run["status"] == "success"
    assert run["scope"] == "changed"
    assert run["scope_files"] == ["tests/test_billing.py"]
    request = fake_runners["github"].requests[0]
    assert request.env["OPENPIPE_CHANGED_FILES"] == "src/billing.py"
    text = "\n".join(line["text"] for line in client.get(f"/api/runs/{run['id']}/logs").json())
    assert "Scoped step 'Unit tests': 1 file(s)" in text


def test_scoped_run_is_full_when_a_dependency_file_changes(
    client: TestClient, projects: Path, fake_runners: dict[str, FakeRunner]
) -> None:
    project = projects / "scoped-full"
    (project / ".github" / "workflows").mkdir(parents=True)
    (project / ".github" / "workflows" / "ci.yml").write_text(
        "name: CI\non: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest\n"
    )
    (project / "pyproject.toml").write_text("[project]\n")
    _git(project, "init", "-q", "-b", "main")
    _git(project, "add", "-A")
    _git(project, "commit", "-qm", "base")
    (project / "pyproject.toml").write_text("[project]\nname='x'\n")
    repo = client.post("/api/repositories", json={"path": str(project), "scope_rules": [{"step": "x", "command": "y {files}"}]})
    run = wait_for_run(client, client.post("/api/runs", json={"repository_id": repo.json()["id"], "scope": "changed"}).json()["id"])

    assert run["scope_files"] == []
    text = "\n".join(line["text"] for line in client.get(f"/api/runs/{run['id']}/logs").json())
    assert "pyproject.toml forces a full run" in text


# runs without dependencies ------------------------------------------------------------------------------------------


def test_no_deps_reaches_the_runner_and_is_inherited_by_retries(client: TestClient, fakes: dict) -> None:
    run = post_upload(client, job="build", no_deps="true").json()
    assert run["no_deps"] is True
    wait_for_run(client, run["id"])
    assert fakes["github"].requests[-1].no_deps is True

    inherited = client.post(f"/api/runs/{run['id']}/retry").json()
    assert inherited["no_deps"] is True
    overridden = client.post(f"/api/runs/{run['id']}/retry", json={"no_deps": False}).json()
    assert overridden["no_deps"] is False
    wait_for_run(client, overridden["id"])
    assert fakes["github"].requests[-1].no_deps is False


def test_no_deps_needs_a_job(client: TestClient) -> None:
    refused = post_upload(client, no_deps="true")
    assert refused.status_code == 422
    assert "no_deps" in refused.json()["detail"]
    assert post_upload(client, job="build").json()["no_deps"] is False


# repositories, settings, resources, prompts -------------------------------------------------------------------------


def test_mcp_tools_carry_annotations(client: TestClient) -> None:
    tools = {tool["name"]: tool["annotations"] for tool in rpc(client, "tools/list")["tools"]}
    assert tools["get_run"]["readOnlyHint"] is True
    assert tools["remove_repository"]["destructiveHint"] is True
    assert {"add_repository", "update_repository", "sync_repository", "get_settings", "delete_run"} <= set(tools)


def test_mcp_manages_repositories(client: TestClient, projects: Path) -> None:
    project = projects / "demo"
    project.mkdir()
    added = call_tool(client, "add_repository", {"path": str(project), "branches": ["dev"]})["structuredContent"]
    assert added["branches"] == ["dev"]
    repo_id = added["id"]
    updated = call_tool(client, "update_repository", {"repository_id": repo_id, "changes": {"auto_run": False}})
    assert updated["structuredContent"]["auto_run"] is False
    assert call_tool(client, "get_repository", {"repository_id": repo_id})["structuredContent"]["id"] == repo_id
    listed = rpc(client, "resources/read", {"uri": "openpipe://repositories"})["contents"][0]["text"]
    assert repo_id in listed
    assert call_tool(client, "remove_repository", {"repository_id": repo_id})["isError"] is False
    assert call_tool(client, "get_repository", {"repository_id": repo_id})["isError"] is True


def test_mcp_settings_runs_resources_and_prompts(client: TestClient, projects: Path) -> None:
    keys = {field["key"] for field in call_tool(client, "get_settings", {})["structuredContent"]["result"]}
    assert "runner.max_concurrent_runs" in keys
    changed = call_tool(client, "update_settings", {"changes": {"runner.max_concurrent_runs": 3}})
    assert changed["structuredContent"]["changed"] == {"runner.max_concurrent_runs": 3}

    project = projects / "demo"
    (project / ".github" / "workflows").mkdir(parents=True)
    (project / ".github" / "workflows" / "ci.yml").write_text(GITHUB_WORKFLOW)
    run = call_tool(client, "run_pipeline", {"path": str(project), "wait_seconds": 20})["structuredContent"]
    status = rpc(client, "resources/read", {"uri": f"openpipe://runs/{run['id']}"})["contents"][0]["text"]
    assert json.loads(status)["status"] == "success"
    logs = rpc(client, "resources/read", {"uri": f"openpipe://runs/{run['id']}/logs"})["contents"][0]["text"]
    assert "hello from" in logs
    assert call_tool(client, "delete_run", {"run_id": run["id"]})["isError"] is False

    prompts = {prompt["name"] for prompt in rpc(client, "prompts/list")["prompts"]}
    assert prompts == {"run_ci_locally", "fix_failing_pipeline"}
    text = rpc(client, "prompts/get", {"name": "fix_failing_pipeline", "arguments": {"run_id": "r1"}})
    assert "r1" in json.dumps(text)


def test_mcp_http_path_errors_point_to_the_stdio_server(client: TestClient) -> None:
    result = call_tool(client, "run_pipeline", {"path": "/home/nobody/not-under-local-roots"})
    assert result["isError"] is True
    assert "openpipe mcp" in json.dumps(result["content"])

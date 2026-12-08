"""Run lifecycle scenarios (fake runners, real git snapshots)."""

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from pytest_bdd import given, parsers, scenarios, then, when

from tests.fakes import FakeRunner
from tests.medium.conftest import wait_for_run


scenarios("runs.feature")


@given(parsers.parse('an empty local project "{name}"'), target_fixture="project_path")
def _empty(projects: Path, name: str) -> Path:
    (projects / name).mkdir()
    return projects / name


@when("I start a run of the local project", target_fixture="response")
def _start(client: TestClient, context: dict[str, Any], project_path: Path) -> Any:
    response = client.post("/api/runs", json={"path": str(project_path)})
    if response.status_code == 202:
        context["run_id"] = response.json()["id"]
    return response


@when("I start a run of the repository", target_fixture="response")
def _start_repo(client: TestClient, context: dict[str, Any], repo_id: str) -> Any:
    response = client.post("/api/runs", json={"repository_id": repo_id})
    context["run_id"] = response.json()["id"]
    return response


@when("I start a run of the repository on the local project", target_fixture="response")
def _start_repo_on_path(client: TestClient, context: dict[str, Any], repo_id: str, project_path: Path) -> Any:
    response = client.post("/api/runs", json={"repository_id": repo_id, "path": str(project_path)})
    if response.status_code == 202:
        context["run_id"] = response.json()["id"]
    return response


@when(parsers.parse('I POST a run of the repository with path "{path}"'), target_fixture="response")
def _post_repo_path(client: TestClient, repo_id: str, path: str) -> Any:
    return client.post("/api/runs", json={"repository_id": repo_id, "path": path})


@then("the run belongs to the repository and runs the local project")
def _run_on_checkout(client: TestClient, context: dict[str, Any], repo_id: str, project_path: Path) -> None:
    run = wait_for_run(client, context["run_id"])
    assert run["repository_id"] == repo_id
    assert run["source"]["kind"] == "local"
    assert Path(run["source"]["path"]).resolve() == project_path.resolve()


@when(parsers.parse('I POST "{path}" with {payload}'), target_fixture="response")
def _post(client: TestClient, path: str, payload: str) -> Any:
    return client.post(path, json=json.loads(payload))


@when("the run is running")
def _running(client: TestClient, context: dict[str, Any]) -> None:
    wait_for_run(client, context["run_id"], final=False)


@when("I cancel the run", target_fixture="response")
def _cancel(client: TestClient, context: dict[str, Any]) -> Any:
    return client.post(f"/api/runs/{context['run_id']}/cancel")


@when("I retry the run", target_fixture="response")
def _retry(client: TestClient, context: dict[str, Any]) -> Any:
    response = client.post(f"/api/runs/{context['run_id']}/retry")
    context["run_id"] = response.json()["id"]
    return response


@when("I delete the run", target_fixture="response")
def _delete_run(client: TestClient, context: dict[str, Any]) -> Any:
    return client.delete(f"/api/runs/{context['run_id']}")


@when(parsers.parse('I clear the run history with filter "{query}"'), target_fixture="response")
def _clear_history(client: TestClient, query: str) -> Any:
    return client.delete(f"/api/runs?{query}")


@when("I GET the run", target_fixture="response")
def _get_run(client: TestClient, context: dict[str, Any]) -> Any:
    return client.get(f"/api/runs/{context['run_id']}")


@when("I read the run event stream", target_fixture="stream")
def _stream(client: TestClient, context: dict[str, Any]) -> str:
    return client.get(f"/api/runs/{context['run_id']}/events").text


@then(parsers.parse('the run finishes with status "{status}"'))
@when(parsers.parse('the run finishes with status "{status}"'))
def _finishes(client: TestClient, context: dict[str, Any], status: str) -> None:
    context["run"] = wait_for_run(client, context["run_id"])
    assert context["run"]["status"] == status, context["run"]


@then(parsers.parse('the run has jobs "{ids}" all "{status}"'))
def _jobs_all(context: dict[str, Any], ids: str, status: str) -> None:
    jobs = context["run"]["jobs"]
    assert [j["id"] for j in jobs] == ids.split(", ")
    assert {j["status"] for j in jobs} == {status}
    assert all(j["steps"][0]["status"] == status for j in jobs)


@then(parsers.parse('the run has jobs "{ids}" with statuses "{statuses}"'))
def _jobs_statuses(context: dict[str, Any], ids: str, statuses: str) -> None:
    jobs = context["run"]["jobs"]
    assert [(j["id"], j["status"]) for j in jobs] == list(zip(ids.split(", "), statuses.split(", "), strict=True))


@then(parsers.parse('the run logs contain "{text}"'))
def _logs(client: TestClient, context: dict[str, Any], text: str) -> None:
    lines = client.get(f"/api/runs/{context['run_id']}/logs").json()
    assert any(text in line["text"] for line in lines)
    assert [line["seq"] for line in lines] == sorted(line["seq"] for line in lines)
    after = client.get(f"/api/runs/{context['run_id']}/logs", params={"after": lines[0]["seq"]}).json()
    assert len(after) == len(lines) - 1


@then(parsers.parse('the run provider is "{provider}"'))
def _provider(context: dict[str, Any], provider: str) -> None:
    assert context["run"]["provider"] == provider


@then(parsers.parse('the run error mentions "{text}"'))
def _error(context: dict[str, Any], text: str) -> None:
    assert text in context["run"]["error"]


@then("the runner was cancelled")
def _was_cancelled(fake_runners: dict[str, FakeRunner]) -> None:
    assert fake_runners["github"].cancelled


@then(parsers.parse("the run number is {number:d}"))
def _number(client: TestClient, context: dict[str, Any], number: int) -> None:
    assert client.get(f"/api/runs/{context['run_id']}").json()["number"] == number


@then(parsers.parse("listing the runs of the repository returns {count:d} items"))
def _list(client: TestClient, repo_id: str, count: int) -> None:
    body = client.get("/api/runs", params={"repository_id": repo_id}).json()
    assert (body["total"], len(body["items"])) == (count, count)


@then(parsers.parse('the stream contains events "{kinds}"'))
def _kinds(stream: str, kinds: str) -> None:
    seen = [line.removeprefix("event: ") for line in stream.splitlines() if line.startswith("event: ")]
    assert set(kinds.split(", ")) <= set(seen)
    assert seen[-1] == "end"

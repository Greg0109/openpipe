"""``openpipe`` command line interface (Typer + rich).

Most commands talk to a running server (``--api`` / ``OPENPIPE_API_URL``); ``serve``, ``detect --local`` and
``run --local`` work in-process with the same engine.
"""

import asyncio
import json
import logging
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any

import httpx
import typer
from rich.console import Console
from rich.table import Table

from openpipe.models import RunSource
from openpipe.uploads import git_origin, pack_tree


logger = logging.getLogger(__name__)

DEFAULT_API = "http://localhost:1234"
STATUS_STYLES = {
    "queued": "grey62",
    "pending": "grey62",
    "preparing": "cyan",
    "running": "blue",
    "success": "green",
    "failed": "red",
    "cancelled": "yellow",
    "skipped": "grey62",
    "error": "bold red",
}
EXIT_CODES = {"success": 0, "skipped": 0, "failed": 1, "error": 2, "cancelled": 2}
_URL_PREFIXES = ("https://", "http://", "ssh://", "git://", "git@")

console = Console()
err_console = Console(stderr=True)

app = typer.Typer(help="Run GitHub Actions and GitLab CI pipelines locally.", no_args_is_help=True)
runs_app = typer.Typer(help="Inspect and control runs.", no_args_is_help=True)
repos_app = typer.Typer(help="Manage followed repositories.", no_args_is_help=True)
settings_app = typer.Typer(help="Read and change settings.", no_args_is_help=True)
app.add_typer(runs_app, name="runs")
app.add_typer(repos_app, name="repos")
app.add_typer(settings_app, name="settings")

ApiOption = Annotated[
    str, typer.Option("--api", envvar="OPENPIPE_API_URL", help="Base URL of the OpenPipe server.", show_default=True)
]


def styled(status: str) -> str:
    """Return ``status`` wrapped in its rich colour markup."""
    return f"[{STATUS_STYLES.get(status, 'white')}]{status}[/]"


class Api:
    """Tiny httpx wrapper turning API errors into CLI errors."""

    def __init__(self, client: httpx.Client) -> None:
        """Wrap an httpx ``client`` already pointed at the server."""
        self._client = client

    def request(self, method: str, path: str, **kwargs: Any) -> Any:  # noqa: ANN401
        """Send a request; exit with a readable message on failure."""
        try:
            response = self._client.request(method, path, **kwargs)
        except httpx.HTTPError as error:
            err_console.print(f"[red]cannot reach the OpenPipe server at {self._client.base_url}[/]: {error}")
            raise typer.Exit(2) from error
        if response.status_code >= httpx.codes.BAD_REQUEST:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            err_console.print(f"[red]error {response.status_code}:[/] {detail}")
            raise typer.Exit(1)
        return response.json() if response.content else None

    def stream(self, path: str) -> Iterator[tuple[str, dict[str, Any]]]:
        """Yield ``(event, data)`` pairs of a server-sent event stream until it ends."""
        try:
            with self._client.stream("GET", path, timeout=httpx.Timeout(10.0, read=None)) as response:
                if response.status_code >= httpx.codes.BAD_REQUEST:
                    err_console.print(f"[red]error {response.status_code}:[/] cannot open event stream")
                    raise typer.Exit(1)
                yield from parse_sse(response.iter_lines())
        except httpx.HTTPError as error:
            err_console.print(f"[red]connection lost:[/] {error}")
            raise typer.Exit(2) from error


def make_api(base_url: str) -> Api:
    """Create the API client for ``base_url`` (patched in tests)."""
    token = os.environ.get("OPENPIPE_API_TOKEN", "")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return Api(httpx.Client(base_url=base_url.rstrip("/"), timeout=60.0, headers=headers))


def parse_sse(lines: Iterator[str]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Parse server-sent event lines into ``(event, data)`` pairs (comments are ignored)."""
    event = "message"
    data: list[str] = []
    for line in lines:
        if line.startswith(":"):
            continue
        if not line:
            if data:
                yield event, json.loads("\n".join(data))
            event, data = "message", []
        elif line.startswith("event:"):
            event = line.removeprefix("event:").strip()
        elif line.startswith("data:"):
            data.append(line.removeprefix("data:").strip())


def print_log(line: dict[str, Any]) -> None:
    """Print one log line with its job prefix."""
    prefix = f"[dim]{line['job']}[/] " if line.get("job") else ""
    style = {"stderr": "red", "system": "dim"}.get(line["stream"], "")
    text = line["text"].replace("[", "\\[")
    console.print(f"{prefix}[{style}]{text}[/]" if style else f"{prefix}{text}", highlight=False)


def follow(api: Api, run_id: str, job: str | None = None) -> dict[str, Any]:
    """Stream a run to the terminal; returns the final run snapshot."""
    run: dict[str, Any] = {}
    for kind, data in api.stream(f"/api/runs/{run_id}/events"):
        if kind == "log" and (job is None or data.get("job") == job):
            print_log(data)
        elif kind == "run":
            run = data
    return run or api.request("GET", f"/api/runs/{run_id}")


def runs_table(runs: list[dict[str, Any]]) -> Table:
    """Render runs as a table."""
    table = Table("#", "id", "repo", "provider", "status", "trigger", "duration", "commit")
    for run in runs:
        commit = (run.get("commit") or {}).get("short_sha", "")
        duration = f"{run['duration_seconds']:.1f}s" if run.get("duration_seconds") is not None else ""
        table.add_row(
            str(run["number"]),
            run["id"][:12],
            run.get("repository_id") or "-",
            run["provider"],
            styled(run["status"]),
            run["trigger"],
            duration,
            commit,
        )
    return table


def exit_for(run: dict[str, Any]) -> None:
    """Exit with the contract's code for the final status (0 success, 1 failed, 2 error/cancelled)."""
    console.print(
        f"run {run['id'][:12]} finished: {styled(run['status'])}" + (f" ({run['error']})" if run.get("error") else "")
    )
    raise typer.Exit(EXIT_CODES.get(run["status"], 2))


def classify(target: str) -> dict[str, str]:
    """Turn a CLI target (path, git URL or repository id) into a request body fragment."""
    if target.startswith(_URL_PREFIXES):
        return {"url": target}
    path = Path(target).expanduser()
    if path.exists():
        return {"path": str(path.resolve())}
    return {"repository_id": target}


def server_sees(client: Api, path: str) -> bool:
    """Whether ``path`` lies below one of the server's ``local_roots`` (so the server can read it itself)."""
    roots = client.request("GET", "/api/system").get("local_roots") or []
    return any(Path(path).is_relative_to(Path(root).expanduser()) for root in roots)


def step_plans_from_options(
    job: str | None, skip_step: list[str] | None, step_command: list[str] | None
) -> list[dict[str, Any]]:
    """Turn ``--skip-step`` / ``--step-command`` (scoped to ``--job``) into the API's ``step_plans``."""
    if not skip_step and not step_command:
        return []
    if not job:
        err_console.print("[red]--skip-step and --step-command need --job (the job whose steps change)[/]")
        raise typer.Exit(1)
    commands: dict[str, str] = {}
    for item in step_command or []:
        name, separator, command = item.partition("=")
        if not separator or not name.strip() or not command.strip():
            err_console.print(f"[red]--step-command must look like 'STEP NAME=command', got: {item}[/]")
            raise typer.Exit(1)
        commands[name.strip()] = command.strip()
    return [{"job": job, "skip": list(skip_step or []), "commands": commands}]


def check_scope_options(scope: str | None, files: list[str] | None) -> None:
    """Exit with an error for an unknown ``--scope`` or ``--file`` combined with ``--scope``."""
    if files and scope:
        err_console.print("[red]--file cannot be combined with --scope[/]")
        raise typer.Exit(1)
    if scope not in {None, "changed"}:
        err_console.print("[red]--scope must be 'changed'[/]")
        raise typer.Exit(1)


def upload_run(client: Api, body: dict[str, Any]) -> dict[str, Any]:
    """Pack the working tree at ``body['path']`` and queue a run of it (no push, no shared disk needed)."""
    if body.get("ref"):
        err_console.print("[red]--ref cannot be combined with an uploaded directory; use a git URL or --no-upload[/]")
        raise typer.Exit(1)
    root = Path(body["path"])
    archive = pack_tree(root)
    console.print(f"uploading {root.name} ({len(archive) / 1024 / 1024:.1f} MB)")
    options = {
        "workflow": body.get("workflow"),
        "job": body.get("job"),
        "scope": body.get("scope"),
        "no_deps": "true" if body.get("no_deps") else None,
        "label": root.name,
    }
    form: dict[str, Any] = {key: value for key, value in options.items() if value}
    if body.get("files"):
        form["files"] = list(body["files"])
    if body.get("step_plans"):
        form["step_plans"] = json.dumps(body["step_plans"])
    if origin := git_origin(root):
        form["origin"] = origin
    return client.request(
        "POST",
        "/api/runs/upload",
        data=form,
        files={"archive": ("tree.tar.gz", archive, "application/gzip")},
        timeout=600.0,
    )


# commands ---------------------------------------------------------------------------------------------------------


@app.command()
def mcp(  # nosec B107
    api: ApiOption = DEFAULT_API,
    token: Annotated[str, typer.Option(envvar="OPENPIPE_API_TOKEN", help="API token of the server.")] = "",
) -> None:
    """Serve MCP over stdio for MCP clients; local directories are uploaded to the OpenPipe server at --api."""
    from openpipe.mcp_server import BearerAuth, build_mcp  # noqa: PLC0415

    client = httpx.AsyncClient(base_url=api.rstrip("/"), auth=BearerAuth(lambda: token), timeout=60.0)
    build_mcp(client, package_local=True).run("stdio")


@app.command()
def serve(
    host: Annotated[str | None, typer.Option(help="Bind address (default: service.host).")] = None,
    port: Annotated[int | None, typer.Option(help="Port (default: service.port).")] = None,
    reload: Annotated[bool, typer.Option(help="Auto-reload on code changes.")] = False,
) -> None:
    """Start the API and web UI."""
    import uvicorn  # noqa: PLC0415

    from openpipe.config.config import settings  # noqa: PLC0415

    uvicorn.run(
        "openpipe.app:app",
        host=host or str(settings.get("service.host", "0.0.0.0")),  # noqa: S104  # nosec B104 - container default
        port=port or int(settings.get("service.port", 1234)),
        reload=reload,
    )


def print_definition(definition: dict[str, Any]) -> None:
    """Render a pipeline definition for humans."""
    console.print(f"[bold]{definition['provider']}[/]  files: {', '.join(definition['files'])}")
    table = Table("job", "stage", "needs", "image", "steps")
    for job in definition["jobs"]:
        table.add_row(job["id"], job["stage"], ", ".join(job["needs"]), job.get("image") or "", str(len(job["steps"])))
    console.print(table)
    for warning in definition["warnings"]:
        console.print(f"[yellow]warning:[/] {warning}")


@app.command()
def detect(
    target: Annotated[str, typer.Argument(help="Local path or git URL.")],
    ref: Annotated[str | None, typer.Option(help="Branch, tag or sha.")] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON.")] = False,
    local: Annotated[bool, typer.Option(help="Work in-process, without a server.")] = False,
    api: ApiOption = DEFAULT_API,
) -> None:
    """Detect the pipeline (GitHub Actions / GitLab CI) of a path or URL."""
    body: dict[str, Any] = {**classify(target), "ref": ref}
    if "repository_id" in body:
        err_console.print("[red]detect needs an existing path or a git URL[/]")
        raise typer.Exit(1)
    if local:
        definition = asyncio.run(_detect_local(body)).model_dump()
    else:
        definition = make_api(api).request("POST", "/api/detect", json=body)
    if as_json:
        console.print_json(json.dumps(definition))
    else:
        print_definition(definition)


async def _detect_local(body: dict[str, Any]) -> Any:  # noqa: ANN401
    from openpipe.errors import OpenPipeError  # noqa: PLC0415

    svc = _local_services()
    source = RunSource(
        kind="git" if body.get("url") else "local", url=body.get("url"), path=body.get("path"), ref=body.get("ref")
    )
    try:
        return await svc.detect(source)
    except OpenPipeError as error:
        err_console.print(f"[red]error:[/] {error.detail}")
        raise typer.Exit(1) from error
    finally:
        svc.close()


def _local_services() -> Any:  # noqa: ANN401
    from openpipe.config.config import settings  # noqa: PLC0415
    from openpipe.services import build_services  # noqa: PLC0415

    return build_services(settings, env_name=str(settings.current_env))


@app.command()
def run(
    target: Annotated[str, typer.Argument(help="Local path, git URL or repository id.")],
    ref: Annotated[str | None, typer.Option(help="Branch, tag or sha.")] = None,
    workflow: Annotated[str | None, typer.Option(help="Workflow file (GitHub) or job name (GitLab).")] = None,
    job: Annotated[str | None, typer.Option(help="Run only this job.")] = None,
    no_deps: Annotated[
        bool,
        typer.Option(
            "--no-deps", help="Run --job (or the --workflow job on GitLab) without the jobs it needs: only that job."
        ),
    ] = False,
    skip_step: Annotated[
        list[str] | None,
        typer.Option("--skip-step", help="Leave this step (by name) out of --job. Repeatable. GitHub workflows."),
    ] = None,
    step_command: Annotated[
        list[str] | None,
        typer.Option(
            "--step-command",
            help="Replace what a step of --job runs: 'STEP NAME=shell command'. Repeatable. GitHub workflows.",
        ),
    ] = None,
    scope: Annotated[
        str | None,
        typer.Option(
            help="'changed': run only what the repository's scope rules select from the changed files "
            "(uncommitted ones included)."
        ),
    ] = None,
    file: Annotated[
        list[str] | None,
        typer.Option(
            "--file",
            help="Run the scoped steps (lint, tests: the repository's scope rules) on exactly this file, relative to "
            "the repository root. Repeatable. Replaces --scope changed.",
        ),
    ] = None,
    follow_logs: Annotated[
        bool, typer.Option("--follow/--no-follow", help="Stream the logs until the run ends.")
    ] = True,
    local: Annotated[bool, typer.Option(help="Run in-process, without a server.")] = False,
    upload: Annotated[
        bool | None,
        typer.Option(
            "--upload/--no-upload",
            help="Send the local directory (uncommitted and untracked files included) to the server instead of "
            "a server path. Default: only when the server cannot see the path.",
        ),
    ] = None,
    api: ApiOption = DEFAULT_API,
) -> None:
    """Run a pipeline and (by default) follow it. Exit code: 0 success, 1 failed, 2 error/cancelled."""
    check_scope_options(scope, file)
    if no_deps and not (job or workflow):
        err_console.print("[red]--no-deps needs --job (or --workflow)[/]")
        raise typer.Exit(1)
    body = {**classify(target), "ref": ref, "workflow": workflow, "job": job, "scope": scope}
    if no_deps:
        body["no_deps"] = True
    if file:
        body["files"] = list(file)
        body["scope"] = "files"
    if plans := step_plans_from_options(job, skip_step, step_command):
        body["step_plans"] = plans
    if local:
        if "repository_id" in body:
            err_console.print("[red]--local needs a path or a git URL[/]")
            raise typer.Exit(1)
        exit_for(asyncio.run(_run_local(body)))
    client = make_api(api)
    if "path" in body and (upload or (upload is None and not server_sees(client, body["path"]))):
        created = upload_run(client, body)
    else:
        created = client.request("POST", "/api/runs", json={k: v for k, v in body.items() if v is not None})
    console.print(f"run {created['id'][:12]} (#{created['number']}) queued")
    if not follow_logs:
        return
    exit_for(follow(client, created["id"]))


async def _run_local(body: dict[str, Any]) -> dict[str, Any]:
    from openpipe.errors import OpenPipeError  # noqa: PLC0415
    from openpipe.models import StepPlan  # noqa: PLC0415
    from openpipe.run_manager import RunSpec  # noqa: PLC0415

    svc = _local_services()
    await svc.run_manager.start(recover=False)
    source = RunSource(
        kind="git" if body.get("url") else "local", url=body.get("url"), path=body.get("path"), ref=body.get("ref")
    )
    try:
        run_obj = await svc.run_manager.enqueue(
            RunSpec(
                source=source,
                workflow=body.get("workflow"),
                job=body.get("job"),
                no_deps=bool(body.get("no_deps")),
                step_plans=[StepPlan(**plan) for plan in body.get("step_plans", [])],
                scope=body.get("scope"),
                files=list(body.get("files") or []),
                trigger="cli",
            )
        )
        subscription = svc.run_manager.subscribe(run_obj.id)
        while True:
            event = await subscription.queue.get()
            if event.kind == "log":
                print_log(event.data)
            elif event.kind == "end":
                break
        subscription.close()
        final = svc.db.get_run(run_obj.id)
        return final.model_dump() if final else run_obj.model_dump()
    except OpenPipeError as error:
        err_console.print(f"[red]error:[/] {error.detail}")
        raise typer.Exit(1) from error
    finally:
        await svc.run_manager.stop()
        svc.close()


@runs_app.command("list")
def runs_list(
    repo: Annotated[str | None, typer.Option(help="Only runs of this repository id.")] = None,
    status: Annotated[str | None, typer.Option(help="Only runs with this status.")] = None,
    limit: Annotated[int, typer.Option(help="Maximum rows.")] = 20,
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON.")] = False,
    api: ApiOption = DEFAULT_API,
) -> None:
    """List recent runs."""
    params = {k: v for k, v in {"repository_id": repo, "status": status, "limit": limit}.items() if v is not None}
    data = make_api(api).request("GET", "/api/runs", params=params)
    if as_json:
        console.print_json(json.dumps(data))
    else:
        console.print(runs_table(data["items"]))


@runs_app.command("show")
def runs_show(
    run_id: str, as_json: Annotated[bool, typer.Option("--json")] = False, api: ApiOption = DEFAULT_API
) -> None:
    """Show a run with its jobs."""
    data = make_api(api).request("GET", f"/api/runs/{run_id}")
    if as_json:
        console.print_json(json.dumps(data))
        return
    console.print(runs_table([data]))
    table = Table("job", "stage", "status", "duration", "steps")
    for item in data["jobs"]:
        duration = f"{item['duration_seconds']:.1f}s" if item.get("duration_seconds") is not None else ""
        table.add_row(item["id"], item["stage"], styled(item["status"]), duration, str(len(item["steps"])))
    console.print(table)
    if data.get("error"):
        console.print(f"[red]error:[/] {data['error']}")


@runs_app.command("logs")
def runs_logs(
    run_id: str,
    follow_logs: Annotated[bool, typer.Option("--follow", "-f", help="Stream until the run ends.")] = False,
    job: Annotated[str | None, typer.Option(help="Only this job.")] = None,
    api: ApiOption = DEFAULT_API,
) -> None:
    """Print the logs of a run."""
    client = make_api(api)
    if follow_logs:
        follow(client, run_id, job)
        return
    for line in client.request("GET", f"/api/runs/{run_id}/logs", params={"job": job} if job else None):
        print_log(line)


@runs_app.command("cancel")
def runs_cancel(run_id: str, api: ApiOption = DEFAULT_API) -> None:
    """Cancel a running run."""
    data = make_api(api).request("POST", f"/api/runs/{run_id}/cancel")
    console.print(f"run {data['id'][:12]}: {styled(data['status'])}")


@runs_app.command("retry")
def runs_retry(
    run_id: str,
    job: Annotated[list[str] | None, typer.Option("--job", help="Rerun only this job (repeatable).")] = None,
    failed: Annotated[bool, typer.Option("--failed", help="Rerun only the failed or cancelled jobs.")] = False,
    no_deps: Annotated[
        bool | None,
        typer.Option("--no-deps/--with-deps", help="Run the jobs without / with their needs (default: as before)."),
    ] = None,
    api: ApiOption = DEFAULT_API,
) -> None:
    """Start a new run with the same source (the whole run, or only some of its jobs)."""
    body: dict[str, Any] = {"jobs": job or [], "failed_only": failed}
    if no_deps is not None:
        body["no_deps"] = no_deps
    data = make_api(api).request("POST", f"/api/runs/{run_id}/retry", json=body)
    console.print(f"run {data['id'][:12]} (#{data['number']}) queued")


@repos_app.command("list")
def repos_list(as_json: Annotated[bool, typer.Option("--json")] = False, api: ApiOption = DEFAULT_API) -> None:
    """List followed repositories."""
    data = make_api(api).request("GET", "/api/repositories")
    if as_json:
        console.print_json(json.dumps(data))
        return
    table = Table("id", "kind", "source", "branches", "mode", "auto-run")
    for repo in data:
        table.add_row(
            repo["id"],
            repo["kind"],
            repo.get("url") or repo.get("path") or "",
            ", ".join(repo["branches"]),
            repo["follow_mode"] + (f" ({', '.join(repo['follow_authors'])})" if repo["follow_authors"] else ""),
            "yes" if repo["auto_run"] else "no",
        )
    console.print(table)


@repos_app.command("add")
def repos_add(
    target: Annotated[str, typer.Argument(help="Git URL or local path.")],
    branch: Annotated[
        list[str] | None, typer.Option("--branch", "-b", help="Branch to follow (repeatable, * = all).")
    ] = None,
    follow_commits: Annotated[bool, typer.Option(help="Only trigger on commits by --author.")] = False,
    author: Annotated[list[str] | None, typer.Option("--author", help="Author email or name (repeatable).")] = None,
    auto_run: Annotated[bool, typer.Option("--auto-run/--no-auto-run", help="Let the watcher trigger runs.")] = True,
    name: Annotated[str | None, typer.Option(help="Display name.")] = None,
    api: ApiOption = DEFAULT_API,
) -> None:
    """Register a repository."""
    body: dict[str, Any] = {k: v for k, v in classify(target).items() if k != "repository_id"}
    if not body:
        err_console.print("[red]give a git URL or an existing local path[/]")
        raise typer.Exit(1)
    body.update(
        branches=branch or ["main"],
        follow_mode="commits" if follow_commits else "branches",
        follow_authors=author or [],
        auto_run=auto_run,
    )
    if name:
        body["name"] = name
    data = make_api(api).request("POST", "/api/repositories", json=body)
    console.print(f"added [bold]{data['id']}[/] ({data['kind']})")


@repos_app.command("remove")
def repos_remove(repo_id: str, api: ApiOption = DEFAULT_API) -> None:
    """Unregister a repository (its runs are kept)."""
    make_api(api).request("DELETE", f"/api/repositories/{repo_id}")
    console.print(f"removed {repo_id}")


@repos_app.command("sync")
def repos_sync(repo_id: str, api: ApiOption = DEFAULT_API) -> None:
    """Fetch a repository now and list its branches."""
    data = make_api(api).request("POST", f"/api/repositories/{repo_id}/sync")
    table = Table("branch", "sha")
    for branch, sha in sorted(data["heads"].items()):
        table.add_row(branch, sha[:10])
    console.print(table)


@settings_app.command("get")
def settings_get(
    key: Annotated[str | None, typer.Argument(help="Dotted key; omit to list everything.")] = None,
    api: ApiOption = DEFAULT_API,
) -> None:
    """Show one setting or all of them."""
    fields = make_api(api).request("GET", "/api/settings")["fields"]
    if key:
        field = next((f for f in fields if f["key"] == key), None)
        if field is None:
            err_console.print(f"[red]unknown setting:[/] {key}")
            raise typer.Exit(1)
        console.print(
            json.dumps(field["value"]) if field["type"] != "password" else ("<set>" if field["is_set"] else "<unset>")
        )
        return
    table = Table("key", "value", "locked")
    for field in fields:
        value = (
            ("<set>" if field.get("is_set") else "<unset>")
            if field["type"] == "password"
            else json.dumps(field["value"])
        )
        table.add_row(field["key"], value, "yes" if field["locked"] else "")
    console.print(table)


def parse_value(raw: str) -> Any:  # noqa: ANN401
    """Interpret a CLI value as JSON when possible (``5``, ``true``, ``["a"]``), else as a string."""
    try:
        return json.loads(raw)
    except ValueError:
        return raw


@settings_app.command("set")
def settings_set(key: str, value: str, api: ApiOption = DEFAULT_API) -> None:
    """Change a setting (values are parsed as JSON when possible)."""
    make_api(api).request("PATCH", "/api/settings", json={key: parse_value(value)})
    console.print(f"{key} updated")


@app.command()
def pause(api: ApiOption = DEFAULT_API) -> None:
    """Pause OpenPipe: new runs (API, CLI) and watcher triggers are refused until `openpipe resume`."""
    make_api(api).request("PATCH", "/api/settings", json={"runner.paused": True})
    console.print("OpenPipe paused")


@app.command()
def resume(api: ApiOption = DEFAULT_API) -> None:
    """Resume OpenPipe after `openpipe pause`."""
    make_api(api).request("PATCH", "/api/settings", json={"runner.paused": False})
    console.print("OpenPipe resumed")


@app.command()
def system(api: ApiOption = DEFAULT_API) -> None:
    """Show docker engine and tool health."""
    data = make_api(api).request("GET", "/api/system")
    docker = data["docker"]
    table = Table("component", "state")
    table.add_row("openpipe", data["version"] + (" [yellow](paused)[/]" if data.get("paused") else ""))
    table.add_row(
        f"docker ({docker['mode']})",
        f"[green]{docker['version']}[/]" if docker["available"] else f"[red]unavailable: {docker['error']}[/]",
    )
    for tool, version in data["tools"].items():
        table.add_row(tool.replace("_", "-"), version or "[red]not installed[/]")
    table.add_row("workspace", data["workspace_dir"])
    table.add_row("state", data["state_dir"])
    table.add_row("local roots", ", ".join(data["local_roots"]))
    console.print(table)


def main() -> None:
    """Console-script entry point."""
    app()


if __name__ == "__main__":
    main()

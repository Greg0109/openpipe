"""
MCP server: lets AI agents and other MCP clients drive OpenPipe (detect, run, follow, cancel, retry pipelines).

Every tool is a thin wrapper over the HTTP API through an ``httpx.AsyncClient``, so one implementation serves
both transports:

* mounted in the API app at ``/mcp`` (streamable HTTP; the client talks to the app itself through an ASGI transport);
* ``openpipe mcp`` over stdio, talking to a remote OpenPipe server (``--api``). Only here ``package_local`` is on:
  a ``path`` that exists on the machine of the MCP client is packed and uploaded, so the pipeline runs on the
  server with the uncommitted, unpushed files and the server needs no access to the client's disk.
"""

import asyncio
import json
import logging
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any, Literal

import httpx
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from openpipe.models import FINAL_RUN_STATUSES
from openpipe.uploads import git_origin, pack_tree


logger = logging.getLogger(__name__)

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
IDEMPOTENT_WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
DESTROY = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
RUN = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)

POLL_SECONDS = 2.0
MAX_WAIT_SECONDS = 3600
DEFAULT_LOG_LINES = 200
UPLOAD_TIMEOUT = 600.0
STDIO_HINT = (
    " | This is the HTTP MCP endpoint: `path` is read on the OpenPipe SERVER, which cannot see your files. To run"
    " uncommitted local work, the user must add the stdio server (it uploads the directory): `claude mcp add"
    " openpipe -e OPENPIPE_API_URL=<server url> -e OPENPIPE_API_TOKEN=<token> -- openpipe mcp`. Otherwise commit and"
    " push, then use url or repository_id."
)

INSTRUCTIONS = """OpenPipe runs GitHub Actions and GitLab CI pipelines locally.
Typical flow: detect_pipeline -> run_pipeline (path or url) -> get_run / get_run_logs until the status is final
(success, failed, cancelled, error). run_pipeline can wait for the result with wait_seconds.
Registered repositories (add_repository, list_repositories) can be run by id, followed by branch and scoped.
Run as little as the question needs: one `job`, and `step_plans` to skip steps or replace a step's command (for
example one test file instead of the whole suite); step names per job come from detect_pipeline."""


class BearerAuth(httpx.Auth):
    """Send ``Authorization: Bearer <token>``; the token is looked up per request so settings changes apply."""

    def __init__(self, token: Callable[[], str]) -> None:
        """Use ``token()`` as the bearer token (no header when it returns an empty string)."""
        self._token = token

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response]:
        """Add the header to ``request``."""
        if token := self._token():
            request.headers["Authorization"] = f"Bearer {token}"
        yield request


def summarize_run(run: dict[str, Any]) -> dict[str, Any]:
    """Reduce a ``Run`` to what an agent needs (ids, status, per-job status)."""
    source = run.get("source") or {}
    return {
        "id": run["id"],
        "number": run["number"],
        "status": run["status"],
        "provider": run["provider"],
        "source": source.get("url") or source.get("label") or source.get("path"),
        "ref": source.get("ref"),
        "commit": (run.get("commit") or {}).get("short_sha"),
        "workflow": run.get("workflow"),
        "job": run.get("job"),
        "duration_seconds": run.get("duration_seconds"),
        "error": run.get("error"),
        "jobs": [
            {"name": job["name"], "status": job["status"], "duration_seconds": job.get("duration_seconds")}
            for job in run.get("jobs", [])
        ],
    }


class OpenPipeTools:
    """The MCP tools, bound to an API ``client``."""

    def __init__(self, client: httpx.AsyncClient, *, package_local: bool) -> None:
        """Wrap ``client``; with ``package_local`` a ``path`` on this machine is uploaded instead of sent as is."""
        self.client = client
        self.package_local = package_local

    async def call(self, method: str, path: str, hint: str = "", **kwargs: Any) -> Any:  # noqa: ANN401
        """Call the API; raise ``ToolError`` (shown to the agent) with the server's message (+ ``hint``) on failure."""
        try:
            response = await self.client.request(method, path, **kwargs)
        except httpx.HTTPError as error:
            message = f"cannot reach the OpenPipe server: {error}"
            raise ToolError(message) from error
        if response.status_code >= httpx.codes.BAD_REQUEST:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            message = f"OpenPipe error {response.status_code}: {detail}{hint}"
            raise ToolError(message)
        return response.json() if response.content else None

    async def final_run(self, run_id: str, wait_seconds: int, ctx: Context | None = None) -> dict[str, Any]:
        """Return the run, polling until it is final or ``wait_seconds`` elapsed; progress goes to ``ctx``."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + min(max(wait_seconds, 0), MAX_WAIT_SECONDS)
        run = await self.call("GET", f"/api/runs/{run_id}")
        seen, steps = None, 0
        while run["status"] not in FINAL_RUN_STATUSES and loop.time() < deadline:
            state = (run["status"], tuple(job["status"] for job in run.get("jobs", [])))
            if ctx is not None and state != seen:
                seen, steps = state, steps + 1
                await ctx.report_progress(steps, message=f"run #{run['number']}: {run['status']}")
            await asyncio.sleep(POLL_SECONDS)
            run = await self.call("GET", f"/api/runs/{run_id}")
        return run

    async def tail(self, run_id: str, lines: int, job: str | None = None) -> list[str]:
        """Return the last ``lines`` log lines (all when ``lines <= 0``)."""
        logs = await self.call("GET", f"/api/runs/{run_id}/logs", params={"job": job} if job else None)
        picked = logs[-lines:] if lines > 0 else logs
        return [f"[{line['job']}] {line['text']}" if line.get("job") else line["text"] for line in picked]

    @staticmethod
    def local_dir(path: str | None) -> Path | None:
        """Return ``path`` as a directory of this machine, or ``None`` when it is not one."""
        local = Path(path).expanduser() if path else None
        return local if local is not None and local.is_dir() else None

    async def start(
        self,
        fields: dict[str, Any],
        path: str | None,
        target: dict[str, str],
        step_plans: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Queue a run: upload the tree at ``path`` when it is local to this client, else post ``target``."""
        local = await asyncio.to_thread(self.local_dir, path) if self.package_local else None
        if local is not None:
            if "ref" in target:
                message = "ref cannot be combined with an uploaded working tree; use url or commit and push"
                raise ToolError(message)
            root = local.resolve()
            archive = await asyncio.to_thread(pack_tree, root)
            form = {**fields, "label": root.name}
            if step_plans:
                form["step_plans"] = json.dumps(step_plans)
            if origin := await asyncio.to_thread(git_origin, root):
                form["origin"] = origin
            return await self.call(
                "POST",
                "/api/runs/upload",
                data=form,
                files={"archive": ("tree.tar.gz", archive, "application/gzip")},
                timeout=UPLOAD_TIMEOUT,
            )
        body: dict[str, Any] = {**fields, **target}
        if step_plans:
            body["step_plans"] = step_plans
        hint = STDIO_HINT if path and not self.package_local else ""
        return await self.call("POST", "/api/runs", json=body, hint=hint)


def build_mcp(client: httpx.AsyncClient, *, package_local: bool = False) -> MCPServer:  # noqa: C901, PLR0915
    """
    Create the MCP server whose tools call the OpenPipe API through ``client``.

    Args:
        client: async client with ``base_url`` set to the OpenPipe server (and auth configured).
        package_local: upload a ``path`` that exists on this machine instead of sending it as a server path.
    """
    mcp = MCPServer("openpipe", instructions=INSTRUCTIONS)
    tools = OpenPipeTools(client, package_local=package_local)

    @mcp.tool(annotations=READ)
    async def system_status() -> dict[str, Any]:
        """Health of the OpenPipe server: Docker engine, git/act/gitlab-ci-local versions, allowed local roots."""
        return await tools.call("GET", "/api/system")

    @mcp.tool(annotations=READ)
    async def list_repositories() -> list[dict[str, Any]]:
        """List the repositories registered in OpenPipe (id, name, url or path, followed branches)."""
        repos = await tools.call("GET", "/api/repositories")
        keys = ("id", "name", "kind", "url", "path", "branches", "auto_run")
        return [{key: repo.get(key) for key in keys} for repo in repos]

    @mcp.tool(annotations=READ)
    async def detect_pipeline(
        url: str | None = None, path: str | None = None, ref: str | None = None
    ) -> dict[str, Any]:
        """
        Parse the pipeline of a git URL or a path on the OpenPipe server: provider, workflows, stages and jobs.

        Args:
            url: git URL (https or ssh).
            path: absolute path below the server's allowed local roots (see system_status).
            ref: branch, tag or sha.
        """
        body = {key: value for key, value in {"url": url, "path": path, "ref": ref}.items() if value}
        hint = STDIO_HINT if path and not tools.package_local else ""
        return await tools.call("POST", "/api/detect", json=body, hint=hint)

    @mcp.tool(annotations=RUN)
    async def run_pipeline(
        path: str | None = None,
        url: str | None = None,
        repository_id: str | None = None,
        ref: str | None = None,
        workflow: str | None = None,
        job: str | None = None,
        no_deps: bool = False,
        step_plans: list[dict[str, Any]] | None = None,
        scope: Literal["changed"] | None = None,
        files: list[str] | None = None,
        event: str | None = None,
        wait_seconds: int = 0,
        log_lines: int = DEFAULT_LOG_LINES,
        ctx: Context | None = None,
    ) -> dict[str, Any]:
        """
        Start a pipeline run. Give exactly one of path, url or repository_id.

        Prefer the narrowest run that answers your question: one job (`job`), and inside it only the steps you
        need (`step_plans`), e.g. a single test file instead of the whole suite. Step names are listed per job by
        detect_pipeline.

        Through the stdio server (`openpipe mcp`) a path that exists on the MCP client machine is uploaded with
        its uncommitted and untracked files (git-ignored files excluded), so nothing has to be pushed. Through
        the HTTP endpoint a path must lie below the server's local roots.

        Args:
            path: working tree directory.
            url: git URL to check out on the server.
            repository_id: id of a registered repository (see list_repositories).
            ref: branch, tag or sha (url and repository_id only).
            workflow: GitHub workflow file or GitLab job to run.
            job: run only this job.
            no_deps: run `job` (or the GitLab job named by `workflow`) WITHOUT the jobs it needs, e.g. to test one job
                whose dependencies already passed. Steps reading `needs.<job>.outputs` get empty values.
            step_plans: per-job step edits for this run only (GitHub workflows), each
                `{"job": "<id from detect_pipeline>", "skip": ["<step name>", ...], "commands": {"<step name>":
                "<shell command that replaces the step's run>"}}`. Setup steps (checkout, install) stay unless skipped.
                Unknown job or step names fail the run and list the steps that exist. Not carried over by retry_run.
            scope: "changed" narrows the steps that have a scope rule in the repository's settings (e.g. pytest or ruff)
                to the files changed against the default branch (uncommitted ones included), so a one-file change runs
                one test file. Changes to dependency or CI files force a full run. Needs a registered repository whose
                origin matches; without scope rules everything runs. The log says what was scoped.
            files: run the steps that have a scope rule on exactly these files (paths relative to the repository root),
                e.g. one test file or one file to lint, instead of the whole suite. Same rules as `scope`, without
                the git diff; do not combine with `scope`.
            event: GitHub event name (default push).
            wait_seconds: wait up to this long for the run to finish and include the log tail (0 = return at once).
            log_lines: number of trailing log lines returned when waiting.
        """
        if sum(bool(value) for value in (path, url, repository_id)) != 1:
            message = "provide exactly one of path, url or repository_id"
            raise ToolError(message)
        options = {"workflow": workflow, "job": job, "event": event, "scope": scope, "no_deps": no_deps, "files": files}
        fields = {key: value for key, value in options.items() if value}
        selectors = {"path": path, "url": url, "repository_id": repository_id, "ref": ref}
        run = await tools.start(fields, path, {key: value for key, value in selectors.items() if value}, step_plans)
        if wait_seconds > 0:
            run = await tools.final_run(run["id"], wait_seconds, ctx)
            return {**summarize_run(run), "log_tail": await tools.tail(run["id"], log_lines)}
        return summarize_run(run)

    @mcp.tool(annotations=READ)
    async def get_run(run_id: str, wait_seconds: int = 0, ctx: Context | None = None) -> dict[str, Any]:
        """Status of a run with per-job status; wait_seconds > 0 blocks until it finishes or the time is up."""
        return summarize_run(await tools.final_run(run_id, wait_seconds, ctx))

    @mcp.tool(annotations=READ)
    async def list_runs(
        repository_id: str | None = None, status: str | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        """List recent runs, newest first. status: queued, preparing, running, success, failed, cancelled, error."""
        params = {k: v for k, v in {"repository_id": repository_id, "status": status, "limit": limit}.items() if v}
        data = await tools.call("GET", "/api/runs", params=params)
        return [summarize_run(run) for run in data["items"]]

    @mcp.tool(annotations=READ)
    async def get_run_logs(run_id: str, job: str | None = None, lines: int = DEFAULT_LOG_LINES) -> dict[str, Any]:
        """Last `lines` log lines of a run (all lines when lines <= 0), optionally only one job's."""
        return {"run_id": run_id, "lines": await tools.tail(run_id, lines, job)}

    @mcp.tool(annotations=IDEMPOTENT_WRITE)
    async def cancel_run(run_id: str) -> dict[str, Any]:
        """Cancel a queued or running run."""
        return summarize_run(await tools.call("POST", f"/api/runs/{run_id}/cancel"))

    @mcp.tool(annotations=RUN)
    async def retry_run(
        run_id: str, jobs: list[str] | None = None, failed_only: bool = False, no_deps: bool | None = None
    ) -> dict[str, Any]:
        """
        Start a new run with the same source and options as `run_id`.

        Args:
            run_id: the run to repeat.
            jobs: rerun only these jobs (names or ids as listed by get_run); default: all.
            failed_only: rerun only the jobs that failed or were cancelled.
            no_deps: run them without the jobs they need (omit to keep the original run's setting).
        """
        body: dict[str, Any] = {"jobs": jobs or [], "failed_only": failed_only}
        if no_deps is not None:
            body["no_deps"] = no_deps
        return summarize_run(await tools.call("POST", f"/api/runs/{run_id}/retry", json=body))

    @mcp.tool(annotations=READ)
    async def get_repository(repository_id: str) -> dict[str, Any]:
        """Full configuration of one registered repository (branches, env, registries, skip_actions, scope_rules)."""
        return await tools.call("GET", f"/api/repositories/{repository_id}")

    @mcp.tool(annotations=WRITE)
    async def add_repository(
        url: str | None = None,
        path: str | None = None,
        name: str | None = None,
        branches: list[str] | None = None,
        follow_mode: Literal["branches", "commits"] | None = None,
        follow_authors: list[str] | None = None,
        auto_run: bool | None = None,
    ) -> dict[str, Any]:
        """
        Register a repository so OpenPipe can watch and run it. Give one of url (git) or path (server local root).

        Args:
            url: git URL (https or ssh).
            path: absolute directory below the server's allowed local roots.
            name: display name (default derived from the target).
            branches: branches to follow (default main; "*" = all).
            follow_mode: "branches" (a new commit on a followed branch) or "commits" (commits by follow_authors).
            follow_authors: author emails for follow_mode "commits".
            auto_run: start a run automatically for new commits.
        """
        options = {"url": url, "path": path, "name": name, "branches": branches, "follow_mode": follow_mode}
        options |= {"follow_authors": follow_authors, "auto_run": auto_run}
        body = {key: value for key, value in options.items() if value is not None}
        return await tools.call("POST", "/api/repositories", json=body)

    @mcp.tool(annotations=IDEMPOTENT_WRITE)
    async def update_repository(repository_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        """
        Change fields of a repository: name, url, path, branches, follow_mode, follow_authors, auto_run, workflows,
        event, env, env_commands, registries, skip_actions, scope_rules, scope_full_on. Only given keys change.
        """
        return await tools.call("PATCH", f"/api/repositories/{repository_id}", json=changes)

    @mcp.tool(annotations=DESTROY)
    async def remove_repository(repository_id: str) -> dict[str, Any]:
        """Unregister a repository (its past runs are kept)."""
        await tools.call("DELETE", f"/api/repositories/{repository_id}")
        return {"removed": repository_id}

    @mcp.tool(annotations=WRITE)
    async def sync_repository(repository_id: str) -> dict[str, Any]:
        """Fetch the repository now and queue runs for new commits on followed branches."""
        return await tools.call("POST", f"/api/repositories/{repository_id}/sync")

    @mcp.tool(annotations=READ)
    async def get_settings() -> list[dict[str, Any]]:
        """Every editable OpenPipe setting: key, group, value, default, locked (set by environment)."""
        data = await tools.call("GET", "/api/settings")
        keys = ("key", "group", "description", "value", "default", "locked", "restart_required")
        return [{key: field.get(key) for key in keys} for field in data["fields"]]

    @mcp.tool(annotations=IDEMPOTENT_WRITE)
    async def update_settings(changes: dict[str, Any]) -> dict[str, Any]:
        """Persist setting overrides as {"dotted.key": value}; fails for invalid values or locked settings."""
        data = await tools.call("PATCH", "/api/settings", json=changes)
        return {"changed": {key: field["value"] for field in data["fields"] if (key := field["key"]) in changes}}

    @mcp.tool(annotations=DESTROY)
    async def delete_run(run_id: str) -> dict[str, Any]:
        """Delete a finished run with its logs."""
        await tools.call("DELETE", f"/api/runs/{run_id}")
        return {"deleted": run_id}

    # Resources: readable context a client can attach without a tool call ---------------------------------------
    @mcp.resource("openpipe://repositories", mime_type="application/json")
    async def repositories_resource() -> str:
        """Return the registered repositories."""
        return json.dumps(await tools.call("GET", "/api/repositories"), indent=2)

    @mcp.resource("openpipe://repositories/{repository_id}", mime_type="application/json")
    async def repository_resource(repository_id: str) -> str:
        """One repository with its full configuration."""
        return json.dumps(await tools.call("GET", f"/api/repositories/{repository_id}"), indent=2)

    @mcp.resource("openpipe://runs/{run_id}", mime_type="application/json")
    async def run_resource(run_id: str) -> str:
        """Status and per-job status of a run."""
        return json.dumps(summarize_run(await tools.call("GET", f"/api/runs/{run_id}")), indent=2)

    @mcp.resource("openpipe://runs/{run_id}/logs", mime_type="text/plain")
    async def run_logs_resource(run_id: str) -> str:
        """Complete log of a run."""
        return "\n".join(await tools.tail(run_id, 0))

    @mcp.resource("openpipe://settings", mime_type="application/json")
    async def settings_resource() -> str:
        """Effective settings."""
        return json.dumps(await get_settings(), indent=2)

    # Prompts: ready-made workflows (slash commands in Claude Code) ---------------------------------------------
    @mcp.prompt()
    def run_ci_locally(path: str, job: str = "") -> str:
        """Run the project's CI pipeline locally with OpenPipe and report the result."""
        only = f" Run only the job `{job}`." if job else " Use detect_pipeline first and run the narrowest useful job."
        return (
            f"Use the OpenPipe tools to run the CI pipeline of `{path}` locally.{only} "
            "`path` must be absolute. Start with run_pipeline (wait_seconds=600). "
            "If it fails, read get_run_logs for the failing job and summarize the root cause. "
            "Do not change any code unless asked."
        )

    @mcp.prompt()
    def fix_failing_pipeline(run_id: str) -> str:
        """Diagnose a failed OpenPipe run, fix the code, and verify with a narrow re-run."""
        return (
            f"OpenPipe run `{run_id}` failed. Call get_run and get_run_logs (failing job only) to find the root "
            "cause, fix it in the working tree, then verify with run_pipeline on just the failing job (job=..., "
            "no_deps=true, or step_plans to run only the failing test). Repeat until it passes, then do one full run."
        )

    return mcp

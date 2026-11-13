# Usage

## UI

| Route | What it does |
| --- | --- |
| `/` | Dashboard: success rate, live active runs, 14-day chart |
| `/runs`, `/runs/:id` | Run list with filters; run detail with pipeline graph, steps and live logs |
| `/repositories` | Followed repositories, branches, follow mode, auto-run |
| `/explore` | Detect the pipeline of any path or URL, preview the graph and run it |
| `/debug` | Docker engine info, live containers (CPU, memory), charts of run duration and peak memory per run, disk usage and a RAM sizing hint |
| `/settings` | Every setting, grouped; environment-locked keys are read only |

The setup wizard appears while setup is incomplete (Docker, git, workspace, first repository). Skipping hides it for
the current page load; open it again from Settings or the command palette (`Ctrl/Cmd+K`).

### Choosing what runs

In a repository's form, **Detect from source** lists its workflow files (GitHub) or jobs (GitLab); toggle the ones to run. Nothing selected runs every workflow that matches the **event**. The event matters: a workflow whose jobs say `if: github.event_name == 'pull_request'` is skipped entirely for `push`. The run dialog has the same workflow and event pickers for one-off runs. A run where nothing executed logs a warning that says so.

### Resource use

Every run records CPU and memory of its containers (`docker stats`, every ~2 s): see the **Resources** card on the run page and the Debug tab. GitHub runs measure only their own containers (act labels them). GitLab runs measure the whole Docker engine, so run them one at a time for exact numbers. The Debug tab also shows OpenPipe's own memory (container cgroup) and a rough RAM need: OpenPipe + largest run peak x concurrent runs.

## CLI

Talks to a running server (`--api` or `OPENPIPE_API_URL`) except `serve` and the `--local` variants.

```text
openpipe serve [--host --port --reload]
openpipe detect <path|url> [--ref BRANCH] [--json]
openpipe run <path|url|repo-id> [--ref] [--workflow W] [--job J [--no-deps] [--skip-step NAME ...] [--step-command 'NAME=cmd' ...]] [--follow/--no-follow] [--local] [--upload/--no-upload]
openpipe runs list [--repo ID] [--status S] [--limit N] [--json]
openpipe runs show|logs|cancel <id>
openpipe runs retry <id> [--job J ...] [--failed]   # whole run, chosen jobs, or only the failed ones

# Run less than a whole job (GitHub workflows): drop steps, or replace what a step runs, for this run only
openpipe run . --job test --no-deps   # only `test`, not the jobs it needs
openpipe run . --job test --skip-step Coverage --step-command 'Unit tests=pytest tests/unit/test_x.py -q'
openpipe mcp [--api URL] [--token T]               # MCP server over stdio
openpipe repos list | add <url|path> [--branch B] [--follow-commits --author E] [--no-auto-run] | remove <id> | sync <id>
openpipe settings get [key] | set <key> <value>
openpipe system
```

`run --follow` exits `0` on success, `1` on failure and `2` on error or cancellation, so it works in scripts.

### Running local, unpushed work on a remote OpenPipe

`openpipe run .` against a server that cannot read your disk (Docker, another machine, the NixOS service) packs the
working tree (tracked + untracked files, `.gitignore` respected, no `.git` history) and uploads it: nothing has to be
committed or pushed and the repository does not need a remote. Set `OPENPIPE_API_URL` (and `OPENPIPE_API_TOKEN` when
the server has `security.api_token`). A path below the server's `paths.local_roots` is read directly instead; force
the upload with `--upload`. `paths.max_upload_mb` limits the unpacked size.

## MCP

AI agents and other MCP clients (Claude Code, Claude Desktop, Cursor, ...) can drive OpenPipe.

- **Tools**: `run_pipeline`, `get_run`, `list_runs`, `get_run_logs`, `cancel_run`, `retry_run`, `delete_run`,
  `detect_pipeline`, `list_repositories`, `get_repository`, `add_repository`, `update_repository`,
  `remove_repository`, `sync_repository`, `get_settings`, `update_settings`, `system_status`. Read-only tools are
  annotated `readOnlyHint`, destructive ones `destructiveHint`, so clients can auto-approve the safe ones.
  `run_pipeline`/`get_run` with `wait_seconds` send progress notifications while waiting.
- **Resources**: `openpipe://repositories`, `openpipe://repositories/{id}`, `openpipe://runs/{id}`,
  `openpipe://runs/{id}/logs`, `openpipe://settings` (attach with `@` in Claude Code).
- **Prompts** (slash commands in Claude Code, `/mcp__openpipe__run_ci_locally`): `run_ci_locally`,
  `fix_failing_pipeline`.

### Connect

- **stdio** (recommended; `run_pipeline(path=...)` uploads the local directory, so the server needs no access to your
  files):

  ```bash
  claude mcp add openpipe -e OPENPIPE_API_URL=http://localhost:1234 -e OPENPIPE_API_TOKEN=... -- openpipe mcp
  ```

  Any other client: `{"mcpServers": {"openpipe": {"command": "openpipe", "args": ["mcp"], "env": {"OPENPIPE_API_URL": "https://openpipe.lan", "OPENPIPE_API_TOKEN": "..."}}}}`.
- **HTTP**: `claude mcp add --transport http openpipe http://localhost:1234/mcp --header "Authorization: Bearer ..."`.
  Add the hostname to `security.allowed_hosts` (`OPENPIPE_SECURITY__ALLOWED_HOSTS='["openpipe.lan"]'`) unless it is
  localhost, and set `security.api_token`. Paths given to `run_pipeline` here must be below the server's `local_roots`.

## Authentication

Set `security.api_token` (env `OPENPIPE_SECURITY__API_TOKEN`, ideally via `just secrets-edit`) to require a bearer
token on `/api` and `/mcp`. Without it the service is open: only expose it on a trusted network.

Set `security.token_remote_only` (env `OPENPIPE_SECURITY__TOKEN_REMOTE_ONLY=true`) to skip the token for requests from
this machine addressed as `localhost`/`127.0.0.1`; remote clients, including a tailnet forward to the loopback port,
still need it. Not for setups where clients can choose the `Host` header.


## Just recipes

`just up|down|restart|logs|ps|shell|exec|cli|docker-inner|system|open|image` manage the container;
`just reset-state` wipes it (asks first). `just detect|run|runs|run-logs|repos|repo-add|act|gitlab-ci-local` use the
working tree and your local Docker. `just example-github|example-gitlab|examples|e2e` run the demos in
`examples/` (the GitLab demo includes a deliberately flaky job).

## HTTP API

Everything under `/api`, JSON errors `{"detail": "..."}`, live updates over SSE (`/api/events`,
`/api/runs/{id}/events`). Resource figures: `GET /api/runs/{id}/resources` and `GET /api/debug`. Interactive docs at `/docs`; the [design](../references/design/api/index.md) and the
generated [implemented spec](../references/integration/api/index.md) are in the reference section.

## Scoped runs (only what changed)

Give a repository `scope_rules` (API `PATCH /api/repositories/{id}`) and start the run with `--scope changed`
(`openpipe run . --scope changed`, MCP `run_pipeline(scope="changed")`, API `scope: "changed"`). OpenPipe lists the files
changed against the default branch (uncommitted and untracked ones included) and rewrites only the steps that have a
rule:

```json
{"scope_rules": [
  {"step": "just test-s", "command": "uv run pytest {files}",
   "files": ["tests/**/test_*.py"], "map": [{"pattern": "src/**/*.py", "to": "tests/small/test_{stem}.py"}]},
  {"step": "just lint", "command": "uv run ruff check {files}", "files": ["**/*.py"]}
]}
```

`step` is the step name (GitHub) or the exact one-line `script:` item (GitLab). Nothing selected for a step: it is
skipped. A changed lockfile, `pyproject.toml`, `conftest.py` or CI file (`scope_full_on`) forces a full run. Steps
can also read `$OPENPIPE_CHANGED_FILES`. A scoped run proves less than the full CI; the run log says what was scoped.

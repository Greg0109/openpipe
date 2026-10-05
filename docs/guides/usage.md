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
openpipe run <path|url|repo-id> [--ref] [--workflow W] [--job J] [--follow/--no-follow] [--local]
openpipe runs list [--repo ID] [--status S] [--limit N] [--json]
openpipe runs show|logs|cancel|retry <id>
openpipe repos list | add <url|path> [--branch B] [--follow-commits --author E] [--no-auto-run] | remove <id> | sync <id>
openpipe settings get [key] | set <key> <value>
openpipe system
```

`run --follow` exits `0` on success, `1` on failure and `2` on error or cancellation, so it works in scripts.

## Just recipes

`just up|down|restart|logs|ps|shell|exec|cli|docker-inner|system|open|image` manage the container;
`just reset-state` wipes it (asks first). `just detect|run|runs|run-logs|repos|repo-add|act|gitlab-ci-local` use the
working tree and your local Docker. `just example-github|example-gitlab|examples|e2e` run the demos in
`examples/` (the GitLab demo includes a deliberately flaky job).

## HTTP API

Everything under `/api`, JSON errors `{"detail": "..."}`, live updates over SSE (`/api/events`,
`/api/runs/{id}/events`). Resource figures: `GET /api/runs/{id}/resources` and `GET /api/debug`. Interactive docs at `/docs`; the [design](../references/design/api/index.md) and the
generated [implemented spec](../references/integration/api/index.md) are in the reference section.

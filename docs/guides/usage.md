# Usage

## UI

| Route | What it does |
| --- | --- |
| `/` | Dashboard: success rate, live active runs, 14-day chart |
| `/runs`, `/runs/:id` | Run list with filters; run detail with pipeline graph, steps and live logs |
| `/repositories` | Followed repositories, branches, follow mode, auto-run |
| `/explore` | Detect the pipeline of any path or URL, preview the graph and run it |
| `/settings` | Every setting, grouped; environment-locked keys are read only |

The setup wizard appears while setup is incomplete (Docker, git, workspace, first repository). Skipping hides it for
the current page load; open it again from Settings or the command palette (`Ctrl/Cmd+K`).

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
`/api/runs/{id}/events`). Interactive docs at `/docs`; the [design](../references/design/api/index.md) and the
generated [implemented spec](../references/integration/api/index.md) are in the reference section.

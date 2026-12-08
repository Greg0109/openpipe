# Configuration

Precedence, lowest to highest:

1. `settings.yml` defaults
2. `.env` and environment variables: `OPENPIPE_<SECTION>__<KEY>` (nested keys use `__`)
3. UI overrides (Settings page and setup wizard), stored in `<state_dir>/settings-overrides-<env>.json`

A key set through the environment is reported `locked` by `GET /api/settings` and cannot be changed in the UI.
`.env.example` lists every variable with its default.

| Variable | Default | Purpose |
| --- | --- | --- |
| `OPENPIPE_SERVICE__PORT` | `1234` | HTTP port |
| `OPENPIPE_SERVICE__FRONTEND_DIR` | image: built UI | Directory with the built React app (unset = API only) |
| `OPENPIPE_PATHS__DATA_DIR` | `.data` (image: `/data`, `nix run`: `~/.local/share/openpipe`) | Root of workspace and state |
| `OPENPIPE_PATHS__WORKSPACE_DIR` | `<data>/workspace` | Git checkouts |
| `OPENPIPE_PATHS__STATE_DIR` | `<data>/state` | SQLite db, run logs, overrides |
| `OPENPIPE_PATHS__LOCAL_ROOTS` | `["/projects"]` | Local pipelines must live under one of these |
| `OPENPIPE_DOCKER__MODE` | `auto` | `dind`, `socket` or `auto` |
| `OPENPIPE_DOCKER__HOST` | empty | `DOCKER_HOST` override |
| `OPENPIPE_DOCKERD_ARGS` | empty | Extra `dockerd` arguments (e.g. a registry mirror) |
| `OPENPIPE_RUNNER__MAX_CONCURRENT_RUNS` | `2` | Parallel runs; the rest queue |
| `OPENPIPE_RUNNER__RUN_TIMEOUT_MINUTES` | `60` | Hard timeout per run |
| `OPENPIPE_RUNNER__KEEP_RUNS` | `200` | Older runs and their logs are pruned |
| `OPENPIPE_RUNNER__ACT_PLATFORM_IMAGE` | `catthehacker/ubuntu:act-latest` | Image for `ubuntu-latest` |
| `OPENPIPE_GIT__TOKEN` | empty | GitHub token for private repositories (secret) |
| `OPENPIPE_GIT__USE_HOST_CREDENTIALS` | `true` | With no token, reuse the host's GitHub login: `GH_TOKEN`/`GITHUB_TOKEN`, `gh auth token` (after `gh auth login`), or git's credential helper for github.com |
| `OPENPIPE_WATCHER__ENABLED` | `true` | Poll followed repositories |
| `OPENPIPE_WATCHER__INTERVAL_SECONDS` | `60` | Poll interval |

The CLI talks to `OPENPIPE_API_URL` (default `http://localhost:1234`).

## Followed repositories

Each repository has a list of branches (`*` = all), a follow mode and `auto_run`:

- `branches`: run on every new commit on a followed branch.
- `commits`: run only for commits whose author name or email matches `follow_authors`, i.e. your own commits.

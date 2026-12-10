# Architecture & API contract

This document is the **single source of truth** shared by the backend (`src/openpipe`), the frontend (`frontend/`),
the CLI and the packaging (`flake.nix`, `docker/`). Change it first, then the code.

## 1. What OpenPipe does

OpenPipe runs GitHub Actions and GitLab CI pipelines locally, inside one container that can itself run containers.

```
 ┌──────────────── openpipe container (Nix-built OCI image) ─────────────────┐
 │  FastAPI (API + built React UI)   CLI `openpipe`   background services     │
 │        │                                   │                               │
 │        ├── SourceManager: git clone/fetch (GitHub URL) | read /projects/*  │
 │        ├── Detector: .github/workflows/*.yml | .gitlab-ci.yml              │
 │        ├── Runners:  act (GitHub)  |  gitlab-ci-local (GitLab)             │
 │        ├── RunManager: queue, concurrency, logs, job state, SSE events     │
 │        └── Watcher: polls followed repos/branches, triggers runs           │
 │                                   │                                        │
 │  dockerd (DinD, privileged)  ◄────┘  or host socket /var/run/docker.sock   │
 └────────────────────────────────────────────────────────────────────────────┘
 volumes: /data/workspace (checkouts)  /data/state (sqlite, logs, overrides)
          /var/lib/docker (DinD image cache)   /projects (local repos, bind mount)
```

### Runtime tools (all provided by Nix, both dev shell and image)

| Tool | Why |
| --- | --- |
| `git` | clone/fetch/checkout GitHub (any https/ssh git) URLs, `git ls-remote` for the watcher |
| `act` (nektos/act) | runs `.github/workflows` locally on Docker (`act --json` gives structured logs) ; every `ubuntu-*` `runs-on` label the workflows use is mapped (`-P`) to `runner.act_platform_image`, and a job act still skips as an "unsupported platform" fails the run instead of letting it pass green |
| `gitlab-ci-local` | runs `.gitlab-ci.yml` locally on Docker (`--list-json` gives the expanded job graph) |
| `docker` (client + `dockerd`, `containerd`, `runc`, `iptables`) | DinD engine, or client only against a mounted socket |
| `openssh`, `cacert`, `bash`, `coreutils`, `gnutar`, `gzip` | needed by act / gitlab-ci-local / git |

### Docker engine modes (`OPENPIPE_DOCKER__MODE`)

- `dind` (default in the image): the entrypoint starts `dockerd` in the container (needs `privileged: true`),
  storage on the `/var/lib/docker` volume so pulled images are cached between restarts.
- `socket`: use a mounted host socket (`/var/run/docker.sock`). Lighter, but jobs run as siblings on the host.
- `auto`: socket when `/var/run/docker.sock` exists and responds, otherwise start dockerd.

## 2. Settings (Dynaconf)

Precedence (lowest → highest): `settings.yml` → `.env` / environment (`OPENPIPE_…`, nested with `__`) →
**UI overrides** (`/data/state/settings-overrides-<env>.json`, written by the Settings page / setup wizard).
A key set by an environment variable is reported `locked: true` and cannot be edited in the UI.

```yaml
default:
  service:   {app_name, frontend_dir, host: 0.0.0.0, port: 1234}
  paths:
    data_dir: .data                 # image: /data
    workspace_dir: "@format {this.paths.data_dir}/workspace"   # git checkouts
    state_dir:     "@format {this.paths.data_dir}/state"       # sqlite db, run logs, overrides
    local_roots: ["/projects"]      # local paths must live under one of these (dev: also the repo parent)
  docker:
    mode: auto                      # auto | dind | socket
    host: ""                        # DOCKER_HOST override, e.g. unix:///var/run/docker.sock
  runner:
    paused: false                   # pause OpenPipe: enqueue (API/CLI/retry) answers 409, the watcher only records heads
    max_concurrent_runs: 2
    run_timeout_minutes: 60
    retries: 0                      # automatic reruns of a run that ended failed/error (not cancelled, not timed out); 0 = off
    retry_delay_seconds: 5          # wait before each automatic rerun
    keep_runs: 200                  # older runs (and their logs) are pruned
    act_platform_image: catthehacker/ubuntu:act-latest   # ubuntu-latest -> this image (act -P)
    node_for_containers: true                        # mount Node.js into jobs with a `container:` image
    node_version: "24.11.0"
    cache_dependencies: true                         # docker volumes openpipe-cache-* (pip, uv, poetry, npm, pnpm download caches) mounted into act job containers
    fail_fast: false         # cancel the run as soon as one job fails (remaining jobs -> cancelled, run -> failed)
    remap_busy_ports: true   # service `ports:` whose host port is taken are published on a free one (checkout copy rewritten)
    parallel_jobs: false     # jobs of one run at the same time (act --concurrent-jobs, gitlab-ci-local --concurrency). Off (=1)
                             # because workflows publish fixed host ports (postgres 5432, redis 6379) on one shared Docker daemon
    max_parallel_jobs: 0     # limit used when parallel_jobs is on; 0 = runner default (CPU count for act)
    act_extra_args: []
    gitlab_ci_local_extra_args: []
  git:
    token: ""                       # GitHub token for private repos; SECRET, env only or UI (masked)
    use_host_credentials: true      # token blank: reuse the host's GitHub login, first hit of GH_TOKEN/GITHUB_TOKEN,
                                    # `gh auth token`, `git credential fill` (github.com); never prompts, cached 5 min
                                    # (1 min when none); used for clones and as act's GITHUB_TOKEN
    user_name: OpenPipe
    user_email: openpipe@localhost
    clone_depth: 50
  cloud:                            # defaults for registry logins and `env_commands` (exported as AWS_PROFILE, ...)
    aws_profile: ""                 # AWS CLI profile, e.g. an SSO profile; "" = default credentials
    aws_region: ""                  # "" = detected (AWS_REGION, the workflow's aws-region, `aws configure get region`)
    aws_auto_credentials: true      # zero-config: when aws_profile is set or a workflow uses configure-aws-credentials, export the
                                    # host credentials into the run and skip that action; blank profile = AWS_PROFILE / only profile
    gcp_account: ""                 # gcloud account ("" = the active one)
    azure_subscription: ""          # az subscription id or name ("" = the default one)
    aws_source_dir: ""              # read-only mount of the host's ~/.aws (image: /host-aws); before every run its `config` and
                                    # newer `sso/cache/*` files are copied into $HOME/.aws so the CLI can refresh tokens
  watcher:
    enabled: true
    interval_seconds: 60
  setup:
    completed: false
  logging: {log_level, log_format}
```

## 3. Domain model

```ts
type Provider = "github" | "gitlab";
type SourceKind = "git" | "local";
type RunStatus = "queued" | "preparing" | "running" | "success" | "failed" | "skipped" | "cancelled" | "error";
type JobStatus = "pending" | "running" | "success" | "failed" | "skipped" | "cancelled";
type FollowMode = "branches" | "commits"; // commits = only trigger on commits by `follow_authors`

type RegistryProvider = "aws-codeartifact" | "gcp-artifact-registry" | "azure-artifacts";

interface RegistryLogin {
  provider: RegistryProvider;       // CLI used on the host: aws | gcloud | az
  variable: string;                 // env var that receives the token; default per provider:
                                    // CODEARTIFACT_TOKEN | GCP_ARTIFACT_TOKEN | AZURE_ARTIFACTS_TOKEN
  profile: string;                  // aws: --profile; gcp: account; azure: subscription. "" = `cloud.*` setting
  region: string;                   // aws only; "" = `cloud.aws_region`
  domain: string;                   // aws-codeartifact: domain (required)
  domain_owner: string;             // aws-codeartifact: 12-digit account id (required)
  export_credentials: boolean;      // aws only: also export the profile's credentials (AWS_ACCESS_KEY_ID, ...)
}


interface Repository {
  id: string;                // slug, e.g. "greg0109-openpipe"
  name: string;              // display name
  kind: SourceKind;
  url: string | null;        // git URL (kind=git)
  path: string | null;       // absolute path under a local root (kind=local)
  branches: string[];        // branches to follow; ["*"] = all remote branches
  follow_mode: FollowMode;
  follow_authors: string[];  // emails or names; used when follow_mode=commits
  auto_run: boolean;         // watcher triggers runs on new commits
  workflows: string[];       // which workflow files (github, e.g. "ci.yml") / jobs (gitlab) run; [] = all that match `event`
  event: string;             // act event, default "push"; jobs guarded by `if: github.event_name == ...` only run for that event
  env: Record<string, string>;      // extra variables passed to the pipeline (values never logged)
  env_commands: string[];    // shell commands run on the host before every run; stdout is parsed as dotenv
                             // (`KEY=value` / `export KEY=value`) and merged under `env` (static `env` wins).
                             // e.g. `aws configure export-credentials --profile p --format env`. A failing command logs a
                             // warning and the run continues; output values are never logged. Timeout 60 s each.
                             // When AWS credentials are exported, `cloud.aws_region` is also passed to the job as AWS_REGION/AWS_DEFAULT_REGION.
  scope_rules: {step: string; command: string; job?: string; files: string[]; map: {pattern: string; to: string}[]}[]; // see POST /api/runs `scope`
  scope_full_on: string[];   // globs whose change forces a full scoped run
  skip_actions: string[];    // `uses:` prefixes (e.g. "aws-actions/configure-aws-credentials") whose steps are removed from the
                             // run's private checkout copy of the GitHub workflows (never from the source repository). For steps
                             // that cannot work locally, like assuming an OIDC-only role; the credentials then come from
                             // `env_commands`/`registries`. A registry login with `export_credentials` skips the AWS
                             // configure-credentials action automatically. The run log lists what was skipped.
  registries: RegistryLogin[];      // package-registry logins: a token is fetched on the host before every run
  created_at: string; updated_at: string;
  last_checked_at: string | null;
  heads: Record<string, string>;    // branch -> last seen sha
}

interface PipelineJob {
  id: string;                // unique within pipeline ("build", "ci.yml/build")
  name: string;
  stage: string;             // gitlab stage, or github workflow name
  needs: string[];           // job ids
  image: string | null;
  steps: string[];           // step names / script lines (preview only)
  allow_failure: boolean;
  when: string | null;       // gitlab `when`, github `if`
}

interface PipelineDefinition {
  provider: Provider;
  files: string[];           // relative paths of the definition files
  workflows: { name: string; file: string; events: string[] }[];   // github only
  stages: string[];          // ordered; github: one per workflow
  jobs: PipelineJob[];
  warnings: string[];
}

interface CommitInfo { sha: string; short_sha: string; message: string; author: string; email: string; date: string }

interface Run {
  id: string;                // uuid4 hex
  number: number;            // incremental per repository (global for ad-hoc runs)
  repository_id: string | null;   // null = ad-hoc (CLI/API path or URL)
  source: { kind: SourceKind; url: string | null; path: string | null; ref: string | null; branch: string | null };
  commit: CommitInfo | null;
  provider: Provider;
  trigger: "manual" | "watcher" | "api" | "cli";
  status: RunStatus;
  jobs: RunJob[];
  workflow: string | null;   // limit to one workflow file / gitlab job
  no_deps: boolean;          // chosen job(s) ran WITHOUT their `needs:` (dependency jobs were not executed)
  created_at: string; started_at: string | null; finished_at: string | null;
  duration_seconds: number | null;
  error: string | null;
  resources: ResourceSummary | null;   // peak/avg CPU and memory sampled from `docker stats`
}

interface ResourceSummary { peak_memory_bytes: number; peak_cpu_percent: number; avg_cpu_percent: number; peak_containers: number; samples: number; scope: "run" | "engine" }
interface ResourceSample { t: number; cpu_percent: number; memory_bytes: number; containers: number }  // t = seconds into the run

interface RunJob {
  id: string; name: string; stage: string; needs: string[];
  status: JobStatus;
  started_at: string | null; finished_at: string | null; duration_seconds: number | null;
  steps: { name: string; status: JobStatus; duration_seconds: number | null }[];
}

interface LogLine { seq: number; ts: string; job: string | null; stream: "stdout" | "stderr" | "system"; text: string }
```

Persistence: SQLite (`state_dir/openpipe.db`, stdlib `sqlite3`), logs as JSON-lines files `state_dir/runs/<id>.log`.

## 4. HTTP API (all under `/api`, JSON, errors `{"detail": str}`)

| Method & path | Body / query | Returns |
| --- | --- | --- |
| `GET /alive` (no prefix) | | 204 |
| `GET /api/system` | | `{version, docker: {available, mode, version, error}, tools: {git, act, gitlab_ci_local: version or null}, workspace_dir, state_dir, local_roots, paused, host: {hostname, platform, cpu_count, memory_total_bytes, memory_available_bytes, load_average}, load: {running, queued, max_concurrent_runs}}`. `host`/`load` let a client using several instances (merger) tell them apart and send work to the least busy one; `load` is counted with cheap COUNT queries |
| `GET /api/setup/status` | | `{completed: bool, steps: {docker: bool, git: bool, workspace: bool, repositories: bool}}` |
| `GET /api/settings` | | `{fields: SettingsField[]}` |
| `PATCH /api/settings` | `{ "<dotted.key>": value, ... }` | `{fields: SettingsField[]}` (422 on invalid, 409 on locked) |
| `GET /api/repositories` | | `Repository[]` |
| `POST /api/repositories` | `RepositoryCreate` (Repository minus server fields) | `Repository` 201 |
| `GET/PATCH/DELETE /api/repositories/{id}` | partial | `Repository` / 204 |
| `POST /api/repositories/{id}/sync` | | `{branches: string[], heads: Record<string,string>}` (fetch now, list remote branches) |
| `GET /api/repositories/{id}/branches` | | `{name, sha, commit: CommitInfo}[]` |
| `GET /api/repositories/{id}/pipeline` | `?ref=` | `PipelineDefinition` |
| `POST /api/detect` | `{url?: str, path?: str, ref?: str}` | `PipelineDefinition` (clones to a temp checkout for urls) |
| `GET /api/runs` | `?repository_id=&status=&limit=50&offset=0` | `{items: Run[], total: int}` |
| `POST /api/runs` | `{repository_id?, url?, path?, ref?, branch?, patch?, workflow?, job?, jobs?, no_deps?, step_plans?, scope?, files?, event?, ignore_rules?}` | `Run` 202. `ignore_rules: true` (GitHub) removes the job-level `if:` from the run's throwaway workflow copy so no job is skipped by a repository rule; jobs that deploy or publish (key, name or reusable `uses:` matches `deploy|release|publish|promote|rollback|push`, `environment:`, or write `permissions`), conditions using `failure()`/`cancelled()` and a literal `if: false` keep theirs; a deploy/publish job that needs an unlocked job (directly or not) gets `if: false`, since it only ran because that job was skipped (when it cannot be edited, nothing in that workflow is unlocked); step-level `if:` and `on:` triggers are untouched; the log names both lists; `retry` keeps the flag. `no_deps: true` runs the chosen `job`/`jobs` without the jobs they `needs:` (GitHub: act cannot skip them, so the run's checkout copy of the workflow is cut to the chosen jobs with their `needs:` removed, one pass; GitLab: `--needs` is left off). Steps that read `needs.<job>.outputs` get empty values (the log warns). 422 without `job`, `jobs` or `workflow`. `branch` (display/filtering only) records which branch the run is about; it defaults to `ref` when `ref` is not a commit sha, and watcher runs set it to the followed branch, so `Run.source.branch` tells a client (merger) which pull request a sha run belongs to. `scope: "changed"` narrows the steps that have a repository `scope_rules` entry to the files changed in the checkout (merge base with `origin/HEAD`, plus uncommitted and untracked work): a rule `{step, command, job?, files?: glob[], map?: [{pattern, to}]}` replaces the step (GitHub: step name, GitLab: exact single-line `script:` item) by `command` with `{files}` = changed files matching `files` plus the existing files `map` points to (`{path} {dir} {name} {stem}`); nothing selected = the step echoes and passes. A changed file matching `scope_full_on` (default: lockfiles, `pyproject.toml`, `package.json`, `conftest.py`, CI files) forces a full run. `files: [path, ...]` (relative to the repository root) is the explicit variant: the same rules run on exactly those files instead of the git diff (`Run.scope = "files"`), `scope_full_on` is ignored, `OPENPIPE_CHANGED_FILES` holds them; 422 for an absolute path or `..`, and for `files` together with `scope: "changed"` (leave `scope` out); a file missing from the checkout fails the run naming it. Every scoped run exports `OPENPIPE_CHANGED_FILES` (newline separated) and sets `Run.scope` / `Run.scope_files`; the log says what was scoped. `step_plans` (GitHub only) edits the steps of chosen jobs for this run only: `[{job, skip?: string[], commands?: {step name: shell command}}]`, `job` as listed by detect (`ci.yml/test`; a bare job key searches every workflow), step names match case-insensitively; `skip` drops steps, `commands` replaces a step's `run:` (an action step cannot be replaced; the new command starts with `set -o pipefail` unless the step sets its own `shell:`, so `cmd | grep` fails when `cmd` does); setup steps stay. The edit is applied to the run's throwaway checkout copy, logged as `Step plan for <job>: ...`; an unknown job/step fails the run (`error`) naming the steps that exist; GitLab runs refuse it. `retry` does not carry plans. A run by `url` without `repository_id` uses the registered repository with the same URL (a git repository by its `url`, a local one by the `origin` of its checkout; compared without scheme, credentials, case, trailing `/` and `.git`; ssh and https forms match), so its `env`, `env_commands`, `registries` and default workflows apply. `repository_id` together with `path` runs that local checkout of the repository (a worktree, an agent's clone; `path` is validated against `paths.local_roots` like any local run) with the repository's settings: `env`, `env_commands`, `registries`, `skip_actions`, `scope_rules`/`scope_full_on` and default workflows |
| `GET /api/runs/{id}` | | `Run` |
| `POST /api/runs/upload` | multipart: `archive` (`tar.gz` of the working tree) + optional form fields `label, origin, repository_id, workflow, job, no_deps, step_plans (JSON), scope, files (repeatable), event, provider` | `Run` 202. Runs files that exist only on the client (uncommitted, unpushed, no shared disk): unpacked into `workspace/uploads/<id>` (safe `tar` `data` filter, `paths.max_upload_mb` limit), then snapshotted like a local path (`RunSource{kind: local, upload, label}`; no `.git` history). `origin` (the client's `git remote get-url origin`) selects the registered repository like a `url` run. The upload is kept for retries and deleted with the last run that uses it. 422 if unsafe/too large/no pipeline |
| `POST /api/runs/{id}/cancel` | | `Run` |
| `POST /api/runs/{id}/retry` | optional `{jobs?: string[], failed_only?: bool, no_deps?: bool}` | `Run` 202 (new run, same source). `no_deps` omitted = the run's own setting, true/false overrides it. `jobs` (ids or names of the run's jobs) or `failed_only` rerun only those jobs; 422 for an unknown job or when nothing failed |
| `DELETE /api/runs/{id}` | | 204 (409 while queued/running: cancel first) |
| `DELETE /api/runs` | `?repository_id=&status=` (both optional; `status` must be a finished one) | `{deleted: int}`: deletes the finished runs (success/failed/skipped/cancelled/error) matching the filters, with their logs and metrics; active runs are never touched |
| `GET /api/runs/{id}/logs` | `?job=&after=<seq>` | `LogLine[]` |
| `GET /api/runs/{id}/events` | SSE | events: `log` (LogLine), `run` (Run snapshot on every status/job change), `end` |
| `GET /api/runs/{id}/resources` | | `{summary: ResourceSummary \| null, samples: ResourceSample[], live: bool}`: containers sampled every ~2s while the run executes (GitHub runs: only the run's own labelled containers, `scope: run`; GitLab runs: the whole engine, `scope: engine`) |
| `GET /api/events` | SSE | global stream: `run` events for every run (dashboard live updates) |
| `GET /api/stats` | | `{total_runs, success_rate, avg_duration_seconds, running, queued, by_day: {date, success, failed}[] (14 days)}` |
| `GET /api/debug` | | `{engine: {version, os, cpus, memory_total_bytes, containers, images, ...}, disk: {type,total,active,size_bytes,reclaimable_bytes}[], containers: {id,name,cpu_percent,memory_bytes,memory_limit_bytes,run_id,image}[], host: {cpu_count, load_avg, process_rss_bytes, cgroup_memory_bytes, ...}, runs: Run[] (last 40), totals: {avg/p95 duration, avg queue, avg/max peak memory}}` for the Debug page |
| `POST /mcp` (outside `/api`) | MCP JSON-RPC (streamable HTTP, stateless, JSON responses) | Tools: `system_status, list_repositories, get_repository, add_repository, update_repository, remove_repository, sync_repository, get_settings, update_settings, detect_pipeline, run_pipeline (path\|url\|repository_id, workflow, job, step_plans, scope, event, wait_seconds, log_lines), get_run, list_runs, get_run_logs, cancel_run, retry_run (jobs, failed_only), delete_run`; every tool carries `ToolAnnotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`) so clients can auto-approve reads. Resources: `openpipe://repositories`, `openpipe://repositories/{id}`, `openpipe://runs/{id}`, `openpipe://runs/{id}/logs`, `openpipe://settings`. Prompts: `run_ci_locally(path)`, `fix_failing_pipeline(run_id)`. Waiting tools (`run_pipeline`/`get_run` with `wait_seconds`) send MCP progress notifications (one per status change) so clients do not time out. Every tool calls the HTTP API above in-process, so the API stays the single implementation. Host/Origin check (DNS rebinding): localhost plus `security.allowed_hosts` |
| `GET /api/fs/browse` | `?path=` | `{path, parent, entries: {name, path, is_dir, has_pipeline}[]}` restricted to `local_roots` |

```ts
interface SettingsField {
  key: string;              // dotted, e.g. "runner.max_concurrent_runs"
  group: string;            // "Docker" | "Runner" | "Git" | "Watcher" | "Paths" | "Interface"
  label: string; description: string;
  type: "string" | "int" | "bool" | "select" | "password" | "list" | "map";
  value: unknown;           // password values are returned as "" with `is_set: true`
  default: unknown;
  options?: string[]; min?: number; max?: number; unit?: string;
  locked: boolean;          // set via environment variable
  is_set?: boolean;
  restart_required?: boolean;
}
```

**Authentication**: when `security.api_token` is set (env `OPENPIPE_SECURITY__API_TOKEN`, secret), every `/api/*` and `/mcp` request needs `Authorization: Bearer <token>` (or `X-OpenPipe-Token`; `?token=` is accepted on `.../events` only because `EventSource` cannot set headers). Otherwise 401 `{detail}` with `WWW-Authenticate: Bearer`. `GET /alive` and the UI assets stay public; the UI asks for the token on the first 401 and keeps it in `localStorage`. With `security.token_remote_only` (default off) requests from this machine addressed as localhost skip the token: loopback peer, loopback `Host`, no `Forwarded`/`X-Forwarded-*`/`X-Real-IP` header (a proxy or tailnet forward to 127.0.0.1 has a loopback peer but its own `Host`, so it still needs the token; do not enable it where clients can choose the Host header). Unset token (default): no authentication, rely on network isolation.

## 5. CLI (`openpipe`, Typer)

Talks to a running server (`--api` / `OPENPIPE_API_URL`, default `http://localhost:1234`; token from `OPENPIPE_API_TOKEN`). `run <path>` uploads the working tree (uncommitted and untracked files, `.gitignore` respected) unless the server can read the path itself (below its `local_roots`) or `--no-upload`; `--upload` forces it. Except `serve`,
`detect --local` and `run --local` which work in-process.

```
openpipe serve [--host --port --reload]
openpipe detect <path|url> [--ref BRANCH] [--json]
openpipe run <path|url|repo-id> [--ref BRANCH] [--workflow W] [--job J] [--follow/--no-follow] [--local] [--upload/--no-upload]
openpipe runs list [--repo ID] [--status S] [--limit N] [--json]
openpipe runs show <id> | logs <id> [--follow] [--job J] | cancel <id> | retry <id> [--job J ...] [--failed]
openpipe mcp [--api URL] [--token T]   # MCP over stdio; a local path is uploaded to the server
openpipe repos list | add <url|path> [--branch B ...] [--follow-commits --author E ...] [--no-auto-run] | remove <id> | sync <id>
openpipe settings get [key] | set <key> <value>
openpipe system            # docker/tool health
```
Exit code of `run --follow` = 0 on success/skipped, 1 on failed, 2 on error/cancelled.

## 6. Frontend routes

`/` dashboard · `/runs/:id` run detail (pipeline graph + live logs) · `/repositories` · `/repositories/:id` ·
`/explore` (detect a path/URL, preview the graph, run it) · `/debug` (Docker engine, live containers, run duration and memory charts, sizing hint) · `/settings` · setup wizard overlay when
`GET /api/setup/status` → `completed: false` (dismissible per tab, reappears on reload, like merger).

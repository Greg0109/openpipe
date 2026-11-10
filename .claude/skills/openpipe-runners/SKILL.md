---
name: openpipe-runners
description: How OpenPipe executes pipelines - act and gitlab-ci-local runners, output parsers, run manager, sources, Docker engine detection. Use when changing how runs are started, parsed, queued or logged.
---

# Runners and run lifecycle

| Module | Role |
| --- | --- |
| `src/openpipe/pipelines/` | Detect and parse `.github/workflows/*.yml` and `.gitlab-ci.yml` into `PipelineDefinition` |
| `src/openpipe/runners/base.py` | `Runner` protocol and the events a runner emits (job/step status, log lines) |
| `src/openpipe/runners/act.py` | GitHub: `act --json`, `ubuntu-latest` mapped to `runner.act_platform_image` |
| `src/openpipe/runners/gitlab_ci_local.py` | GitLab: `gitlab-ci-local --list-json` and its log format |
| `src/openpipe/runners/process.py`, `cleanup.py` | Subprocess streaming with timeout/terminate; leftover container cleanup |
| `src/openpipe/runners/pull_request.py` | `pull_request` events: act has no PR, so a synthetic payload (`--eventpath`: head = checkout HEAD, base = merge-base with `origin/HEAD`) is written; for workflows using `dorny/paths-filter` the run also gets `--bind`, a blank `GITHUB_TOKEN` (no API call for the fake PR, paths-filter falls back to `git diff`) and a temporary standalone `.git` (`standalone_git`, restored afterwards) |
| `src/openpipe/workflow_steps.py` | Edits the run's throwaway checkout copy: `skip_actions` (remove steps by `uses:`) and per-run `step_plans` (`edit_job_steps`/`apply_step_plans`: skip steps by name, replace a step's `run:` with a command; unknown names fail the run listing the real steps) |
| `src/openpipe/sources.py` | Clone/fetch (git, token aware), local snapshots, path safety under `local_roots` |
| `src/openpipe/run_manager.py` | Queue, concurrency, cancel, timeout, pruning, crash recovery, event bus fan-out |
| `src/openpipe/metrics.py` | `ResourceSampler` (docker stats per run: label `openpipe.run=<id>` for act, whole engine for gitlab-ci-local), `MetricsStore` (`<state>/runs/<id>.metrics.json`), `docker info`/`system df`/host figures for `GET /api/debug` |
| `src/openpipe/docker_engine.py` | dind / socket / auto detection reported by `GET /api/system` |

## Conventions

- Parsers are tested against **real captured output** (`tests/small/test_runner_parsers.py`); capture new samples instead of guessing formats.
- Runner execution is tested with fake binaries (`tests/medium/test_runners_exec.py`); use `FakeRunner` from `tests/fakes.py` for manager/API tests. Nothing in `just test` needs Docker.
- gitlab-ci-local needs the rsync shim from `flake.nix` (rsync 3.5.0 breaks its process substitution).
- Real end-to-end: `just example-github`, `just example-gitlab`, `just e2e` (need a Docker daemon).

- `Cannot read properties of undefined (reading 'number')` from `dorny/paths-filter`: a `pull_request` run without event payload (fixed by `runners/pull_request.py`; `--bind` needs a Docker daemon sharing the host filesystem).
- `cannot start 'act'` / `required_tools_missing` in the server log: the API was started outside the Nix dev shell (act, gitlab-ci-local, docker, git and the cloud CLIs come from `runtimeTools` in `flake.nix`). `just serve` wraps itself in `nix develop` and fails fast when a tool is missing; `missing_tools()` (docker_engine.py) logs it at startup.
- A run where every job is skipped (e.g. wrong `event` for `if: github.event_name == ...`) still exits 0; the manager logs a warning. Tests use `FakeRunner(outcome="skipped")`; inject a fake sampler via `run_manager.sampler_factory`.

## Troubleshooting

- `docker.available: false` in `just system` -> daemon not running or wrong `OPENPIPE_DOCKER__MODE`.
- AWS is automatic (`cloud.aws_auto_credentials`, on by default): a run whose workflows use `aws-actions/configure-aws-credentials` (or with `cloud.aws_profile` set) gets host credentials via `aws configure export-credentials`; blank profile/region are detected (`detect_aws_profile`/`detect_aws_region`) and the action is skipped. Needs a valid login on the host (`aws sso login`).
- `runner.paused` (UI Pause button, `openpipe pause|resume`): `RunManager.enqueue` raises 409; the watcher only records heads while paused.
- `failed to read input: inappropriate ioctl for device` in a run log: act prompted for a secret because a `-s NAME` had an empty value (an env command/registry returned nothing). OpenPipe now skips empty values and warns `empty variable(s) from env commands`; fix the command (e.g. no valid `aws sso login` on that host).
- `runner.fail_fast` (default off): `RunManager._fail_fast` cancels the runner task when a job reports `failed`; unfinished jobs become `cancelled`, the run `failed`.
- `runner.remap_busy_ports` (default on, GitHub): `port_remap.remap_ports_in_checkout` rewrites service `ports: H:C` whose host port is taken (local bind check + `docker ps`) to a free port and `localhost:H` references (inside that job) with it. A port already published by an earlier job of the run counts as taken, since act starts independent jobs together.
- Jobs of one run clash on fixed service ports (`ports: - 5432:5432`: "port is already allocated") -> `runner.parallel_jobs` (default off = one job at a time; `runner.max_parallel_jobs` caps it when on; act `--concurrent-jobs`, gitlab-ci-local `--concurrency`).
- Several jobs chosen from one GitHub workflow = ONE act pass: `ActRunner._merge_passes` cuts the file in the run's checkout copy to the chosen jobs + their `needs:` closure (`workflow_steps.job_closure`/`keep_jobs`) and runs it without `-j`, so shared gate/setup jobs run once, not once per `-j` pass.
- Runs stuck in `queued` -> `runner.max_concurrent_runs`, or another run of the same repository/path is active: `RunManager._origin_lock` serialises them because act names job containers `act-<workflow>-<job>-<hash>` (overlap = exit 137, `RWLayer ... is unexpectedly nil`).
- `no_deps` (API `POST /runs`/upload/retry, CLI `--no-deps`, MCP, UI run dialog + run page checkbox) runs the chosen job(s) without their `needs:`. act cannot skip them, so `ActRunner._merge_passes(no_deps=True)` cuts the checkout copy of the workflow to the chosen jobs and drops their `needs:` (`workflow_steps.keep_jobs(drop_needs=True)`); gitlab-ci-local just omits `--needs`. It needs a job (422 otherwise); retries inherit it unless overridden.
- Standalone cut (act) also rewrites `needs.<job>.result` to `'success'` (`workflow_steps.assume_needs_succeeded`) so step-level conditions do not skip the job. `files` (API/CLI `--file`/MCP; `scope: "files"`) runs the `scope_rules` steps on exactly those files (`scope.explicit_files`, no git diff, `scope_full_on` ignored).

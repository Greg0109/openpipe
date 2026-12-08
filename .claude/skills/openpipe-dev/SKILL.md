---
name: openpipe-dev
description: Develop OpenPipe - project layout, conventions, tests, linting and the just commands to use. Use for any coding, testing, debugging or refactoring task in this repository.
---

# OpenPipe - development guide

OpenPipe runs GitHub Actions (act) and GitLab CI (gitlab-ci-local) pipelines locally in one DinD-capable image, with a React UI, HTTP API and `openpipe` CLI. Contract: `docs/references/design/architecture.md` (change it first). History and status: `PROGRESS.md`.

Project type: **fullstack**. Python 3.13. Works on Linux and macOS, x86_64 and arm64.

## Layout

| Path | What lives there |
| --- | --- |
| `src/openpipe/` | Application code |
| `src/openpipe/logging_config.py` | Logging on the stdlib `logging` module (`configure_logging`) |
| `src/openpipe/app.py` | FastAPI app factory, lifespan, SPA static mount (`SPAStaticFiles`) |
| `src/openpipe/api/` | Routers: `deps.py`, `detect.py`, `events.py`, `fs.py`, `repositories.py`, `runs.py`, `settings.py`, `setup.py`, `stats.py`, `system.py`, `debug.py` (see `openpipe-api`) |
| `src/openpipe/run_manager.py`, `watcher.py`, `services.py` | Run queue/cancel/timeout/pruning, branch/author watcher, service container |
| `src/openpipe/db.py`, `models.py`, `events.py`, `logs.py`, `errors.py` | SQLite store, pydantic models, event bus, run log files, errors |
| `src/openpipe/settings_store.py`, `sources.py`, `docker_engine.py` | UI-overridable settings, git/local sources, Docker engine detection |
| `src/openpipe/pipelines/`, `src/openpipe/runners/` | Pipeline parsers; act / gitlab-ci-local runners (see `openpipe-runners`) |
| `src/openpipe/host_credentials.py` | `HostGithubToken`: `git.token`, or when blank (and `git.use_host_credentials`) the host's GitHub login: `GH_TOKEN`/`GITHUB_TOKEN`, `gh auth token`, `git credential fill`; never prompts, cached; used by `SourceManager.github_token()` for github.com clones and by `RunManager` as act's `GITHUB_TOKEN`. Tests set `git.use_host_credentials: False` in `tests/conftest.py` |
| `src/openpipe/env_commands.py` | Per-repo `registries` (AWS CodeArtifact / Google Artifact Registry / Azure Artifacts tokens via `aws`/`gcloud`/`az`, defaults from `cloud.*` settings) and `env_commands`: host shell commands (e.g. `aws configure export-credentials`) whose dotenv output feeds the run env (`awscli2`, `google-cloud-sdk`, `azure-cli` come from Nix) |
| `src/openpipe/workflow_steps.py` | Per-repo `skip_actions`: removes steps by `uses:` prefix (e.g. `aws-actions/configure-aws-credentials`, which cannot assume an OIDC-only role locally) from the run's checkout copy (a step with an `id` becomes a no-op step keeping id/name/if, so `steps.<id>` references still resolve for actionlint); skipped automatically when a registry login exports AWS credentials |
| `src/openpipe/scope.py` | Scoped runs (`scope: changed`): `changed_files` (git diff against the merge base + untracked), `plan_scope`/`select_files`/`glob_match`; per-repo `scope_rules` replace a step's command with `{files}` (GitHub step name, GitLab script line via `workflow_steps.replace_script_lines`), applied by `RunManager._apply_scope`; also CLI `--scope changed`, MCP `run_pipeline(scope)` |
| `src/openpipe/uploads.py` | Run work that exists only on the client: `pack_tree` (tracked + untracked, ignore-aware `tar.gz`), `git_origin`, server-side `UploadStore` (safe unpack, size cap, `workspace/uploads/<id>`); used by `POST /api/runs/upload`, `openpipe run`, MCP |
| `src/openpipe/mcp_server.py` | MCP server (`mcp` SDK): tools (annotated read-only/destructive), resources (`openpipe://...`) and prompts wrap the HTTP API through an `httpx.AsyncClient`; mounted at `/mcp` in `app.py` (in-process ASGI client) and served over stdio by `openpipe mcp` (`package_local=True` uploads local paths) |
| `src/openpipe/dependency_cache.py` | `cache_mounts`: docker volumes `openpipe-cache-*` (pip, uv, poetry, npm, pnpm download caches, root paths) mounted into act job containers: `container:` jobs via `node_runtime.add_container_options_in_checkout` (act ignores `--container-options` there), others via `RunRequest.container_options`; setting `runner.cache_dependencies` |
| `src/openpipe/node_runtime.py` | Downloads/mounts a Node.js binary into job containers (act) |
| `src/openpipe/metrics.py` | Resource sampling (docker stats), engine/host figures (see `openpipe-runners`) |
| `src/openpipe/cli.py` | Typer CLI `openpipe` |
| `examples/`, `docker/` | Demo pipelines; Dockerfile, entrypoint, compose files |
| `src/openpipe/config/` | Dynaconf settings (`settings.yml`, env `OPENPIPE_ENV`) |
| `frontend/` | Vite + React + TypeScript app (npm, Biome, Vitest) |
| `tests/small`, `tests/medium`, `tests/large` | Unit, BDD (pytest-bdd) and deployed-system tests |
| `docs/` | MkDocs Material documentation |
| `flake.nix` | Nix: dev shell, build, OCI image, checks |
| `Justfile` | Every task. Run `just --list` |

## Daily workflow

```bash
just setup          # once: .env, uv.lock, virtualenv, frontend deps
just dev            # API + Vite dev server
just test           # all tests
just check          # format + lint
just security       # bandit (source code)
just audit          # dependency + system + secret audits (Python, frontend, Nix, trivy, gitleaks)
just docs           # build documentation
```

## OpenPipe recipes

| Goal | Recipe |
| --- | --- |
| Container lifecycle | `just up`, `just down`, `just restart`, `just ps`, `just logs`, `just shell`, `just exec <cmd>`, `just open`, `just image` |
| Inside the container | `just aws-login <profile>` (SSO device-code login, no browser callback), `just aws-login-host <profile> [--use-device-code]` (host login; `.envrc` `load_aws_auth` fetches CodeArtifact tokens via `DIRENV_AWS_*` (defaults = kronis sploro/kronis-python, override in `.env`), offers login on a TTY), `just cli <args>`, `just docker-inner <args>`, `just system` |
| Wipe state | `just reset-state`, `just reset-state-local`, `just prune-runner-cache` (all ask first) |
| Local CLI (needs `just dev` for API commands) | `just openpipe`, `just detect <path>`, `just run <path>`, `just runs`, `just run-logs <id>`, `just repos`, `just repo-add <url>` |
| Runner tools from the Nix shell | `just act`, `just gitlab-ci-local` |
| Secrets (sops + age, `secrets/secrets.env`) | `just secrets-init` (once), `just secrets-edit`, `just secrets-run <cmd>`, `just secrets-updatekeys`, `just secrets-check` (pre-commit: fails on plaintext) - see `docs/guides/secrets.md` |
| Keep project current | `just autoupdate` (template, Nix inputs, uv.lock, frontend lock in the working tree), `just autoupdate-pr` (branch + pull request, weekly CI job) - see `docs/guides/autoupdate.md` |
| Deploy to the NixOS service (gnixosw only) | `just deploy`, `just deploy-all`, `just deploy-apply`, `just deploy-build`, `just deploy-status`, `just deploy-logs`, `just deploy-restart`, `just deploy-rollback`: see `openpipe-nixos-deployment` |
| Demos and smoke test | `just example-github`, `just example-gitlab`, `just examples`, `just e2e` (needs a Docker daemon; `_example` is the shared helper) |

## Conventions

- **Logging**: use `logging.getLogger(__name__)`; pass context with `extra={"key": value}`. Never `print`. Never add a third-party logging library without discussing it.
- **Style**: ruff with `select = ["ALL"]`, line length 120. Fix with `just lint --fix`.
- **Tests**: small = pure unit tests, no I/O. Medium = in-process API tests described in Gherkin `.feature` files. Large = against a deployed system. Keep coverage >= 90% (`just coverage`).
- **Commits**: conventional commits; versions via `just version-bump PATCH|MINOR|MAJOR`.
- **Auth**: optional `security.api_token` (`app.py` middleware: bearer on `/api` and `/mcp`; `?token=` only on `.../events`). Tests use `services.settings.patch({...})`; MCP tests set `client.base_url = "http://localhost"` because `/mcp` checks the Host header (`security.allowed_hosts`).
- **Secrets**: only through environment variables / `.env` (never committed, gitleaks runs on pre-push). Shared/server secrets live encrypted in `secrets/secrets.env` (`just secrets-edit`); never commit plaintext.

## Rules for Claude

1. Run `just lint` and `just test` before reporting work as done; run `just audit` after changing any dependency or `flake.nix`.
2. Use `just` recipes, not raw `uv`/`npm`/`nix` commands, when a recipe exists.
3. After adding features, recipes or dependencies run `just skills-check` and update the skills (see `skill-maintainer`).

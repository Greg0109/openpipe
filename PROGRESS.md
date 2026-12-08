# OpenPipe progress log

Started 2026-10-05 on `main` (private remote: github.com/greg0109/openpipe). This file lets anyone, human or agent,
pick the work up again without the original chat. **Read it top to bottom before doing anything**, then append to
the Log. Don't rewrite history above it.

- **Plan / contract:** [`docs/references/design/architecture.md`](docs/references/design/architecture.md). It is the
  single source of truth for the API, data model, settings, CLI and UI routes.
- **The ask (from the user):** a single Docker image that runs Docker inside itself and runs GitHub Actions and
  GitLab CI pipelines, from a local path (shared volume) or a GitHub URL plus branch. It needs a premium React UI,
  an HTTP API and a CLI. Everything comes from Nix (system packages, Python, npm). Settings use Dynaconf, `.env` and
  docker-compose environment variables. There is a settings UI with followed repos and branches, and an option to
  follow only your own commits. Plus a setup wizard like the one in `../merger`, a thoroughly documented README and
  Justfile recipes for everything.

## Rules

- Every commit is a logical, working milestone (lint and tests pass for the area). Use conventional commit messages
  that explain *what* was done and *why*.
- **Every commit also updates this file:** tick or adjust the workstream checklist and append a Log entry with the
  date, the area, what changed, what's next, and the commit subject. Commit PROGRESS.md *in the same commit* as the
  code.
- Parallel agents share one working tree. Each stages only its own paths plus PROGRESS.md (`git commit -- <paths>
  PROGRESS.md`). Never use `git add -A`. Edit only your own workstream lines here and **append** to the Log, re-reading
  the file right before you edit it.
- Nix flakes only see git-tracked files, so `git add` new files before running `nix build`.

## Workstreams

Legend: `[ ]` todo · `[~]` in progress · `[x]` done

### Backend: `src/`, `tests/`, `pyproject.toml`, `uv.lock`
- [x] Settings store (Dynaconf + UI overrides, env-locked keys)
- [x] SQLite store + models
- [x] Docker engine detection
- [x] Sources: git clone/worktrees, local snapshots, path safety
- [x] Pipeline detection/parsing (GitHub, GitLab)
- [x] Runners: act, gitlab-ci-local (real output formats verified)
- [x] Run manager (queue, cancel, timeout, SSE, pruning)
- [x] Watcher (branches / my commits)
- [x] API routers + OpenAPI design doc
- [x] CLI (`openpipe`)
- [~] Tests (≥90% coverage, 95% reached) + end-to-end smoke (smoke pending)

### Frontend: `frontend/`
- [x] Design system + app shell (`Shell`, `CommandPalette`, theme, `styles/`; lint, build and tests pass)
- [x] Dashboard (`DashboardPage`, `DailyChart`; lint, build and tests pass)
- [x] Runs list + run detail (`RunsPage`, `RunDetailPage`, `PipelineGraph`, `LogViewer`, `lib/ansi.ts`, `lib/graph.ts`; lint, build and tests pass)
- [x] Repositories + Explore (`RepositoriesPage`, detail, dialog, `FolderPicker`, `ExplorePage`; lint, build and tests pass)
- [x] Settings (schema driven: `SettingsPage`, `fieldControls`; lint, build and tests pass)
- [x] Setup wizard (merger style: `SetupGate`, `SetupWizard`, `steps.ts`; lint, build and tests pass)
- [x] Mock demo mode (`src/mock/`) · [x] tests (19: `lib/`, StatusPill, App smoke on the mock API)

### Packaging & docs: `flake.nix`, `docker/`, `Justfile`, `README.md`, `docs/`, `examples/`, CI
- [x] Nix runtime tools, CLI/entrypoint packages, DinD-capable OCI image (`f9b4fc3`)
- [x] Dockerfile (Nix inside Docker, verified), docker-compose (example + dev)
- [x] Example pipelines (`examples/`, verified with act + gitlab-ci-local); rsync shim for gitlab-ci-local (flake)
- [x] Justfile recipes (grouped; compose lifecycle, local CLI, examples, e2e; e2e/example recipes need the backend CLI/API to verify)
- [x] README + docs (README, guides/usage, guides/configuration, OpenAPI design)
- [x] CI (e2e job added; macos-13 -> macos-15-intel)

### Orchestrator (main session)
- [x] Architecture contract, git repo + remote, CLAUDE.md pointer
- [x] Integration pass (backend ↔ frontend), `just lint`/`test`/`docs` green. Still open: `just audit` (needs network scanners) and the Docker-backed `just e2e` (no Docker daemon was available)
- [x] Update `.claude/skills` + `just skills-snapshot` (new `openpipe-runners` skill)

## Log

- **2026-10-05 · orchestrator:** wrote the architecture contract and started three agents in parallel (backend,
  frontend, packaging) with strict file ownership. Ran `git init` and created the private GitHub repo.
  Commits: `53c9d17` (template + contract), `31b424f` (CLAUDE.md pointer).
- **2026-10-05 · packaging:** Nix runtime tools, CLI/entrypoint packages and a DinD-capable OCI image (`f9b4fc3`).
- **2026-10-05 · orchestrator:** added this PROGRESS.md and told every agent to update it with each commit.
- **2026-10-05 · backend:** settings store, models, sqlite+log store, docker detection, sources, pipeline parsers, act/gitlab-ci-local runners and parsers (tested against real captured output, 53 small tests). Found: nixpkgs rsync 3.5.0 breaks gitlab-ci-local (`--exclude-from=<(...)` -> needs an rsync shim, see report). Next: run manager, watcher, API, CLI (`feat(backend): core domain modules`)
- **2026-10-05 · packaging:** Nix-based `docker/Dockerfile` (nixos/nix builds `.#rootfs`, closure copied into scratch; hadolint clean, verified dockerd + inner `docker run` + /alive in the built image) and `.dockerignore`. Next: compose files, examples, Justfile (`build(docker): Nix-based Dockerfile`)
- **2026-10-05 · packaging:** compose example (privileged DinD, volumes, healthcheck, socket mode notes) + dev compose, `examples/` (github + gitlab demos, run OK with act/gitlab-ci-local), flake `rsyncShim` fixing gitlab-ci-local with rsync 3.5.0 (process-substitution fds). Next: Justfile (`feat(docker): compose files, examples and rsync shim`)
- **2026-10-05 · backend:** run manager (queue, cancel, timeout, pruning, recovery, event bus), watcher, services container, all API routers incl. SSE, app factory; 35 BDD scenarios with a FakeRunner. Next: watcher/source/manager edge tests, CLI, OpenAPI doc, real e2e smoke (`feat(backend): run manager, watcher and HTTP API`)
- **2026-10-05 · orchestrator:** emergency WIP snapshot before a machine shutdown: committed every agent's uncommitted work as is (it may be mid-edit and not lint-clean). To resume, read this file, then continue the unticked workstreams above.
- **2026-10-05 · orchestrator:** progress audit of all agents (tree clean, everything is on `origin/main`).
  Backend: core, run manager, watcher and API are committed (`247c7aa`). Still to do: CLI, OpenAPI design doc,
  watcher/git integration tests, coverage, end-to-end smoke. Frontend: every screen is drafted (only in the
  `86f1081` WIP snapshot). Still to do: lint, build, tests, visual checks, then proper commits. Packaging: Nix
  image, Dockerfile, compose and examples are done. Still to do: Justfile recipes, README and docs (nothing changed
  there yet), CI. Orchestrator next: integration pass, then skills.
- **2026-10-05 · packaging:** Justfile: every recipe now has a `[group]`; added up/down/restart/logs/ps/shell/exec/cli/docker-inner/system/open/image, reset-state(+local)/prune-runner-cache (confirm), openpipe/detect/run/runs/run-logs/repos/repo-add/act/gitlab-ci-local, example-github/gitlab/examples, e2e. Verified compose recipes against the Nix image. Next: README + docs, CI (`feat(just): openpipe recipes`)
- **2026-10-05 · backend:** `openpipe` CLI (serve/detect/run/runs/repos/settings/system, SSE follow, `--local`), console script entry point, CLI + watcher tests. Next: git-integration/edge tests for coverage >=90%, OpenAPI design doc, real e2e smoke (`feat(backend): openpipe CLI`)
- **2026-10-05 · packaging:** `.env.example` documents every variable; fixed `.gitignore` (`lib/` ignored `frontend/src/lib/`, so the frontend build could not see it; now `/lib/`). NOTE for frontend: `frontend/src/lib/` is untracked, commit it. Next: README + docs (`build: fix .gitignore, document all env vars`)
- **2026-10-05 · backend:** tests for git sources, watcher flow, run manager edge cases, runners via fake binaries, API extras (144 tests, 95% coverage); bandit clean. Next: OpenAPI design doc, real e2e smoke with act + gitlab-ci-local (`test(backend): integration tests and security fixes`)
- **2026-10-05 · frontend:** `frontend/src/lib/` (theme, ansi, format, logs, graph, status) had never been committed (old `.gitignore` ate it) and was lost, so the build failed. Rewrote it from its call sites; `just frontend-build`, `frontend-lint` and `frontend-test` (19 tests) pass. Next: real backend + UI integration check, OpenAPI doc, README/docs, CI, skills (`feat(frontend): restore lib modules, add tests`)
- **2026-10-05 · backend:** integration pass found that reloading a UI deep link (`/runs`, `/settings`) returned 404 because `StaticFiles` had no SPA fallback. Added `SPAStaticFiles` (index.html for extensionless non-API paths) plus a test. Docker daemon was not running on this machine, so real act/gitlab-ci-local runs could not be re-verified here (`just e2e` still needs a Docker host). Next: docs, CI, skills (`fix(backend): serve index.html for client-side routes`)
- **2026-10-05 · packaging/docs:** rewrote README for the real product, added `docs/guides/usage.md` and `configuration.md` (the compose file already linked to it), generated the OpenAPI design spec from the implemented API, fixed a mkdocs strict-mode warning. `just docs` builds clean. Next: CI, skills (`docs: README, usage and configuration guides, OpenAPI design`)
- **2026-10-05 · orchestrator:** CI gets an `e2e` job (Nix image + `just e2e` on a Docker runner) that gates the release. Skills rewritten (dev, api, frontend, deps, new runners), `just skills-verify` is clean; mapped httpx/react-query/react-router to existing skills in `scripts/skills_sync.py`. `just lint`, `test` (95% coverage, 19 frontend tests), `security`, `docs` pass. **Remaining for a human with Docker:** run `just image && just e2e` once (CI will also do it) and fix anything the real act/gitlab-ci-local runs show. (`ci: add e2e job; docs: refresh skills`)
- **2026-10-06 · backend:** investigated the `fred` run that "didn't run": not the Docker socket (dind works). Its jobs are all `if: github.event_name == 'pull_request'` but the repo event was `push`, so act skipped everything and the run showed success. Now logs a warning when no job ran. The author filter only matched commit name/email, so `greg0109` (GitHub login) never matched: it now also matches the noreply-email login and the email local part. Added per-run resource sampling (`metrics.py`, `docker stats`, peaks stored on the run, samples in `<state>/runs/<id>.metrics.json`), `GET /api/runs/{id}/resources` and `GET /api/debug`. Fixed flaky tests (poll loops without sleep, stale logging handler noise). (`feat(backend): run resource metrics, debug endpoint, skipped-run warning, wider author match`)
- **2026-10-06 · frontend:** new Debug tab (`/debug`: engine KPIs, live containers, memory/CPU history, run duration and peak-memory charts, sizing hint, disk usage), Resources card on the run page, hand-made `LineChart`/`BarChart`. Repository form and run dialog get a workflow-file/job picker (Detect from source) and an event selector. Mock API covers the new endpoints. (`feat(frontend): debug tab, resource charts, workflow and event picker`)
- **2026-12-08 · backend:** `POST /api/runs` accepts `repository_id` together with `path`: the local checkout at `path` (validated against `paths.local_roots`) runs with the repository's settings (env, registries, scope rules, default workflows). Lets Forge run per-ticket clones with real scope rules. Commit: `feat(runs): run a checkout of a registered repository with its settings`.

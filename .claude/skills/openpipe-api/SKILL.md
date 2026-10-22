---
name: openpipe-api
description: Add or change HTTP endpoints of OpenPipe (FastAPI) - routers, settings, SSE, OpenAPI design-first docs and BDD tests. Use for any change under src/openpipe/api.
---

# API development

- App: `src/openpipe/app.py` (`create_app`). Routers live in `src/openpipe/api/` and are combined by `build_router()` under `/api`; `GET /alive` is the health check. The built UI is mounted last at `/` with a SPA fallback. Dependencies (services container) come from `api/deps.py`.
- Contract: `docs/references/design/architecture.md` section 4 and `docs/references/design/api/openapi-design.yml` (design first). `just docs` regenerates the implemented spec.
- Settings: `src/openpipe/config/settings.yml` (Dynaconf), env `OPENPIPE_SECTION__KEY`; UI overrides via `settings_store.py` (locked keys return 409).
- Errors are `{"detail": str}` (validation errors are flattened to one string).
- Tests: Gherkin in `tests/medium/*.feature` + steps in `test_*.py` (pytest-bdd); extras in `tests/medium/test_api_extras.py`; `tests/fakes.py` has `FakeRunner`.
- Logging: `logging.getLogger(__name__)`, `logger.info("event_name", extra={...})`.

## Routes (all under `/api`)

| Router | Routes |
| --- | --- |
| `system.py`, `setup.py`, `settings.py` | `GET /system`, `GET /setup/status`, `GET`/`PATCH /settings` |
| `repositories.py` | `GET`/`POST /repositories`, `GET`/`PATCH`/`DELETE /repositories/{repo_id}`, `POST .../sync`, `GET .../branches`, `GET .../pipeline` |
| `detect.py` | `POST /detect` |
| `runs.py` | `GET`/`POST`/`DELETE /runs` (POST body also takes `no_deps` (chosen job(s) without their `needs:`; also a form field of upload and a field of retry) and `scope: "changed"` (see `scope.py`, repository `scope_rules`/`scope_full_on`), `jobs` and `step_plans`: per-job `{job, skip, commands}` step edits for this run only, GitHub workflows, applied by `workflow_steps.apply_step_plans`; also the `step_plans` JSON form field of `/runs/upload`, the CLI `--skip-step/--step-command` and MCP `run_pipeline(step_plans)`; DELETE = clear finished history, filters `repository_id`, `status`) (a `url` run adopts the registered repository with the same URL: its env, env_commands, registries), `GET`/`DELETE /runs/{run_id}`, `POST /runs/upload` (multipart `tar.gz` of a client working tree, see `uploads.py`), `POST .../cancel`, `POST .../retry` (optional `{jobs, failed_only}` reruns only some jobs), `GET .../logs` |
| `mcp_server.py` (mounted in `app.py`) | `POST /mcp` MCP tools over the same API; auth: `security.api_token` bearer for `/api` and `/mcp` |
| `events.py` | SSE: `GET /events` (global `run` events), `GET /runs/{run_id}/events` (`log`, `run`, `end`) |
| `stats.py`, `fs.py` | `GET /stats`, `GET /fs/browse` (restricted to `paths.local_roots`) |
| `debug.py` | `GET /debug` (engine, disk, live containers, host, recent runs and totals); plus `GET /runs/{run_id}/resources` in `runs.py` |

Full list: `GET /repositories/{repo_id}/branches`, `GET /repositories/{repo_id}/pipeline`, `POST /repositories/{repo_id}/sync`, `GET /runs/{run_id}/logs`, `POST /runs/{run_id}/cancel`, `POST /runs/{run_id}/retry`, `POST /runs/upload`, `GET /debug`, `GET /runs/{run_id}/resources`.

## Checklist for a new endpoint

1. Update `architecture.md` + `openapi-design.yml` -> 2. feature file -> 3. router + model -> 4. `just test` -> 5. `just lint` -> 6. `just docs` -> 7. mirror it in `frontend/src/api/` -> 8. `just skills-check`.

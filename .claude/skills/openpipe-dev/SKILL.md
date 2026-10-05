---
name: openpipe-dev
description: Develop OpenPipe - project layout, conventions, tests, linting and the just commands to use. Use for any coding, testing, debugging or refactoring task in this repository.
---

# OpenPipe - development guide

Run your Github/Gitlab CI/CD Pipelines locally with ease!

Project type: **fullstack**. Python 3.13. Works on Linux and macOS, x86_64 and arm64.

## Layout

| Path | What lives there |
| --- | --- |
| `src/openpipe/` | Application code |
| `src/openpipe/logging_config.py` | Logging on the stdlib `logging` module (`configure_logging`) |
| `src/openpipe/app.py` | FastAPI application, routes, lifespan |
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

## Conventions

- **Logging**: use `logging.getLogger(__name__)`; pass context with `extra={"key": value}`. Never `print`. Never add a third-party logging library without discussing it.
- **Style**: ruff with `select = ["ALL"]`, line length 120. Fix with `just lint --fix`.
- **Tests**: small = pure unit tests, no I/O. Medium = in-process API tests described in Gherkin `.feature` files. Large = against a deployed system. Keep coverage >= 90% (`just coverage`).
- **Commits**: conventional commits; versions via `just version-bump PATCH|MINOR|MAJOR`.
- **Secrets**: only through environment variables / `.env` (never committed, gitleaks runs on pre-push).

## Rules for Claude

1. Run `just lint` and `just test` before reporting work as done; run `just audit` after changing any dependency or `flake.nix`.
2. Use `just` recipes, not raw `uv`/`npm`/`nix` commands, when a recipe exists.
3. After adding features, recipes or dependencies run `just skills-check` and update the skills (see `skill-maintainer`).

# OpenPipe

Run your GitHub Actions and GitLab CI pipelines locally with ease.

[![CI](https://github.com/greg0109/openpipe/actions/workflows/ci.yml/badge.svg)](https://github.com/greg0109/openpipe/actions)

OpenPipe is **one Docker image** that runs Docker inside itself (DinD) and executes your pipelines with
[`act`](https://github.com/nektos/act) (GitHub Actions) and
[`gitlab-ci-local`](https://github.com/firecow/gitlab-ci-local) (GitLab CI). Point it at a folder you have on disk or
at a GitHub URL plus branch, then drive it from a React UI, an HTTP API or the `openpipe` CLI.

- **Pipeline graph and live logs** per run (ANSI colours, search, collapsible groups, 50k+ lines stay smooth).
- **Follow repositories**: pick branches (or all of them), or only react to **your own commits**; the watcher
  triggers runs automatically.
- **Settings UI** and a **setup wizard**; every setting is also available as an environment variable.
- **Everything from Nix**: system packages, Python and Node. The image is reproducible.
- Linux and macOS, x86_64 and arm64.

## Quickstart (Docker)

```bash
cp .env.example .env     # optional: tokens, ports, docker mode
just image               # build the image with Nix and load it (or: just docker-build)
just up                  # docker compose up -d
just open                # http://localhost:1234, the setup wizard walks you through the rest
```

Your local repositories are mounted at `/projects` (default: the parent folder of this checkout; change it with
`OPENPIPE_PROJECTS_DIR`). Try the bundled demos:

```bash
just example-github container     # runs examples/github-actions-demo inside the container
just example-gitlab container
just e2e                          # image up, /alive, system health, both demos
```

Docker engine modes: `dind` (default, needs `privileged: true`, caches images in a volume), `socket` (mount the host
socket, lighter but jobs run as siblings on the host) and `auto`. See
[Docker and deployment](docs/guides/docker-and-deployment.md).

## CLI

```bash
openpipe detect examples/gitlab-ci-demo              # what would run?
openpipe run examples/github-actions-demo --follow   # run it and stream the logs (exit 0/1/2)
openpipe repos add https://github.com/me/app --branch main --branch develop
openpipe repos add ~/code/app --follow-commits --author me@example.com
openpipe runs list --status failed
openpipe runs logs <id> --follow
openpipe system                                      # docker and tool health
```

Inside the container: `just cli runs list`. From a checkout: `just openpipe runs list`, `just run <path>`,
`just detect <path>` (these use your local Docker). The full command reference is in the
[usage guide](docs/guides/usage.md).

## Configuration

Settings come from `settings.yml`, then `.env` / environment (`OPENPIPE_<SECTION>__<KEY>`), then UI overrides.
Keys set by the environment are shown locked in the UI. Every variable is documented in
[`.env.example`](.env.example) and in the [configuration guide](docs/guides/configuration.md).

## Development

Only [Nix](https://nixos.org/download) (flakes) and `git` are required; the dev shell provides Python, `uv`, `just`,
Node and all linters and scanners.

```bash
nix develop            # or: direnv allow
just setup             # .env, .venv, frontend dependencies
just dev               # API :1234 + Vite :5173 (proxies /api)
VITE_MOCK_API=1 just frontend-dev   # UI with an in-memory mock API, no backend needed
just check             # format + lint (ruff, Biome)
just test              # backend (pytest, 95% coverage) + frontend (Vitest)
just audit             # bandit, pip-audit, npm audit, vulnix, gitleaks, trivy
just nix-check         # flake checks: build + tests
just docs-serve        # documentation site
```

| Concern | Tool |
| --- | --- |
| System packages, reproducible builds | Nix flake (`flake.nix`) |
| Python | uv (`uv.lock`), FastAPI, Dynaconf, stdlib `logging`, SQLite |
| Frontend | Vite + React + TypeScript + TanStack Query, Biome, Vitest |
| Tasks | just (`just --list`) |
| Delivery | Nix and Docker OCI images, GitHub Actions |

The design lives in [`docs/references/design/architecture.md`](docs/references/design/architecture.md): change it
first, then the code. Progress and history: [`PROGRESS.md`](PROGRESS.md). More in
[CONTRIBUTING.md](CONTRIBUTING.md).

## Security notes

- DinD needs `privileged: true`; use socket mode if you prefer not to grant that (jobs then share the host engine).
- Local paths are restricted to `paths.local_roots`; the folder browser cannot leave them.
- Git tokens are write-only in the API and UI (returned masked) and never logged. There is no authentication: bind
  OpenPipe to localhost or put it behind a reverse proxy you trust.

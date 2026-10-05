# OpenPipe

Run your Github/Gitlab CI/CD Pipelines locally with ease!

[![CI](https://github.com/greg0109/openpipe/actions/workflows/ci.yml/badge.svg)](https://github.com/greg0109/openpipe/actions)

- Documentation: [greg0109/openpipe](https://greg0109/openpipe)
- Project type: **fullstack** | Python 3.13 | Linux & macOS, x86_64 & arm64

## Stack

| Concern | Tool |
| --- | --- |
| System packages and reproducible builds | [Nix](https://nixos.org) flake (`flake.nix`) |
| Python dependencies | [uv](https://docs.astral.sh/uv/) (`uv.lock`) |
| Frontend | Vite + React + TypeScript, npm provided by Nix |
| Service | FastAPI, Dynaconf settings, stdlib `logging` |
| Tasks | [just](https://github.com/casey/just) (`just --list`) |
| Quality | ruff, bandit, pip-audit, vulnix, trivy, gitleaks, pytest + pytest-bdd, Biome, Vitest |
| Delivery | Docker and Nix OCI images, GitHub Actions |
| AI assistance | self-maintaining Claude Code skills (`.claude/`) |

## Prerequisites

**Only [Nix](https://nixos.org/download) with flakes** (e.g. the [Determinate installer](https://install.determinate.systems/)) and `git`. The dev shell provides Python, `uv`, `just`, `copier`, Node and npm and all linters/scanners. [direnv](https://direnv.net) + nix-direnv are optional and enter the shell automatically.
Without Nix you can install `uv` + `just` + Node/npm yourself (no reproducible builds).

## Quickstart

```bash
git init . --initial-branch=main && git add .   # flakes only see tracked files
nix develop         # shell with just, uv, copier, linters...  (or: direnv allow)
just setup          # .env, uv.lock, .venv, frontend deps
direnv allow        # optional: auto-activate the Nix shell
just test
just dev            # API :1234 + Vite :5173
just nix-build      # reproducible build
```

## Common tasks

```bash
just check                 # format + lint
just coverage              # tests with coverage
just docs                  # build documentation

just env-add <pkg>         # Python dependency (uv)
just frontend-add <pkg>    # frontend dependency (npm via Nix)
just nix-update            # bump Nix inputs (system packages, toolchains)
just nix-check             # flake checks: build + tests
just audit                 # security audit: Python, frontend, Nix closure, secrets, filesystem

just docker-build          # portable image
just nix-docker-load       # Nix-built image

just template-status       # newer project template available?
just template-update       # pull template improvements (copier)
just ci-switch gitlab      # move between GitHub Actions / GitLab CI
just skills-check          # are the Claude skills still accurate?
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

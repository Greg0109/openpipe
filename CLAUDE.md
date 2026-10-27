# OpenPipe

Run your Github/Gitlab CI/CD Pipelines locally with ease!

Type: fullstack | Python 3.13 | Nix + uv + npm | Linux & macOS (x86_64, arm64)

- Tasks: always through `just` (`just --list`). Do not call `pip`, `npm`, `nix-env` directly.
- Dependencies: Nix = system packages, uv = Python, npm (from Nix) = frontend. See skill `openpipe-deps`.
- Logging: stdlib `logging` only.
- Architecture & API contract (the build plan, source of truth for backend, frontend, CLI and packaging):
  `docs/references/design/architecture.md`. Change it first, then the code.

## Skills (`.claude/skills/`)

| Skill | Use for |
| --- | --- |
| **`/project <task>`** | **start here**: investigate, research docs, plan, execute, verify, update skills; routes to the others |
| `openpipe-dev` | coding, tests, conventions |
| `openpipe-deps` | adding/updating dependencies |
| `openpipe-nix` | flake, builds, OCI image |
| `openpipe-release` | versions, Docker, native service, CI, deploy |
| `openpipe-nixos-deployment` | `just deploy*` on gnixosw: deploy, status, logs, rollback |
| `openpipe-template` | updating from the copier template |
| `openpipe-api` | endpoints, settings, OpenAPI |
| `openpipe-frontend` | React/Vite UI |
| `skill-maintainer` | keeping these skills current |

**Skills are maintained, not static.** When a session starts with a "Claude skills need attention" report, or after you
change recipes, dependencies, routes, modules, `flake.nix` or CI, follow `skill-maintainer`: update/create skills,
then `just skills-snapshot`.

## Supply Chain

- Flake inputs: only commits at least 7 days old. Always update through `scripts/nix_update_aged.py` (wired into the just update recipes), never bare `nix flake update`. First-party git inputs are exempt.
- Python: `exclude-newer = "7 days"` in `pyproject.toml` `[tool.uv]`. Do not remove or bypass it.
- npm: `min-release-age=10` in each `.npmrc` (needs npm 11.10+). Do not remove or bypass it.

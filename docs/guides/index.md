# Guides

Practical, task oriented guides for working on **OpenPipe**.

!!! abstract "The stack in one picture"

    | Concern | Tool | Source of truth |
    | --- | --- | --- |
    | System packages, toolchains, reproducible builds | **Nix** (flakes) | `flake.nix`, `flake.lock` |
    | Python dependencies | **uv** | `pyproject.toml`, `uv.lock` |
    | Frontend dependencies | **npm** (provided by Nix) | `frontend/package.json`, `frontend/package-lock.json` |
    | Every task | **just** | `Justfile` |
    | Environment activation | **direnv** | `.envrc` |
    | Shipping | **Docker** and **Nix** OCI images | `docker/Dockerfile`, `flake.nix` |

Project type: **fullstack**. Supported on Linux and macOS, x86_64 and arm64 (Apple Silicon).

## Where to go next

- **[Usage](usage.md)** - UI, CLI, just recipes and API
- **[Configuration](configuration.md)** - settings, environment variables, followed repositories
- **[Getting started](getting-started.md)** - from `copier copy` to a running project
- **[Dependencies](dependencies.md)** - what goes into Nix, uv and npm
- **[Nix](nix.md)** - dev shell, builds, checks, updates
- **[Docker and deployment](docker-and-deployment.md)** - two ways to build the same image
- **[Native service](service.md)** - run it with systemd / launchd through Nix modules
- **[Secrets](secrets.md)** - sops + age
- **[Security](security.md)** - audit Python, frontend and system dependencies
- **[Platforms](platforms.md)** - Linux, macOS, x86_64, arm64
- **[Continuous integration](ci.md)** - pipelines and switching provider
- **[Template updates](template-updates.md)** - pull upstream improvements
- **[Autoupdate](autoupdate.md)** - scheduled update requests
- **[Claude skills](claude-skills.md)** - self-maintaining AI assistant context

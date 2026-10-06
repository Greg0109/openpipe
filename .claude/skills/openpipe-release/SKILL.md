---
name: openpipe-release
description: Build, version, release and deploy OpenPipe with uv, Docker and Nix - version bumps, images, CI pipelines, multi-architecture builds.
---

# Release and deployment

1. `just test && just lint && just audit && just nix-check` (and `just audit-image`)
2. `just version-bump PATCH|MINOR|MAJOR` (commitizen bumps `pyproject.toml` and the frontend version, creates the tag `vX.Y.Z`)
3. Push the tag; CI (github) builds and publishes.

## Artifacts

| Artifact | Command | Notes |
| --- | --- | --- |
| Docker image (portable) | `just docker-build` | multi-stage, includes the built frontend |
| Multi-arch image | `just docker-build-multiarch` | linux/amd64 + linux/arm64 via buildx |
| Nix-built OCI image | `just nix-docker-load` | bit-reproducible |
| Nix package | `just nix-build` | `result/bin/openpipe-server` |

## Deploying the service

The container listens on port 1234, health endpoint `GET /alive` (204). Select the settings environment with `OPENPIPE_ENV=prod` (JSON logs). Example compose file: `docker/docker-compose.example.yml`.

Native service (next to Docker): import `nixosModules.default` / `darwinModules.default` from the flake on the host and set `services.openpipe.enable = true` (see `docs/guides/service.md`).

## Platforms

Everything must work on Linux and macOS, x86_64 and arm64. Do not add steps that assume GNU-only tools (use `sed -i.bak`, avoid `cp --parents`, `readlink -f`).

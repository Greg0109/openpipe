# Docker and deployment

Two ways to build the same service image. Pick per environment.

| | Docker (`docker/Dockerfile`) | Nix (`packages.docker`) |
| --- | --- | --- |
| Command | `just docker-build` | `just nix-docker-load` |
| Needs | Docker | Nix (+ Linux builder on macOS) |
| Reproducible | layer cache | bit-for-bit |
| Multi-arch | `just docker-build-multiarch` | build on each arch |
| Includes frontend | yes | yes |

## Running

```bash
just docker-build
docker run -p 1234:1234 openpipe:0.1.0
curl -i localhost:1234/alive        # 204
```

Environment: `OPENPIPE_ENV=prod` selects the `prod` block of `settings.yml` (JSON logs). Any setting can be overridden with `OPENPIPE_SECTION__KEY`.

The built frontend is served by FastAPI from `OPENPIPE_SERVICE__FRONTEND_DIR`, set automatically in both images, so one container serves API and UI.

## Releasing

`just version-bump MINOR` tags `vX.Y.Z`; the GitHub Actions pipeline builds a multi-arch image and pushes it to the registry.

## Compose

`docker/docker-compose.example.yml` is a starting point for a deployment; `just docker-start` / `just docker-stop` manage all `docker/docker-compose.*.yml` files, and `just docker-shell` opens a dev container.

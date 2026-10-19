---
name: openpipe-nix
description: Work with the Nix flake of OpenPipe - dev shell, reproducible builds, flake checks, OCI image, updating inputs, and fixing Nix build errors on Linux and macOS (x86_64 and arm64).
---

# Nix in OpenPipe

`flake.nix` uses flake-parts + uv2nix. Supported systems: `x86_64-linux`, `aarch64-linux`, `x86_64-darwin`, `aarch64-darwin` (Apple Silicon, including arm64e).

| Goal | Command |
| --- | --- |
| Dev shell | `just nix-shell` (or direnv: `use flake`) |
| Build | `just nix-build` (`just nix-build venv`, `just nix-build frontend`) |
| Run | `just nix-run` |
| All checks (build + tests) | `just nix-check` |
| Format / lint `.nix` | `just nix-fmt` / `just nix-lint` |
| Update inputs | `just nix-update` or `just nix-update nixpkgs` |
| OCI image | `just image` (streams `.#docker-stream` into `docker load`, ~1 min after a code change); `just nix-docker-build` / `just nix-docker-load` build the tarball `.#docker` (slow: re-tars and compresses every layer; use for push) |
| Secrets (sops + age) | `just secrets-init` / `secrets-edit` / `secrets-run <cmd>` / `secrets-updatekeys` / `secrets-check` |
| Host platform | `just platform-info` |

## How it fits together

- The Python environment is built from `uv.lock` (uv2nix). `just env-lock` must have produced `uv.lock` and it must be `git add`-ed.
- The frontend is built from `frontend/package-lock.json` with `importNpmLock`; every package is fetched by its integrity hash from the lockfile (no extra hash to maintain).
- `packages.docker` builds a layered OCI image. On macOS it is built for the matching Linux system and needs a Linux builder (`nix.linux-builder` in nix-darwin, or a remote builder).
- `nixosModules.default` and `darwinModules.default` (`nix/*.nix`) run the service natively (systemd / launchd) next to Docker: options `services.openpipe.*`, see `docs/guides/service.md`. Host and port come from `OPENPIPE_HOST` / `OPENPIPE_PORT`.
- Secrets live in `secrets/secrets.env` (sops + age, `.sops.yaml`); the service modules decrypt it with sops-nix (`secretsFile`). Never commit plaintext; see `docs/guides/secrets.md`.
- The dev shell sets `UV_PYTHON` to the Nix interpreter and `UV_PYTHON_DOWNLOADS=never`; uv keeps managing `.venv`.
- Keep rebuilds small: the project's own source is `projectSource` (a `lib.fileset` of `pyproject.toml`, `uv.lock`, `README.md`, `LICENSE`, `src/`), applied through an overlay on the `openpipe` package, so edits to docs, tests, the frontend, the Justfile or the skills do not rebuild the package, env, server wrapper or image. `checks.tests` uses only the `dev` dependency group (no mkdocs `docs` group) plus `git`. Add a new input to the fileset when the build starts needing another file. Check what would build with `nix build .#<attr> --dry-run`.

## Troubleshooting

- *"path ... is not tracked by Git"* / missing file: `git add` it.
- *`uv.lock` missing or stale*: `just env-lock`; verify with `just nix-lock-check`.
- *sdist build fails*: add the missing build inputs in the `overlay` section of `flake.nix`.
- *frontend build fails after a dependency change*: `git add` and commit the updated `frontend/package-lock.json`.
- Do not use `nix-env`/channels; everything is flake based.

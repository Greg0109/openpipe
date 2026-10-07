# Nix

`flake.nix` ([flake-parts](https://flake.parts) + [uv2nix](https://github.com/pyproject-nix/uv2nix)) exposes:

| Output | Purpose | Command |
| --- | --- | --- |
| `devShells.default` | reproducible toolchain | `just nix-shell` / direnv |
| `packages.default` | the project | `just nix-build` |
| `packages.venv` | Python runtime environment | `just nix-build venv` |
| `packages.frontend` | built Vite bundle | `just nix-build frontend` |
| `packages.docker` | OCI image (compressed tarball, for push) | `just nix-docker-load` |
| `packages.docker-stream` | same image as a streaming script, much faster to rebuild and load | `just image` |
| `nixosModules.default` / `darwinModules.default` | run as systemd / launchd service | [Native service](service.md) |
| `checks` | build + tests | `just nix-check` |
| `formatter` | nixfmt | `just nix-fmt` |

## Everyday

```bash
just nix-update               # bump every input (nixpkgs, uv2nix...)
just nix-update nixpkgs       # bump a single input
just nix-lint                 # nixfmt, statix, deadnix
just nix-info                 # outputs + pinned inputs
just platform-info            # which of the four systems am I on?
```

!!! warning "Flakes only see tracked files"

    New files must be `git add`-ed before Nix can see them.

## How the dev shell and uv cooperate

The shell exports `UV_PYTHON` (the Nix interpreter) and `UV_PYTHON_DOWNLOADS=never`; uv still creates `.venv` and installs from `uv.lock`. So `uv run`, your IDE and `just` behave as usual while the interpreter is pinned by `flake.lock`.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `path '...' is not tracked by Git` | `git add` the file |
| `uv.lock` missing / out of date | `just env-lock`, `just nix-lock-check` |
| frontend build fails after `just frontend-add` | commit the updated `frontend/package-lock.json` (and `git add` it) |
| sdist build fails | add build inputs in the flake `overlay` |

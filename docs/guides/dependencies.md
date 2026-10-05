# Dependencies

Dependencies are split by **who is best at managing them**. There are no global `pip`, `npm`, `pyenv` or `conda` steps.

| Kind | Owner | Add | Update | Lockfile |
| --- | --- | --- | --- | --- |
| System packages (`libpq`, `ffmpeg`, `just`, `gitleaks`...) | Nix | edit `flake.nix` | `just nix-update` | `flake.lock` |
| Python packages | uv | `just env-add <pkg>` | `just env-update` | `uv.lock` |
| Frontend packages | npm via Nix | `just frontend-add <pkg>` | `just frontend-update` | `frontend/package-lock.json` |

## Python (uv)

```bash
just env-add httpx                 # runtime dependency
just env-add --group dev pytest-mock
just env-update                    # upgrade everything
just env-update httpx              # upgrade one package
```

`uv.lock` is also what Nix builds from ([uv2nix](https://github.com/pyproject-nix/uv2nix)): the same versions run on your laptop, in CI and in the image. After any change run `just nix-lock-check`.

!!! tip "Packages that compile from source"

    Most wheels just work. If a dependency only ships an sdist, add a fix-up in the `overlay` section of `flake.nix` (extra `nativeBuildInputs`).

## System packages (Nix)

Add the package to `devTools` in `flake.nix` for the dev shell, and to the build inputs when the runtime needs it. Find names with `nix search nixpkgs <name>`.

## Frontend: the npm alternative

The npm ecosystem is still the best source of UI libraries, so the template does not avoid it - it **removes the global toolchain**: Node and npm come from Nix, the lockfile pins every package, and Nix fetches and builds the bundle reproducibly (`importNpmLock`: every package is fetched by the integrity hash already in `package-lock.json`, so there is nothing extra to maintain).

```bash
just frontend-add react-router-dom
just frontend-test && just nix-build frontend
```

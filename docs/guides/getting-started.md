# Getting started

## Prerequisites

**On Linux, Nix is the only thing you need to install.** Everything else - Python 3.13, `uv`, `just`, `copier`, `git-lfs`, linters, the security scanners, Node and npm - comes from the Nix dev shell.

=== "Nix only (recommended)"

    1. Install Nix with flakes enabled: [Determinate installer](https://install.determinate.systems/) (flakes on by default). With a stock Nix add `experimental-features = nix-command flakes` to `nix.conf`.
    2. `git` (flakes only see git-tracked files). Nix can lend it: `nix shell nixpkgs#git`.
    3. Enter the shell: `nix develop`. Optional: [direnv](https://direnv.net) + nix-direnv activate it automatically (`direnv allow`).

    No `just`, `uv`, `copier` or Python on the host. You need network access for dependency downloads and audits.
    Docker is optional: `just nix-docker-build` and `just nix-docker-push` build and publish the image with Nix alone.

=== "Without Nix"

    - [uv](https://docs.astral.sh/uv/) and [just](https://github.com/casey/just#installation)
    - Python 3.13
    - copier (`uvx --with copier-templates-extensions copier`, used automatically by `just template-update`)
    - Node 24 (includes npm)

    You lose reproducible builds (`just nix-*`) but everything else works.

macOS works the same way; on Windows use WSL2 (keep the repository inside the Linux filesystem, not under `/mnt/c`).

## First run

```bash
nix develop               # shell with just, uv, copier, linters...
git init . --initial-branch=main && git add .   # flakes only see git-tracked files
just setup                # uv.lock, .venv, frontend dependencies
direnv allow              # activates the Nix shell automatically from now on
just test
just dev                  # FastAPI on :1234 + Vite on :5173
just nix-build            # first reproducible build
```

## Daily commands

| Goal | Command |
| --- | --- |
| List everything | `just --list` |
| Format + lint | `just check` |
| Tests (+ coverage) | `just test`, `just coverage` |
| Documentation | `just docs`, `just docs-serve` |
| Add a Python package | `just env-add <pkg>` |
| Update Nix inputs | `just nix-update` |

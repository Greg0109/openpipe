# Continuous integration

This project uses **GitHub Actions** (`.github/workflows/ci.yml`).

Every job runs inside the Nix dev shell, so CI uses the exact toolchain you use locally:

| Job | What it does |
| --- | --- |
| test | `just test` on linux x86_64/arm64 and macOS Intel/Apple Silicon |
| lint | `just lint`, `just nix-lint`, `just nix-lock-check`, `just skills-verify` |
| security | `just security` (bandit) |
| hooks | `just hooks-run`: every pre-commit and pre-push hook against all files (same as local) |
| audit | `just audit`: Python, frontend, Nix closure, secrets; also weekly |
| nix-build | `nix flake check` + build the Nix OCI image |
| e2e | `just image` + `just e2e`: Nix image up in Docker, health check, both example pipelines through the container |
| docs | `just docs`, published to Pages |
| template-update | warns when a newer project template exists |
| autoupdate | weekly: template + lock updates as a request, see [Autoupdate](autoupdate.md) |

## Switching provider

```bash
just ci-provider            # which one am I on?
just ci-switch gitlab       # or: just ci-switch github
```

`ci-switch` re-runs the copier template with the new answer: the new pipeline is created, the old one removed, everything else is untouched. Requires a clean git tree.

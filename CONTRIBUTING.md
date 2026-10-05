# Contributing to OpenPipe

Contributions are welcome: features, bug reports and fixes, discussion.

## Workflow

1. `just setup` (Nix + direnv recommended).
2. Create a branch, make your change with tests.
3. `just check && just test` (and `just nix-check` + `just audit` when you touch `flake.nix` or dependencies).
4. Commit with [conventional commits](https://www.conventionalcommits.org).
5. If you changed recipes, dependencies, routes or infrastructure run `just skills-check` and update `.claude/skills` (Claude can do it for you: see `.claude/skills/skill-maintainer`).

## Dependency rules

- Python: `just env-add` (uv). System packages: `flake.nix` (Nix). Frontend: `just frontend-add` (npm; Nix builds from `package-lock.json`).
- Commit lockfiles together with the change.
- Everything must keep working on Linux and macOS, x86_64 and arm64: no GNU-only shell flags.

---
name: openpipe-deps
description: Add, update or remove dependencies in OpenPipe - decides whether something belongs in Nix (system packages), uv (Python) or npm (frontend) and keeps the lockfiles in sync.
---

# Dependency management: who owns what

| Kind of dependency | Owner | Declared in | Lock | Command |
| --- | --- | --- | --- | --- |
| System packages and tools (compilers, `just`, `node`, `gitleaks`, `libpq`...) | **Nix** | `flake.nix` (`devTools`, build inputs) | `flake.lock` | edit `flake.nix`, `just nix-update` |
| Python packages | **uv** | `pyproject.toml` | `uv.lock` | `just env-add`, `just env-update` |
| Frontend (npm ecosystem) packages | **npm, provided by Nix** | `frontend/package.json` | `frontend/package-lock.json` | `just frontend-add`, `just frontend-update` |

There is no global `npm`, `pip`, `pyenv` or `conda` in this project. Node and the Python interpreter come from Nix.

## Notable dependencies

- Python: `httpx` (CLI client for the API, git hosting calls; mock in tests with the fakes/transport, never the network), `pyyaml` (pipeline parsing, use `safe_load`).
- Python: `mcp` (official MCP SDK, 2.x `mcp.server.mcpserver.MCPServer`: `openpipe/mcp_server.py`; raise `ToolError` for messages the agent should see).
- Frontend: `@tanstack/react-query` (server state), `react-router` (routes), `lucide-react` (icons), `@fontsource-variable/inter` and `@fontsource-variable/jetbrains-mono` (self-hosted fonts, no CDN). See `openpipe-frontend`.

## Procedures

**Add a Python dependency**: `just env-add <pkg>` (`--group dev|docs` for tooling). Then `just nix-lock-check` and `just nix-build` - sdist-only packages may need a build fix-up in the `overlay` list of `flake.nix` (add `nativeBuildInputs`).

**Add a system package** (e.g. `libpq`, `ffmpeg`): add it to `devTools` in `flake.nix` for development, and to the package/OCI image inputs if the runtime needs it. Run `just nix-check`.

**Add a frontend dependency**: `just frontend-add [-D] <pkg>` and commit `frontend/package-lock.json`. Nix builds from that lockfile (`importNpmLock`), so there is no extra hash to refresh.

**Update everything**: `just env-update`, `just frontend-update`, `just nix-update`, then `just test && just nix-check`.

## Security of dependencies

Every dependency change must keep `just audit` green. Per layer: `just audit-python` (uv.lock), `just audit-frontend` (npm), `just audit-system` / `just audit-system-dev` (Nix closure), `just audit-fs` (trivy). Fix by updating the owner's lock (`just env-update <pkg>`, `just frontend-update`, `just nix-update`). Only record an exception with a reason (`security/vulnix-whitelist.toml`, `--ignore-vuln`). Details: `docs/guides/security.md`.

## Rules

- Never edit `uv.lock`, `flake.lock` or `package-lock.json` by hand.
- Nix flakes only see git-tracked files: `git add` new files before `just nix-*`.
- Commit lockfiles together with the manifest change.

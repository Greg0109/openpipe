# Frontend

A Vite + React + TypeScript app in `frontend/`, tested with Vitest and Testing Library, linted and formatted by Biome.

## The npm story: Nix owns the toolchain

| Question | Answer |
| --- | --- |
| Who installs Node and npm? | **Nix** (`nix develop` / direnv) - no global npm |
| Who pins packages? | `frontend/package-lock.json` |
| Who builds the production bundle reproducibly? | Nix (`packages.frontend`, `importNpmLock`) |
| Who serves it? | FastAPI, from `OPENPIPE_SERVICE__FRONTEND_DIR` |

## Develop

```bash
just dev                 # FastAPI (:1234) + Vite (:5173) together
just frontend-dev        # only the UI; /api is proxied to :1234
just frontend-test       # Vitest
just frontend-lint       # Biome
just frontend-build      # frontend/dist
```

## Dependencies

```bash
just frontend-add react-router-dom
just frontend-add -D @types/node
just frontend-update
```

!!! note "No hash to maintain"

    Nix builds in a sandbox without network access. `importNpmLock` fetches each package by the integrity hash recorded in `package-lock.json`, so the build needs no extra pinned hash and is identical on Linux and macOS, x86_64 and arm64. Just commit the updated lockfile.

## Talking to the API

All calls go through `frontend/src/api.ts` and live under `/api`, which keeps the dev proxy, the Docker image and the Nix package identical.

---
name: openpipe-frontend
description: Work on the Vite + React + TypeScript frontend of OpenPipe - dev server, tests, lint, dependencies via npm-from-Nix, and how it is served by the backend.
---

# Frontend

Stack: Vite, React 19, TypeScript, Vitest + Testing Library, Biome. Package manager: **npm provided by Nix** (no global npm).

| Goal | Command |
| --- | --- |
| Run API + UI | `just dev` (Vite on :5173 proxies `/api` to :1234) |
| Only UI | `just frontend-dev` |
| Tests | `just frontend-test` |
| Lint / format | `just frontend-lint` / `just frontend-format` |
| Production bundle | `just frontend-build` |
| Add a package | `just frontend-add [-D] pkg` (commit `package-lock.json`) |

## Conventions

- Talk to the backend only through `frontend/src/api.ts` (typed wrappers; all URLs under `/api`).
- Components in `frontend/src`, tests next to them as `*.test.tsx`.
- In production FastAPI serves `frontend/dist` (`OPENPIPE_SERVICE__FRONTEND_DIR`); Docker and Nix set it automatically.
- If the backend response shape changes, update `api.ts`, the component and its test together.

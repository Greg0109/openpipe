---
name: openpipe-frontend
description: Work on the Vite + React + TypeScript frontend of OpenPipe - screens, data fetching (TanStack Query), routing, mock API mode, tests, lint and how the backend serves the build.
---

# Frontend

Stack: Vite, React 19, TypeScript, react-router (routes in `src/App.tsx`), @tanstack/react-query (all server state), lucide-react icons, self-hosted `@fontsource-variable/inter` and `jetbrains-mono`, Vitest + Testing Library, Biome. npm comes from Nix.

| Goal | Command |
| --- | --- |
| Run API + UI | `just dev` (Vite :5173 proxies `/api` to :1234) |
| UI only, no backend | `VITE_MOCK_API=1 just frontend-dev` (in-memory API in `src/mock/`) |
| Tests / lint / format / build | `just frontend-test`, `just frontend-lint`, `just frontend-format`, `just frontend-build` |
| Add a package | `just frontend-add [-D] pkg` (commit `package-lock.json`) |

## Where things live (`frontend/src/`)

| Path | Content |
| --- | --- |
| `api/client.ts`, `endpoints.ts`, `types.ts`, `events.ts` | fetch wrapper (`ApiError`), one typed function per endpoint, types mirroring architecture.md section 3, global SSE -> query cache (`mergeRun`) |
| `hooks/queries.ts`, `useRunStream.ts`, `useNow.ts` | query hooks (keys: `["runs"]`, `["run", id]`, `["stats"]`, ...), per-run log stream, ticking clock |
| `lib/` | pure helpers, unit tested in `lib/lib.test.ts`: `status`, `format`, `ansi`, `logs` (virtualised rows, groups, search), `graph` (layout), `theme` |
| `features/debug/DebugPage.tsx` | Debug tab: KPIs, live containers, duration/memory bar charts, sizing, disk usage |
| `components/Charts.tsx`, `ResourceCard.tsx`, `Kpi.tsx` | hand-made SVG `LineChart`/`BarChart` (no chart library), per-run resources card, KPI tile |
| `components/`, `features/<page>/` | `Shell`, `CommandPalette`, `PipelineGraph`, `LogViewer`, `FolderPicker`, `ui.tsx`; pages: dashboard, runs (per-row delete, "Clear history" for the current filters, delete on the run page), repositories (form has the workflow/event `PipelinePicker`), explore, debug, settings, setup (wizard) |
| `styles/` | design tokens (`tokens.css`, dark + `[data-theme="light"]`) and CSS per area; no CSS framework |

## Conventions

- Talk to the backend only through `api/endpoints.ts`; if a response shape changes update `types.ts`, the mock, the component and tests together.
- Never commit without `frontend/src/lib/` tracked (an old `.gitignore` rule once hid it; it is `/lib/` now).
- Keep logs virtualised (fixed row height); never render 50k DOM rows.
- In production FastAPI serves `frontend/dist` (`OPENPIPE_SERVICE__FRONTEND_DIR`); Docker/Nix set it.

- `components/EnvFileDrop.tsx` + `lib/dotenv.ts`: drop/parse `.env` files into a repository's `env`. The repository form also edits `env_commands` (one host command per line).
- `components/RegistryLogins.tsx`: per-repository registry logins (provider-specific fields) inside the repository form's advanced options; the `cloud.*` defaults live in Settings and the wizard's "Cloud logins" step.

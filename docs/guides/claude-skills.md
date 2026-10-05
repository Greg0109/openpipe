# Claude Code skills

The repository ships [Claude Code skills](https://docs.claude.com/en/docs/claude-code/skills) in `.claude/skills/` plus a `CLAUDE.md` index, so an AI assistant knows how this project is organised, which commands to use and how dependencies are managed.

| Skill | Purpose |
| --- | --- |
| `/project <task>` | the general entry point: a senior-engineer workflow (orient, investigate the codebase, research official docs online, plan, execute, verify, update skills) that routes to the specialist skills |
| `openpipe-dev` | layout, conventions, tests |
| `openpipe-deps` | Nix vs uv vs npm decisions |
| `openpipe-nix` | flake, builds, OCI image |
| `openpipe-release` | versions, images, CI |
| `openpipe-template` | updating from the copier template |
| `openpipe-api` | endpoints and OpenAPI design |
| `openpipe-frontend` | React/Vite UI |
| `skill-maintainer` | how the skills themselves are kept current |

## Skills that maintain themselves

Skills rot unless something notices. `scripts/skills_sync.py` fingerprints the project (Justfile recipes, Python and frontend dependencies, Nix inputs, modules, routes, CI/Docker files, template version) and compares it with `.claude/skills/.state.json`, the last reviewed state.

```mermaid
flowchart TD
    A[You or Claude change code,<br/>deps, recipes, flake] --> B[hook / just skills-check]
    B -->|drift, gaps,<br/>stale references| C[Report + suggestions]
    C --> D[Claude follows skill-maintainer:<br/>update or create skills]
    D --> E[just skills-snapshot]
    E --> F[commit code + skills together]
```

It reports:

- **drift** - recipes, dependencies, routes, modules, inputs that changed since the last review;
- **gaps** - new things no skill mentions;
- **stale references** - skills mentioning `just` recipes that no longer exist;
- **suggestions** - *new skills* when a topic appears, e.g. adding `sqlalchemy` suggests `openpipe-database`; a Justfile section with several undocumented recipes suggests a skill for it.

Where it runs:

| Where | How |
| --- | --- |
| Claude Code session start | `SessionStart` hook in `.claude/settings.json` |
| After Claude edits `Justfile`, `pyproject.toml`, `flake.nix`, `src/**`... | `PostToolUse` hook |
| Before pushing | pre-commit hook (warning) |
| CI | `just skills-verify` (strict, fails when stale) |
| On demand | `just skills-check`, `just skills-suggest` |

Extend the heuristics by adding dependency -> topic pairs to `TOPICS` in `scripts/skills_sync.py`.

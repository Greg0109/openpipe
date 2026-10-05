---
name: skill-maintainer
description: Keep the Claude skills of this project accurate. Use when `just skills-check` or a session hook reports drift, when features/recipes/dependencies were added or removed, when asked to create/update/review a skill, or after a template update.
---

# Skill maintainer

Skills in `.claude/skills/` are living documentation. They are verified against the project by `scripts/skills_sync.py`:

- `just skills-check` - human-readable drift, gaps, stale references, suggestions
- `just skills-suggest` - the same as JSON
- `just skills-snapshot` - mark the current state as reviewed (writes `.claude/skills/.state.json`)
- `just skills-verify` - strict mode used in CI (fails when skills are stale)

A SessionStart hook runs the check automatically, and a PostToolUse hook re-checks after you edit the Justfile, `pyproject.toml`, `flake.nix`, `frontend/package.json`, Dockerfile, CI files or anything under `src/`.

## Protocol when you see a skills report

1. Run `just skills-suggest` and read each item.
2. **drift / gaps** - open the skill named in `update`, add or remove the facts (recipes, routes, modules, deps). Keep it task oriented: *what to run, where things live, what to avoid*.
3. **stale references** - delete or fix mentions of recipes/paths that no longer exist.
4. **suggestions of type `new-skill`** - create `.claude/skills/<name>/SKILL.md` using the template below, only if the topic is substantial (several files or commands). Otherwise extend an existing skill.
5. Update `CLAUDE.md` if a new skill should be listed.
6. Run `just skills-check` (must be clean) then `just skills-snapshot`, and commit skills + `.state.json` together with the code change.

## Skill template

```markdown
---
name: <project>-<topic>
description: <one sentence: what it covers AND when to use it - this decides when the skill triggers>
---

# Title
Short purpose.
## Commands            (table: goal -> just recipe)
## Where things live   (paths)
## Conventions / rules
## Troubleshooting
```

## Quality bar

- One topic per skill; under ~120 lines; link rather than duplicate (`see openpipe-deps`).
- Mention recipes as `` `just <recipe>` `` so stale references are detected automatically.
- Never copy code that already exists in the repo; point to the path.
- Descriptions must say *when* to use the skill.
- Add new dependency -> topic mappings to `TOPICS` in `scripts/skills_sync.py` when you notice a recurring pattern the heuristics miss.

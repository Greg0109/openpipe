# Template updates

The project remembers its template and version in `.copier-answers.yml`. Improvements to the template reach you through [copier](https://copier.readthedocs.io/en/stable/updating/) 3-way merges, driven by `just`:

| Goal | Command |
| --- | --- |
| Am I up to date? | `just template-status` |
| Preview the diff | `just template-diff` |
| Apply the update | `just template-update` (optionally `just template-update v1.4.0`) |
| Change answers (Python version, project type...) | `just template-reconfigure` |
| Switch CI provider | `just ci-switch github|gitlab` |

```mermaid
flowchart LR
    T[Template repo<br/>new tag vX.Y.Z] -->|copier update<br/>3-way merge| P[Your project]
    P --> C{Conflicts?}
    C -- yes --> R[resolve markers / *.rej]
    C -- no --> L[just env-lock<br/>just test<br/>just skills-check]
    R --> L
```

## Procedure

1. Commit your work (copier requires a clean tree).
2. `just template-diff` - read what will change.
3. `just template-update`.
4. Resolve conflicts, then `just env-lock && just nix-lock-check && just test && just lint`.
5. `just skills-check` - the update may introduce features the Claude skills should know about; update them and `just skills-snapshot`.
6. Commit: `chore: update from template`.

CI warns on the default branch when a newer template tag exists.

You do not have to run this by hand: the scheduled [autoupdate](autoupdate.md) job performs the update and opens a request.

# Security

Dependencies are audited **per owner**, with one command to run everything.

| Layer | Owner | Lockfile | Tool | Command |
| --- | --- | --- | --- | --- |
| Source code | you | - | bandit | `just security` |
| Python packages | uv | `uv.lock` | pip-audit (PyPI advisories + OSV) | `just audit-python` |
| Frontend packages | npm via Nix | `frontend/package-lock.json` | `npm audit` | `just audit-frontend` |
| System packages (runtime closure of the build) | Nix | `flake.lock` | vulnix (NVD CVEs) | `just audit-system` (`just audit-system-dev` for the dev shell, informational) |
| Everything on disk | - | all lockfiles | trivy (vulnerabilities, secrets, misconfiguration) | `just audit-fs` |
| Committed secrets | - | git history | gitleaks | `just audit-secrets` |
| Container image | Docker | built image | trivy | `just audit-image` |

```bash
just audit            # bandit + Python + frontend + Nix closure + secrets + filesystem
just audit-image      # builds the Docker image and scans it
```

`just audit` runs every check even if one fails and prints which ones failed, so one report shows the whole picture.

## Fixing findings

| Finding in | Fix |
| --- | --- |
| Python package | `just env-update <package>`, then `just nix-lock-check` |
| Frontend package | `just frontend-update` (commit the new `package-lock.json`) |
| Nix package / library | `just nix-update` (newer nixpkgs often carries the patch) |
| Base image | bump `docker_image` via `just template-reconfigure`, rebuild |

If a CVE does not apply (not reachable, no fix yet), record it instead of ignoring the audit:
add an entry with the reason to `security/vulnix-whitelist.toml` for system packages, or pass `--ignore-vuln <ID>` to `just audit-python` for Python.

## Git hooks (pre-commit and pre-push)

`just setup-git` installs both stages. Audits run only when the files feeding them changed.

| Stage | Hook | Triggered by |
| --- | --- | --- |
| commit | gitleaks (staged changes) | every commit |
| commit | bandit | `src/**/*.py` |
| commit | `uv lock --check`, nixfmt | `pyproject.toml`/`uv.lock`, `*.nix` |
| push | lint | every push |
| push | `audit-python` | `pyproject.toml`, `uv.lock` |
| push | `audit-frontend` | `frontend/package.json`, `frontend/package-lock.json` |
| push | `audit-system` (vulnix) | `flake.nix`, `flake.lock`, `uv.lock` |
| push | `audit-fs` (trivy) | any lockfile, `docker/*` |

Audits need network, which is why they run on push, not on commit. `just hooks-run` executes both stages against all files; CI runs exactly that in its `hooks` job.

## When it runs

| Where | What |
| --- | --- |
| Every commit / push (local) | git hooks, see above |
| Every push / pull request (CI) | `hooks` job (`just hooks-run`) and `audit` job (`just audit`) |
| Weekly schedule | same job: new advisories appear without any code change |
| Tags and weekly schedule | `audit-image` scans the container |
| Locally | `just audit` any time; add it to your release routine |

!!! note "Network access"

    The audits query public vulnerability databases (PyPI/OSV, NVD, npm registry, trivy DB), so they need network access and the first run is slow while databases download.

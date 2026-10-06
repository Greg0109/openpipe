# Autoupdate

A weekly CI job keeps the project current and opens a pull request; CI runs on it like on any change, so you only review and merge.

| What | How |
| --- | --- |
| Template improvements | `copier update` to the newest template tag (3-way merge) |
| System packages and toolchains | `nix flake update` -> `flake.lock` |
| Python dependencies | `uv lock --upgrade` -> `uv.lock` |
| Frontend dependencies | `npm update --package-lock-only` -> `frontend/package-lock.json` |

Run it yourself any time: `just autoupdate` (working tree only) or `just autoupdate-pr` (branch + request).

If the template update conflicts with local changes, the request is opened as a **draft** with conflict markers (`<<<<<<<`) to resolve by hand; CI stays red until they are gone.

## Setup

The workflow `.github/workflows/autoupdate.yml` works out of the box. Pull requests opened with the default token do not trigger other workflows; to run CI on them, create a fine-grained token (contents and pull requests: write) and store it as the secret `AUTOUPDATE_TOKEN`. Also enable *Allow GitHub Actions to create pull requests* in Settings > Actions.

Turn it off by re-running `just template-reconfigure` and answering `autoupdate: false`.

!!! note "Template tags"

    Projects follow the template's release tags: a template change reaches you when the template maintainer publishes a new tag.

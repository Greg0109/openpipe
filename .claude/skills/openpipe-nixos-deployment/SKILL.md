---
name: openpipe-nixos-deployment
description: Deploy, inspect, restart and roll back the OpenPipe NixOS service on the gnixosw laptop (`just deploy*`). Use when asked to deploy OpenPipe, check the running service, read its logs or undo a deploy.
---

# NixOS deployment (gnixosw only)

The service is NOT defined in this repo: it lives in `~/Projects/gnixos/hosts/gnixosw/openpipe.nix` (override the checkout with `GNIXOS_DIR`). It runs as the native `openpipe.service` unit (the Nix-built `openpipe-server`, talking to the host Docker socket) and is exposed on the tailnet by `openpipe-tailscale.service`. This repo only has the recipes; the gnixos flake takes openpipe as a flake input, which sees **pushed commits only**.

## Commands

| Goal | Recipe |
| --- | --- |
| Bump the openpipe input to the pushed HEAD and activate | `just deploy` (refuses with uncommitted or unpushed work) |
| Everything in one go: lint, test, commit tracked changes, push, deploy, status | `just deploy-all "<commit message>"` (never adds untracked files or the `kronis*` gitlinks) |
| Re-activate without bumping the input | `just deploy-apply` |
| Build the system with the latest openpipe, do not activate | `just deploy-build` |
| Unit status and tailnet exposure | `just deploy-status` |
| Follow the service logs (extra `journalctl` args allowed) | `just deploy-logs` |
| Restart the service, no rebuild | `just deploy-restart` |
| Previous generation | `just deploy-rollback` |

`deploy-guard` (private) fails on any host other than `gnixosw`.

## Flow

commit -> `git push` -> `just deploy` -> `just deploy-status` / `just deploy-logs`. Roll back with `just deploy-rollback`.

## Service settings

Configure the service through the environment of the unit in `openpipe.nix` (`OPENPIPE_<SECTION>__<KEY>`). For a service reachable by other machines set `OPENPIPE_SECURITY__API_TOKEN` (bearer token for `/api` and `/mcp`) and `OPENPIPE_SECURITY__ALLOWED_HOSTS` (hostnames accepted by `/mcp`). Clients then run `openpipe run .` or `openpipe mcp` with `OPENPIPE_API_URL` / `OPENPIPE_API_TOKEN`; local, unpushed work is uploaded, nothing else is needed (see `docs/guides/usage.md`).

## Rules

- Never deploy from a dirty tree; the flake only sees pushed commits.
- Changing the unit itself means editing the gnixos repo, not this one.

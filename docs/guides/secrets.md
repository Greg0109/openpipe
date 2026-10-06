# Secrets

Secrets live in `secrets/secrets.env`, encrypted with [sops](https://github.com/getsops/sops) and [age](https://age-encryption.org). The ciphertext is committed; only the age private key (outside the repository) can decrypt it. Tools come from the Nix dev shell.

| Goal | Command |
| --- | --- |
| First setup (key, `.sops.yaml`, encrypted file) | `just secrets-init` |
| Edit | `just secrets-edit` |
| Run something with the secrets in its environment | `just secrets-run just run` |
| Add a teammate or server | add their age public key to `.sops.yaml`, then `just secrets-updatekeys` |

!!! warning "Back up your private key"

    `just secrets-init` creates `~/.config/sops/age/keys.txt` (override with `SOPS_AGE_KEY_FILE`). Losing it means losing the secrets.

A pre-commit hook (`just secrets-check`) refuses a plaintext `secrets/secrets.env`; gitleaks still scans every commit.

## On servers

The NixOS and nix-darwin modules use [sops-nix](https://github.com/Mic92/sops-nix): point `services.openpipe.secretsFile` at the encrypted file and give the host a key (`sops.age.keyFile`, or `sops.age.sshKeyPaths` with the host's SSH key converted by `ssh-to-age`). Add that host key to `.sops.yaml` and run `just secrets-updatekeys`. The plaintext appears only in a root-owned tmpfs path and is loaded as the service's `EnvironmentFile`; it never enters the Nix store.

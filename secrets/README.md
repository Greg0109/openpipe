# Secrets

`secrets.env` is encrypted with [sops](https://github.com/getsops/sops) and [age](https://age-encryption.org); the ciphertext is safe to commit.
The plaintext never touches the repository. See `docs/guides/secrets.md`.

| Goal | Command |
| --- | --- |
| Create key and encrypted file | `just secrets-init` |
| Edit | `just secrets-edit` |
| Run a command with the secrets as environment | `just secrets-run <command>` |
| Re-encrypt after changing recipients in `.sops.yaml` | `just secrets-updatekeys` |

On a server the NixOS / nix-darwin module decrypts the file through sops-nix: `services.openpipe.secretsFile = ./secrets/secrets.env;`.

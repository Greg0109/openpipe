# Run as a native service

Besides the Docker image, the flake exports modules that run **OpenPipe** as an OS service built by Nix: no container runtime needed, and the same reproducible closure as `nix build`.

| Where | Module | Service manager |
| --- | --- | --- |
| NixOS | `nixosModules.default` | systemd (`openpipe.service`, hardened, `DynamicUser`) |
| macOS (nix-darwin) | `darwinModules.default` | launchd daemon |

Docker stays available (`docker/Dockerfile`, `just nix-docker-build`): use whichever fits each host, or both.

## NixOS

```nix
# flake.nix of your server
inputs.openpipe.url = "git+https://example.com/you/openpipe";

# configuration
imports = [ inputs.openpipe.nixosModules.default ];
services.openpipe = {
  enable = true;
  port = 1234;
  openFirewall = true;
  environment.OPENPIPE_LOG_LEVEL = "INFO";
  secretsFile = ./secrets/secrets.env;   # sops-encrypted, see secrets.md
};
```

Logs: `journalctl -u openpipe`. Update: bump the input (`nix flake update openpipe`) and rebuild.

## macOS (nix-darwin)

```nix
imports = [ inputs.openpipe.darwinModules.default ];
services.openpipe.enable = true;   # binds 127.0.0.1:1234 by default
```

Logs: `/var/log/openpipe.log`.

## Options

| Option | Default | Meaning |
| --- | --- | --- |
| `enable` | `false` | turn the service on |
| `package` | this flake's `packages.default` | override to pin another build |
| `host` / `port` | `0.0.0.0` (`127.0.0.1` on macOS) / `1234` | bind address, set through `OPENPIPE_HOST` / `OPENPIPE_PORT` |
| `environment` | `{}` | extra non-secret variables |
| `environmentFile` | `null` | `KEY=value` file (keep it outside the Nix store) |
| `secretsFile` | `null` | sops-encrypted dotenv file decrypted by sops-nix |
| `openFirewall` | `false` | NixOS only |

The same variables work with `nix run` and the Docker image: `OPENPIPE_HOST`, `OPENPIPE_PORT`.

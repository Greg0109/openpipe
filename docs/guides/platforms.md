# Supported platforms

| OS | CPU | Nix system | CI |
| --- | --- | --- | --- |
| Linux | x86_64 | `x86_64-linux` | :white_check_mark: |
| Linux | arm64 | `aarch64-linux` | :white_check_mark: |
| macOS | Intel (x86_64) | `x86_64-darwin` | :white_check_mark: (GitHub) |
| macOS | Apple Silicon (arm64 / arm64e ABI) | `aarch64-darwin` | :white_check_mark: |

`just platform-info` prints what your machine maps to.

## What makes it portable

- `flake.nix` declares all four systems; every package and the dev shell evaluate on each.
- Recipes use POSIX/BSD-safe shell (`sed -i.bak`, no `readlink -f`, no GNU-only flags).
- Python wheels come from `uv.lock`, which records wheels for every platform.
- Docker images are multi-arch: `just docker-build-multiarch` builds `linux/amd64` + `linux/arm64`.
- The Nix OCI image targets Linux. On macOS, Nix builds it for the matching Linux system, which needs a Linux builder (`nix.linux-builder` in nix-darwin or a remote builder). Use `just docker-build` if you have none.

!!! note "arm64e"

    `arm64e` is Apple's pointer-authenticated variant of arm64 used by system binaries. Nix and Python treat it as `aarch64-darwin`; nothing special is required.

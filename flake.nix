# OpenPipe - Nix flake
#
# Division of labour (see docs/guides/dependencies.md):
#   * Nix   owns system packages, toolchains, reproducible builds and the OCI image.
#   * uv    owns Python dependencies. uv.lock is the single source of truth; uv2nix reads it.
#   * npm   (provided by Nix) owns frontend dependencies. frontend/package-lock.json is read by Nix.
#
# Everyday commands (all wrapped by `just`, run `just --list`):
#   nix develop        development shell (uv, just, linters, node + npm)
#   nix build          reproducible build of the project
#   nix build .#docker OCI image built by Nix, `docker load < result`
#   nix run .#cli      the `openpipe` command line client
#   nixosModules.default / darwinModules.default   run the service natively (systemd / launchd)
#   nix flake check    build + tests + formatting
#   nix flake update   bump system packages and Nix inputs
{
  description = "Run your Github/Gitlab CI/CD Pipelines locally with ease!";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    flake-parts.url = "github:hercules-ci/flake-parts";

    pyproject-nix = {
      url = "github:pyproject-nix/pyproject.nix";
      inputs = {
        nixpkgs.follows = "nixpkgs";
      };
    };
    uv2nix = {
      url = "github:pyproject-nix/uv2nix";
      inputs = {
        pyproject-nix.follows = "pyproject-nix";
        nixpkgs.follows = "nixpkgs";
      };
    };
    pyproject-build-systems = {
      url = "github:pyproject-nix/build-system-pkgs";
      inputs = {
        pyproject-nix.follows = "pyproject-nix";
        uv2nix.follows = "uv2nix";
        nixpkgs.follows = "nixpkgs";
      };
    };
    sops-nix = {
      url = "github:Mic92/sops-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    inputs@{
      self,
      flake-parts,
      pyproject-nix,
      uv2nix,
      pyproject-build-systems,
      ...
    }:
    flake-parts.lib.mkFlake { inherit inputs; } {
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "aarch64-darwin"
        "x86_64-darwin"
      ];

      perSystem =
        {
          pkgs,
          lib,
          system,
          ...
        }:
        let
          pname = "openpipe";
          version = "0.1.0";
          # PEP 503 normalised distribution name, as used in uv.lock.
          distName = lib.toLower (builtins.replaceStrings [ "_" "." ] [ "-" "-" ] pname);
          python = pkgs.python313;
          # sdist-only dependencies that forgot to declare setuptools (mostly of the mkdocs plugins).
          # Append the names that `nix build` complains about; each one needs `setuptools` at build time.
          sdistNeedsSetuptools = [
            "csscompressor"
            "jsmin"
            "htmlmin"
          ];

          # ---------------------------------------------------------------- Python (uv.lock)
          workspace = uv2nix.lib.workspace.loadWorkspace { workspaceRoot = ./.; };
          overlay = workspace.mkPyprojectOverlay { sourcePreference = "wheel"; };
          # The project's own source is only what its build reads. Without this the whole repository is the source,
          # so editing docs, tests, the frontend, the Justfile or the skills rebuilds the package, the env, the server
          # wrapper and every image layer that references them.
          projectSource = lib.fileset.toSource {
            root = ./.;
            fileset = lib.fileset.unions [
              ./pyproject.toml
              ./uv.lock
              ./README.md
              ./LICENSE
              ./src
            ];
          };
          pythonSet = (pkgs.callPackage pyproject-nix.build.packages { inherit python; }).overrideScope (
            lib.composeManyExtensions [
              pyproject-build-systems.overlays.default
              overlay
              # Rebuild the project only when its own files change (see projectSource).
              (_final: prev: {
                ${distName} = prev.${distName}.overrideAttrs (_old: {
                  src = projectSource;
                });
              })
              # Build fixups for sdist-only dependencies. Pattern (uv2nix):
              #   some-pkg = prev.some-pkg.overrideAttrs (old: {
              #     nativeBuildInputs = old.nativeBuildInputs ++ final.resolveBuildSystem { setuptools = [ ]; };
              #   });
              (
                final: prev:
                lib.genAttrs (builtins.filter (name: prev ? ${name}) sdistNeedsSetuptools) (
                  name:
                  prev.${name}.overrideAttrs (old: {
                    nativeBuildInputs = old.nativeBuildInputs ++ final.resolveBuildSystem { setuptools = [ ]; };
                  })
                )
              )
            ]
          );

          # Runtime environment: main dependencies only (no dev/docs groups).
          venv = pythonSet.mkVirtualEnv "${pname}-env" { ${distName} = [ ]; };
          # Test environment: runtime + the `dev` dependency group only. The `docs` group (mkdocs and ~190 plugins and
          # wheels) is not needed to run pytest and made `nix flake check` build hundreds of derivations.
          devVenv = pythonSet.mkVirtualEnv "${pname}-dev-env" { ${distName} = [ "dev" ]; };

          # ---------------------------------------------------------------- Frontend (package-lock.json)
          # importNpmLock fetches every package by the integrity hash recorded in package-lock.json:
          # no extra hash to maintain, identical on Linux/macOS and x86_64/arm64.
          frontend = pkgs.buildNpmPackage {
            pname = "${pname}-frontend";
            inherit version;
            src = ./frontend;
            npmDeps = pkgs.importNpmLock { npmRoot = ./frontend; };
            inherit (pkgs.importNpmLock) npmConfigHook;
            # Only the static bundle is needed, not an npm package.
            installPhase = ''
              runHook preInstall
              cp -r dist $out
              runHook postInstall
            '';
          };

          # ---------------------------------------------------------------- Runtime tools
          # Everything OpenPipe shells out to (see docs/references/design/architecture.md, "Runtime tools").
          # Shared by the server wrapper, the OCI image and the dev shell, so `just dev` behaves like the image.
          # `docker` bundles the client (+ compose, buildx) and, on Linux, dockerd/containerd/runc, whose own
          # wrapper adds iptables, e2fsprogs, xz, procps and util-linux to its PATH.
          #
          # rsync 3.5.0 closes inherited file descriptors, which breaks gitlab-ci-local's
          # `--exclude-from=<(git ls-files ...)` (process substitution -> /dev/fd/N). The shim copies such
          # files to a temp file before calling the real rsync.
          rsyncShim = pkgs.writeShellApplication {
            name = "rsync";
            runtimeInputs = [ pkgs.coreutils ];
            text = ''
              tmpdir=""
              args=()
              for arg in "$@"; do
                case "$arg" in
                  --exclude-from=/dev/fd/* | --include-from=/dev/fd/* | --files-from=/dev/fd/*)
                    [ -n "$tmpdir" ] || tmpdir="$(mktemp -d)"
                    copy="$tmpdir/$(basename "$arg")"
                    cat "''${arg#*=}" >"$copy"
                    args+=("''${arg%%=*}=$copy")
                    ;;
                  *) args+=("$arg") ;;
                esac
              done
              rc=0
              ${pkgs.rsync}/bin/rsync "''${args[@]}" || rc=$?
              [ -z "$tmpdir" ] || rm -rf "$tmpdir"
              exit "$rc"
            '';
          };

          runtimeTools =
            with pkgs;
            [
              git
              openssh
              act
              gitlab-ci-local
              awscli2
              google-cloud-sdk
              azure-cli
              docker
              rsyncShim
              cacert
              bash
              coreutils
              gnutar
              gzip
              curl
              findutils
              gnugrep
              gnused
            ]
            ++ lib.optionals pkgs.stdenv.hostPlatform.isLinux [
              iptables
              e2fsprogs
              xz
              pigz
              procps
              util-linux
              iproute2
            ];

          caBundle = "${pkgs.cacert}/etc/ssl/certs/ca-bundle.crt";

          # ---------------------------------------------------------------- Service wrappers
          server = pkgs.writeShellApplication {
            name = "${pname}-server";
            runtimeInputs = runtimeTools;
            text = ''
              export OPENPIPE_ENV="''${OPENPIPE_ENV:-prod}"
              # The prod profile points at /data (the image volume); elsewhere (macOS, Linux) use a per-user dir.
              export OPENPIPE_PATHS__DATA_DIR="''${OPENPIPE_PATHS__DATA_DIR:-''${XDG_DATA_HOME:-$HOME/.local/share}/openpipe}"
              export OPENPIPE_SERVICE__FRONTEND_DIR="''${OPENPIPE_SERVICE__FRONTEND_DIR:-${frontend}}"
              exec ${venv}/bin/uvicorn \
                --host "''${OPENPIPE_SERVICE__HOST:-0.0.0.0}" \
                --port "''${OPENPIPE_SERVICE__PORT:-1234}" \
                openpipe.app:app "$@"
            '';
          };

          # The `openpipe` command line client (talks to the server, `serve`/`--local` work in-process).
          cli = pkgs.writeShellApplication {
            name = pname;
            runtimeInputs = runtimeTools;
            text = ''
              export OPENPIPE_ENV="''${OPENPIPE_ENV:-prod}"
              # The prod profile points at /data (the image volume); elsewhere (macOS, Linux) use a per-user dir.
              export OPENPIPE_PATHS__DATA_DIR="''${OPENPIPE_PATHS__DATA_DIR:-''${XDG_DATA_HOME:-$HOME/.local/share}/openpipe}"
              export OPENPIPE_HOST="''${OPENPIPE_HOST:-0.0.0.0}"
              export OPENPIPE_PORT="''${OPENPIPE_PORT:-1234}"
              export OPENPIPE_SERVICE__FRONTEND_DIR="''${OPENPIPE_SERVICE__FRONTEND_DIR:-${frontend}}"
              exec ${venv}/bin/openpipe "$@"
            '';
          };

          # Container entrypoint: brings up the Docker engine per OPENPIPE_DOCKER__MODE, then runs the server.
          # The script lives in docker/ so the Dockerfile image shares it byte for byte.
          entrypoint = pkgs.writeShellApplication {
            name = "${pname}-entrypoint";
            runtimeInputs = runtimeTools;
            excludeShellChecks = [ "SC2317" ];
            text = ''
              export OPENPIPE_SERVER="''${OPENPIPE_SERVER:-${server}/bin/${pname}-server}"
              ${builtins.readFile ./docker/entrypoint.sh}
            '';
          };

          # ---------------------------------------------------------------- OCI image
          # Built from linux packages only. From macOS this needs a linux builder
          # (https://nixos.org/manual/nixpkgs/stable/#sec-darwin-builder).
          linuxSystem =
            {
              "aarch64-darwin" = "aarch64-linux";
              "x86_64-darwin" = "x86_64-linux";
            }
            .${system} or system;
          imageContents = runtimeTools ++ [
            server
            cli
            entrypoint
            pkgs.bashInteractive
            pkgs.dockerTools.fakeNss # /etc/passwd + /etc/group: root and nobody
            pkgs.dockerTools.binSh
            pkgs.dockerTools.usrBinEnv
          ];
          # The image's root file system as one profile: docker/Dockerfile copies its closure into a scratch image.
          rootfs = pkgs.buildEnv {
            name = "${pname}-rootfs";
            paths = imageContents;
            pathsToLink = [
              "/bin"
              "/etc"
              "/usr"
            ];
          };
          imageSpec = {
            name = pname;
            tag = version;
            contents = imageContents;
            extraCommands = ''
              mkdir -p -m 1777 tmp
              mkdir -p var/run var/lib/docker etc/docker projects
              mkdir -p data/state data/workspace data/home
            '';
            config = {
              # dockerd needs root (and --privileged); socket mode works as root too.
              User = "0:0";
              WorkingDir = "/data";
              Entrypoint = [ "${entrypoint}/bin/${pname}-entrypoint" ];
              ExposedPorts."1234/tcp" = { };
              Volumes = {
                "/data" = { };
                "/var/lib/docker" = { };
                "/projects" = { };
              };
              Env = [
                "PATH=/bin:/usr/bin"
                "HOME=/data/home"
                "SSL_CERT_FILE=${caBundle}"
                "NIX_SSL_CERT_FILE=${caBundle}"
                "GIT_SSL_CAINFO=${caBundle}"
                "OPENPIPE_ENV=prod"
                "OPENPIPE_PATHS__DATA_DIR=/data"
                "OPENPIPE_SERVICE__FRONTEND_DIR=${frontend}"
              ];
              Healthcheck = {
                Test = [
                  "CMD"
                  "curl"
                  "-fsS"
                  "http://localhost:1234/alive"
                ];
                Interval = 30000000000;
                Timeout = 5000000000;
                StartPeriod = 60000000000;
                Retries = 3;
              };
              Labels = {
                "org.opencontainers.image.title" = pname;
                "org.opencontainers.image.version" = version;
                "org.opencontainers.image.description" =
                  "Run your Github/Gitlab CI/CD Pipelines locally with ease!";
                "org.opencontainers.image.authors" = "greg0109 <greg.rabago@gmail.com>";
              };
            };
          };
          # `docker` is a compressed tarball (push, `nix-docker-push`); `docker-stream` is a script that streams the
          # layers into `docker load`, so a code change does not re-tar and re-compress all ~100 unchanged layers.
          dockerImage = pkgs.dockerTools.buildLayeredImage imageSpec;
          dockerStream = pkgs.dockerTools.streamLayeredImage imageSpec;

          # ---------------------------------------------------------------- Template tooling
          # `just template-update` / `just ci-switch` need copier. With Nix it comes for free
          # (uv, python and git are put on its PATH, so nothing else has to be installed).
          copier = pkgs.writeShellApplication {
            name = "copier";
            runtimeInputs = [
              pkgs.bash
              pkgs.coreutils
              pkgs.uv
              python
              pkgs.git
            ];
            text = ''
              export UV_PYTHON_DOWNLOADS=never
              export UV_PYTHON="${python.interpreter}"
              exec uv tool run --quiet --from copier --with copier-templates-extensions copier "$@"
            '';
          };

          # ---------------------------------------------------------------- Dev shell tooling
          devTools = [
            copier
            python
            pkgs.uv
            pkgs.just
            pkgs.git
            pkgs.git-lfs
            pkgs.pre-commit
            pkgs.gitleaks
            pkgs.awscli2
            pkgs.google-cloud-sdk
            pkgs.azure-cli
            pkgs.trivy
            pkgs.vulnix
            pkgs.hadolint
            pkgs.nixfmt
            pkgs.statix
            pkgs.deadnix
            pkgs.sops
            pkgs.age
            pkgs.nodejs
          ]
          ++ runtimeTools;
        in
        {
          packages = {
            inherit copier;
            default = server;
            inherit
              server
              cli
              entrypoint
              rootfs
              venv
              frontend
              ;
            docker =
              if pkgs.stdenv.hostPlatform.isLinux then dockerImage else self.packages.${linuxSystem}.docker;
            docker-stream =
              if pkgs.stdenv.hostPlatform.isLinux then
                dockerStream
              else
                self.packages.${linuxSystem}.docker-stream;
          };

          apps = {
            default = {
              type = "app";
              program = "${server}/bin/${pname}-server";
            };
            cli = {
              type = "app";
              program = "${cli}/bin/${pname}";
            };
          };

          devShells.default = pkgs.mkShell {
            packages = devTools;
            env = {
              # uv manages the virtualenv, but Nix owns the interpreter.
              UV_PYTHON_DOWNLOADS = "never";
              UV_PYTHON = python.interpreter;
            };
            shellHook = ''
              unset PYTHONPATH
              echo "OpenPipe dev shell: $(python --version), uv $(uv --version | cut -d' ' -f2)"
            '';
          };

          checks = {
            package = self.packages.${system}.default;
            tests =
              pkgs.runCommand "${pname}-tests"
                {
                  nativeBuildInputs = [
                    devVenv
                    pkgs.git
                  ];
                }
                ''
                  export HOME="$TMPDIR"
                  cp -r ${./tests} tests
                  chmod -R u+w tests
                  pytest tests/small -p no:cacheprovider -p no:randomly
                  touch $out
                '';
          };

          formatter = pkgs.nixfmt;
        };

      # Run the service natively (in addition to the Docker image): see docs/guides/service.md
      flake = {
        nixosModules.default = import ./nix/nixos-module.nix {
          inherit self;
          inherit (inputs) sops-nix;
        };
        darwinModules.default = import ./nix/darwin-module.nix {
          inherit self;
          inherit (inputs) sops-nix;
        };
      };
    };
}

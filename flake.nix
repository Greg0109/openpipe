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
          pythonSet = (pkgs.callPackage pyproject-nix.build.packages { inherit python; }).overrideScope (
            lib.composeManyExtensions [
              pyproject-build-systems.overlays.default
              overlay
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
          # Test environment: runtime + every dependency group from pyproject.toml.
          devVenv = pythonSet.mkVirtualEnv "${pname}-dev-env" workspace.deps.all;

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

          # ---------------------------------------------------------------- Service wrapper
          server = pkgs.writeShellApplication {
            name = "${pname}-server";
            text = ''
              export OPENPIPE_ENV="''${OPENPIPE_ENV:-prod}"
              export OPENPIPE_SERVICE__FRONTEND_DIR="''${OPENPIPE_SERVICE__FRONTEND_DIR:-${frontend}}"
              exec ${venv}/bin/uvicorn --host 0.0.0.0 --port 1234 openpipe.app:app "$@"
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
          dockerImage = pkgs.dockerTools.buildLayeredImage {
            name = pname;
            tag = version;
            contents = [
              pkgs.cacert
              pkgs.bashInteractive
              pkgs.coreutils
            ];
            config = {
              Entrypoint = [ "${server}/bin/${pname}-server" ];
              ExposedPorts."1234/tcp" = { };
              Env = [ "OPENPIPE_ENV=prod" ];
              Labels = {
                "org.opencontainers.image.title" = pname;
                "org.opencontainers.image.version" = version;
                "org.opencontainers.image.description" = "Run your Github/Gitlab CI/CD Pipelines locally with ease!";
                "org.opencontainers.image.authors" = "greg0109 <greg.rabago@gmail.com>";
              };
            };
          };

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
            pkgs.trivy
            pkgs.vulnix
            pkgs.hadolint
            pkgs.nixfmt
            pkgs.statix
            pkgs.deadnix
            pkgs.nodejs
          ];
        in
        {
          packages = {
            inherit copier;
            default = server;
            inherit server venv;
            inherit frontend;
            docker =
              if pkgs.stdenv.hostPlatform.isLinux then dockerImage else self.packages.${linuxSystem}.docker;
          };

          apps.default = {
            type = "app";
            program = "${server}/bin/${pname}-server";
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
            tests = pkgs.runCommand "${pname}-tests" { nativeBuildInputs = [ devVenv ]; } ''
              cp -r ${./tests} tests
              chmod -R u+w tests
              pytest tests/small -p no:cacheprovider -p no:randomly
              touch $out
            '';
          };

          formatter = pkgs.nixfmt;
        };
    };
}

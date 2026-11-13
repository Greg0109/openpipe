# NixOS module: run OpenPipe as a systemd service (no Docker needed).
#
#   inputs.openpipe.url = "git+https://.../openpipe";
#   modules = [ inputs.openpipe.nixosModules.default ];
#   services.openpipe.enable = true;
#
# See docs/guides/service.md.
{
  self,
  sops-nix,
}:
{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.services.openpipe;
  unit = "openpipe";
in
{
  imports = [ sops-nix.nixosModules.sops ];
  options.services.openpipe = {
    enable = lib.mkEnableOption "OpenPipe";

    package = lib.mkOption {
      type = lib.types.package;
      default = self.packages.${pkgs.stdenv.hostPlatform.system}.default;
      defaultText = lib.literalExpression "openpipe.packages.\${system}.default";
      description = "Package providing bin/openpipe-server.";
    };

    host = lib.mkOption {
      type = lib.types.str;
      default = "0.0.0.0";
      description = "Address the HTTP server binds to.";
    };

    port = lib.mkOption {
      type = lib.types.port;
      default = 1234;
      description = "Port the HTTP server listens on.";
    };

    openFirewall = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Open the service port in the firewall.";
    };

    environment = lib.mkOption {
      type = lib.types.attrsOf lib.types.str;
      default = { };
      example = {
        OPENPIPE_ENV = "prod";
      };
      description = "Extra (non-secret) environment variables.";
    };

    environmentFile = lib.mkOption {
      type = lib.types.nullOr lib.types.path;
      default = null;
      description = "File with KEY=value lines, loaded by systemd. Keep it outside the Nix store.";
    };

    allowedHosts = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      example = [ "myhost.tailnet.ts.net" ];
      description = "Host names accepted by OpenPipe (OPENPIPE_SECURITY__ALLOWED_HOSTS). Unset when empty.";
    };

    tailscaleServe = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Expose the port on the tailnet only via `tailscale serve --tcp`. Needs services.tailscale.";
    };

    secretsFile = lib.mkOption {
      type = lib.types.nullOr lib.types.path;
      default = null;
      example = lib.literalExpression "./secrets/secrets.env";
      description = ''
        sops-encrypted dotenv file (`just secrets-edit`). It is decrypted at activation by sops-nix
        (configure `sops.age.keyFile` or `sops.age.sshKeyPaths` on the host) and loaded as EnvironmentFile.
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    networking.firewall.allowedTCPPorts = lib.mkIf cfg.openFirewall [ cfg.port ];

    systemd.services."${unit}-tailscale" = lib.mkIf cfg.tailscaleServe (
      let
        tailscale = "${config.services.tailscale.package}/bin/tailscale";
        port = toString cfg.port;
      in
      {
        description = "Expose OpenPipe on the tailnet only";
        wantedBy = [ "multi-user.target" ];
        after = [
          "tailscaled.service"
          "${unit}.service"
        ];
        wants = [ "tailscaled.service" ];
        partOf = [ "${unit}.service" ];
        serviceConfig = {
          Type = "oneshot";
          RemainAfterExit = true;
          ExecStartPre = pkgs.writeShellScript "wait-for-tailscale" ''
            for i in $(seq 1 30); do
              ${tailscale} status >/dev/null 2>&1 && exit 0
              sleep 1
            done
            exit 1
          '';
          ExecStart = "${tailscale} serve --bg --tcp ${port} tcp://127.0.0.1:${port}";
          ExecStop = "${tailscale} serve --tcp ${port} off";
          Restart = "on-failure";
          RestartSec = 3;
        };
      }
    );

    sops.secrets."${unit}-env" = lib.mkIf (cfg.secretsFile != null) {
      sopsFile = cfg.secretsFile;
      format = "dotenv";
      restartUnits = [ "${unit}.service" ];
    };

    systemd.services.${unit} = {
      description = "OpenPipe";
      wantedBy = [ "multi-user.target" ];
      wants = [ "network-online.target" ];
      after = [ "network-online.target" ];
      environment = {
        OPENPIPE_ENV = "prod";
        OPENPIPE_PATHS__DATA_DIR = "/var/lib/${unit}";
        OPENPIPE_HOST = cfg.host;
        OPENPIPE_PORT = toString cfg.port;
        OPENPIPE_PATHS__DATA_DIR = "/var/lib/${unit}"; # = StateDirectory
      }
      // lib.optionalAttrs (cfg.allowedHosts != [ ]) {
        OPENPIPE_SECURITY__ALLOWED_HOSTS = builtins.toJSON cfg.allowedHosts;
      }
      // cfg.environment;
      serviceConfig = {
        ExecStart = "${cfg.package}/bin/openpipe-server";
        EnvironmentFile =
          lib.optional (cfg.environmentFile != null) "-${toString cfg.environmentFile}"
          ++ lib.optional (cfg.secretsFile != null) config.sops.secrets."${unit}-env".path;
        DynamicUser = true;
        StateDirectory = unit;
        Restart = "on-failure";
        RestartSec = 5;
        # Hardening
        NoNewPrivileges = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
        PrivateDevices = true;
        ProtectKernelTunables = true;
        ProtectControlGroups = true;
        RestrictSUIDSGID = true;
      };
    };
  };
}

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
        OPENPIPE_HOST = cfg.host;
        OPENPIPE_PORT = toString cfg.port;
        OPENPIPE_PATHS__DATA_DIR = "/var/lib/${unit}"; # = StateDirectory
      }
      // cfg.environment;
      serviceConfig = {
        ExecStart = "${cfg.package}/bin/openpipe-server";
        EnvironmentFile =
          lib.optional (cfg.environmentFile != null) cfg.environmentFile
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

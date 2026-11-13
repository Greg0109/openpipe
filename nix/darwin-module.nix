# nix-darwin module: run OpenPipe as a launchd daemon (no Docker needed).
#
#   modules = [ inputs.openpipe.darwinModules.default ];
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
  envFile =
    if cfg.secretsFile != null then config.sops.secrets."${unit}-env".path else cfg.environmentFile;
  # launchd has no EnvironmentFile: load the KEY=value file in a small wrapper.
  launcher = pkgs.writeShellScript "${unit}-launcher" ''
    ${lib.optionalString (envFile != null) ''
      set -a
      . ${envFile}
      set +a
    ''}
    exec ${cfg.package}/bin/openpipe-server
  '';
in
{
  imports = [ sops-nix.darwinModules.sops ];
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
      default = "127.0.0.1";
      description = "Address the HTTP server binds to.";
    };

    port = lib.mkOption {
      type = lib.types.port;
      default = 1234;
      description = "Port the HTTP server listens on.";
    };

    environment = lib.mkOption {
      type = lib.types.attrsOf lib.types.str;
      default = { };
      description = "Extra (non-secret) environment variables.";
    };

    environmentFile = lib.mkOption {
      type = lib.types.nullOr lib.types.path;
      default = null;
      description = "File with KEY=value lines, sourced before the server starts.";
    };

    secretsFile = lib.mkOption {
      type = lib.types.nullOr lib.types.path;
      default = null;
      example = lib.literalExpression "./secrets/secrets.env";
      description = "sops-encrypted dotenv file, decrypted by sops-nix (set `sops.age.keyFile` on the host).";
    };
  };

  config = lib.mkIf cfg.enable {
    sops.secrets."${unit}-env" = lib.mkIf (cfg.secretsFile != null) {
      sopsFile = cfg.secretsFile;
      format = "dotenv";
    };
    launchd.daemons.${unit} = {
      serviceConfig = {
        ProgramArguments = [ "${launcher}" ];
        EnvironmentVariables = {
          OPENPIPE_ENV = "prod";
          OPENPIPE_HOST = cfg.host;
          OPENPIPE_PORT = toString cfg.port;
          OPENPIPE_PATHS__DATA_DIR = "/var/lib/${unit}";
        }
        // cfg.environment;
        KeepAlive = true;
        RunAtLoad = true;
        StandardOutPath = "/var/log/${unit}.log";
        StandardErrorPath = "/var/log/${unit}.log";
      };
    };
  };
}

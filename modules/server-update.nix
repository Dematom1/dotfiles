# Nightly updates with a way back (scripts/server-update.py). The configuration
# comes from this repository's main branch; nixpkgs comes from the head of its
# release branch, so security fixes arrive without waiting for a lock bump.
{ config, lib, pkgs, username, ... }:

let
  cfg = config.server.update;
  serverUpdate = pkgs.writeShellScriptBin "server-update" ''
    export SERVER_UPDATE_USER=${lib.escapeShellArg username}
    export PATH=${lib.makeBinPath [
      config.nix.package pkgs.systemd pkgs.coreutils pkgs.curl pkgs.iproute2
      pkgs.git config.virtualisation.docker.package
    ]}
    exec ${lib.getExe pkgs.python311} ${../scripts/server-update.py} "$@"
  '';
in
{
  options.server.update = {
    flake = lib.mkOption {
      type = lib.types.str;
      default = "github:Dematom1/dotfiles/main";
      description = "Flake that holds nixosConfigurations.server.";
    };
    window = lib.mkOption {
      type = lib.types.str;
      default = "03:00-05:00";
      description = "Local time in which an update may reboot the server; empty for any time.";
    };
  };

  config = {
    environment.systemPackages = [ serverUpdate ];

    systemd.services.server-update = {
      description = "Install the newest system, going back if it is unhealthy";
      after = [ "network-online.target" "server-update-confirm.service" ];
      wants = [ "network-online.target" ];
      # A switch must not stop the run that is performing it.
      restartIfChanged = false;
      unitConfig.X-StopOnRemoval = false;
      environment.SERVER_UPDATE_WINDOW = cfg.window;
      serviceConfig = {
        Type = "oneshot";
        ExecStart = lib.escapeShellArgs [
          (lib.getExe serverUpdate) "update"
          "--flake" cfg.flake
          "--override" "nixpkgs-nixos=github:NixOS/nixpkgs/nixos-26.05"
        ];
      };
    };
    systemd.timers.server-update = {
      wantedBy = [ "timers.target" ];
      timerConfig = {
        OnCalendar = "03:15";
        RandomizedDelaySec = "30min";
        Persistent = true;
      };
    };

    # Judges a system an update booted into, once it is up.
    systemd.services.server-update-confirm = {
      description = "Keep or undo the system the last update installed";
      wantedBy = [ "multi-user.target" ];
      after = [ "multi-user.target" "network-online.target" ];
      wants = [ "network-online.target" ];
      restartIfChanged = false;
      unitConfig = {
        X-StopOnRemoval = false;
        ConditionPathExists = "/var/lib/server-update/pending";
      };
      serviceConfig = {
        Type = "oneshot";
        ExecStart = "${lib.getExe serverUpdate} confirm";
      };
    };
  };
}

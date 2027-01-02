# The always-on agent server: the home of the Infinitary first mate, which also
# runs its crew's Linux work. See README.md "Agent server".
#
#   nixos-rebuild switch --flake .#server
{ config, lib, pkgs, username, ... }:

let
  # What prebuilt binaries such as a test browser a project downloads, or the
  # Claude Code installer's client, expect to find on an ordinary distribution.
  prebuiltLibraries = with pkgs; [
    stdenv.cc.cc.lib zlib openssl curl icu
    alsa-lib at-spi2-atk at-spi2-core atk cairo cups dbus expat fontconfig freetype
    glib gtk3 libdrm libgbm libGL libxkbcommon nspr nss pango systemd
    libx11 libxcb libxcomposite libxdamage libxext libxfixes libxrandr
  ];
in
{
  imports = [
    ../modules/linux-base.nix
    ../modules/server-update.nix
    ./server-hardware.nix
  ];

  options.server = {
    hardwareReady = lib.mkOption {
      type = lib.types.bool;
      description = "Whether server-hardware.nix describes the real machine.";
    };
    sshKeys = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      description = "SSH public keys that may log in as the admin account.";
    };
  };

  config = {
    assertions = [{
      assertion = config.server.hardwareReady -> config.server.sshKeys != [ ];
      message = "server.sshKeys is empty: a key-only server would have no way in.";
    }];
    # server-update installs only a system that carries this file.
    environment.etc."server-hardware-ready" = lib.mkIf config.server.hardwareReady { text = ""; };

    networking.hostName = "agent-server";
    time.timeZone = "America/Edmonton";

    boot.loader.systemd-boot = {
      enable = true;
      configurationLimit = 10;
    };
    # A failed boot reboots instead of waiting at a prompt nobody sees, so the
    # firmware's next start takes the previous system (server-update.py).
    boot.kernelParams = [ "panic=30" ];
    systemd.enableEmergencyMode = false;

    # Every update reboots, and boot must not wait for tool downloads.
    home-manager.users.${username}.agentToolingAfterBoot = true;

    # Always on.
    systemd.targets.sleep.enable = false;

    users.users.${username} = {
      extraGroups = [ "kvm" "libvirtd" ];
      openssh.authorizedKeys.keys = config.server.sshKeys;
      # Infinitary runs as this account's service with nobody logged in.
      linger = true;
    };

    # --- Network -----------------------------------------------------------
    # `sudo tailscale up` joins the server to the tailnet once, by hand.
    services.tailscale.enable = true;
    # Infinitary's connection port: other devices reach it over Tailscale only.
    networking.firewall.interfaces.tailscale0.allowedTCPPorts = [ 47623 ];
    # Docker publishes ports past the NixOS firewall, so publish to this
    # computer only unless a container names another address.
    virtualisation.docker.daemon.settings = {
      ip = "127.0.0.1";
      default-network-opts.bridge."com.docker.network.bridge.host_binding_ipv4" = "127.0.0.1";
    };

    # --- Infinitary --------------------------------------------------------
    # The app writes its own user service (`infinitary start-at-boot`, or the
    # first mate's move), which starts this system-profile command.
    environment.systemPackages = with pkgs; [
      infinitary
      chromium
      qemu_kvm virt-manager
      sqlite
    ];
    # Secrets: Infinitary's approval action and TPM custody of its key.
    security.polkit.enable = true;
    security.tpm2.enable = true;

    # --- Crew work ---------------------------------------------------------
    virtualisation.libvirtd.enable = true;
    programs.nix-ld = {
      enable = true;
      libraries = prebuiltLibraries;
    };
    fonts.packages = with pkgs; [ liberation_ttf noto-fonts noto-fonts-color-emoji ];
    environment.sessionVariables.CHROME_DEVTOOLS_AXI_EXECUTABLE_PATH = lib.getExe pkgs.chromium;

    # --- The first mate's record ------------------------------------------
    # Dated copies of the databases, for undoing damage that a live copy on
    # another computer would mirror.
    systemd.services.infinitary-record-snapshot = {
      description = "Snapshot the first mate's databases";
      serviceConfig = {
        Type = "oneshot";
        User = username;
        UMask = "0077";
        ExecStart = lib.getExe (pkgs.writeShellApplication {
          name = "infinitary-record-snapshot";
          runtimeInputs = [ pkgs.sqlite pkgs.coreutils pkgs.findutils ];
          text = builtins.readFile ../scripts/infinitary-record-snapshot.sh;
        });
      };
    };
    systemd.timers.infinitary-record-snapshot = {
      wantedBy = [ "timers.target" ];
      timerConfig = { OnCalendar = "daily"; Persistent = true; };
    };

    nix.gc = {
      automatic = true;
      dates = "weekly";
      options = "--delete-older-than 30d";
    };
  };
}

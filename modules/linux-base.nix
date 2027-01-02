# Shared by the NixOS hosts (hosts/sandbox.nix, hosts/server.nix): key-only SSH,
# the admin account, Docker with gVisor and a firewall that admits only SSH.
{ pkgs, username, ... }:

{
  nixpkgs.hostPlatform = "x86_64-linux";
  nixpkgs.config.allowUnfree = true;
  system.stateVersion = "26.05";

  # Flakes on a fresh box, so `nixos-rebuild --flake` works out of the box.
  nix.settings.experimental-features = [ "nix-command" "flakes" ];

  # --- SSH: key-based auth only ------------------------------------------
  services.openssh = {
    enable = true;
    settings = {
      PasswordAuthentication = false;
      KbdInteractiveAuthentication = false;
      PermitRootLogin = "no";
    };
  };

  # --- captain account ----------------------------------------------------
  # Home Manager (wired in flake.nix) owns captain's shell/CLI environment.
  users.users.${username} = {
    isNormalUser = true;
    home = "/home/${username}";
    # wheel = sudo; docker = talk to the Docker daemon socket without sudo.
    extraGroups = [ "wheel" "docker" ];
    shell = pkgs.zsh;
  };
  # Login is key-only, so a password prompt on sudo would just block automation.
  security.sudo.wheelNeedsPassword = false;

  # Wire zsh into the system so Home Manager's zsh config has a login shell.
  programs.zsh.enable = true;

  # --- Container runtime: Docker + gVisor --------------------------------
  # Plain Docker (human decision key=podman-docker-socket): the isolation for
  # AI-authored workloads comes from a gVisor-sandboxed plane, not from the
  # container runtime, so a standard rootful Docker daemon is fine. gVisor's
  # runsc is registered as an *available* runtime but deliberately NOT the
  # default - runc stays default, and the sandbox plane opts in per workload
  # with `docker run --runtime=runsc`.
  virtualisation.docker = {
    enable = true;
    daemon.settings.runtimes.runsc.path = "${pkgs.gvisor}/bin/runsc";
  };

  # --- Baseline AI/dev tooling (system-wide) -----------------------------
  # Language-specific toolchains and the portable CLI stack come from Home
  # Manager (see home.nix); this is the minimal system-level build toolchain.
  environment.systemPackages = with pkgs; [
    git gh curl wget
    gcc gnumake pkg-config
    docker-compose
  ];

  # Only SSH is reachable from outside.
  networking.firewall = {
    enable = true;
    allowedTCPPorts = [ 22 ];
  };
}

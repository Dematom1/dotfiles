# Headless AI sandbox server (NixOS). Provider-agnostic: no cloud-vendor
# assumptions, so this applies to any provisioned x86_64-linux box (bare metal,
# a droplet, an EC2/GCE instance, a local VM):
#
#   nixos-rebuild switch --flake .#sandbox
#
# The operator supplies the machine-specific disk/boot layout by generating
# hardware-configuration.nix on the box (`nixos-generate-config`) and importing
# it, or by overriding the lib.mkDefault placeholders below. Those placeholders
# exist only so `nix build .#nixosConfigurations.sandbox.config.system.build.toplevel`
# evaluates and builds without a real machine attached.
{ lib, modulesPath, username, ... }:

{
  imports = [
    ../modules/linux-base.nix
    # Broad virtualized-provider compatibility (virtio disk/net, cloud drivers).
    # Harmless on bare metal.
    (modulesPath + "/profiles/qemu-guest.nix")
  ];

  # --- Placeholder boot + filesystem -------------------------------------
  # Overridden by the host's real hardware-configuration.nix. Kept as
  # lib.mkDefault so importing that file wins without a merge conflict.
  boot.loader.grub.enable = lib.mkDefault true;
  boot.loader.grub.device = lib.mkDefault "/dev/sda";
  fileSystems."/" = lib.mkDefault {
    device = "/dev/disk/by-label/nixos";
    fsType = "ext4";
  };

  networking.hostName = "sandbox";

  time.timeZone = lib.mkDefault "UTC";

  users.users.${username}.openssh.authorizedKeys.keys = [
    # Add captain's SSH public key(s) here before applying, e.g.
    # "ssh-ed25519 AAAA... captain@laptop"
    # Alternatively manage them out-of-band (cloud metadata, secrets tooling).
  ];
}

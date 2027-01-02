# Everything that depends on the physical server: disks, boot, CPU and who may
# log in. Fill it in when the machine exists, commit it, and set
# server.hardwareReady. Until then the server never installs an update, so it
# cannot replace a working disk layout with these placeholders. See README.md
# "Agent server".
{ ... }:

{
  server.hardwareReady = false;

  # SSH public keys that may log in as captain.
  server.sshKeys = [ ];

  # Label the partitions `ESP` and `nixos` when installing, or replace these with
  # what `nixos-generate-config` reports.
  fileSystems."/" = {
    device = "/dev/disk/by-label/nixos";
    fsType = "ext4";
  };
  fileSystems."/boot" = {
    device = "/dev/disk/by-label/ESP";
    fsType = "vfat";
    options = [ "fmask=0077" "dmask=0077" ];
  };

  boot.initrd.availableKernelModules = [ "nvme" "xhci_pci" "ahci" "usbhid" "usb_storage" "sd_mod" ];
  boot.kernelModules = [ "kvm-amd" ];
  boot.loader.efi.canTouchEfiVariables = true;
  hardware.cpu.amd.updateMicrocode = true;
  hardware.enableRedistributableFirmware = true;

  # Add a graphics driver here only if the machine has a card that needs one.
}

# Where home.nix runs the agent tooling reconcile, which downloads what is
# missing. A NixOS host activates Home Manager during boot, so one that must
# come up without waiting for the network sets this.
{ lib, ... }:

{
  options.agentToolingAfterBoot = lib.mkOption {
    type = lib.types.bool;
    default = false;
    description = "Reconcile agent tooling from a user timer instead of during activation.";
  };
}

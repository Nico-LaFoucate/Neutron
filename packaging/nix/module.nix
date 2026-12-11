# NixOS module of the Neutron flake:
#
#   imports = [ neutron.nixosModules.default ];
#   programs.neutron.enable = true;
#
# Adds the neutron-collider package (commands neutron, mudhut, neutron-collider; Collider in the app menu), turns on
# the 64-bit and 32-bit graphics drivers the Wine runtime uses, and loads ntsync (faster apps; kernel 6.14 or newer).
self:
{ config, lib, pkgs, ... }:
let
  cfg = config.programs.neutron;
in
{
  options.programs.neutron = {
    enable = lib.mkEnableOption "Neutron (run Adobe Creative Cloud apps on Linux)";
    package = lib.mkOption {
      type = lib.types.package;
      default = self.packages.${pkgs.stdenv.hostPlatform.system}.default;
      defaultText = lib.literalExpression "neutron.packages.\${system}.default";
      description = "The neutron-collider package to install.";
    };
    ntsync = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Load the ntsync kernel module at boot (Wine's fast synchronization; kernel 6.14 or newer).";
    };
  };

  config = lib.mkIf cfg.enable {
    environment.systemPackages = [ cfg.package ];
    hardware.graphics.enable = true;
    hardware.graphics.enable32Bit = true;
    boot.kernelModules = lib.mkIf cfg.ntsync [ "ntsync" ];
    # Wine opens /dev/ntsync as the user. NixOS 26.11's systemd (262) has no rule for it, so the node would be
    # root-only (checked in the NixOS 26.11 VM, 12-11).
    services.udev.extraRules = lib.mkIf cfg.ntsync ''
      KERNEL=="ntsync", MODE="0666"
    '';
  };
}

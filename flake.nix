# Neutron's official Nix flake: run Adobe Creative Cloud apps on Linux. Not affiliated with Adobe.
#
#   nix run github:Nico-LaFoucate/Neutron                 # opens Collider
#   nix run github:Nico-LaFoucate/Neutron#neutron -- setup
#
# NixOS:
#   inputs.neutron.url = "github:Nico-LaFoucate/Neutron";
#   imports = [ inputs.neutron.nixosModules.default ];
#   programs.neutron.enable = true;
#
# The package installs our released files (packaging/nix/sources.json pins each by sha256) inside an FHS environment;
# `neutron setup` then downloads the Wine runtime and Microsoft's components into the home folder, as everywhere.
{
  description = "Neutron: run Adobe Creative Cloud apps on Linux (CLI, Mud Hut, Collider)";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";   # Neutron is x86_64 only
      pkgs = nixpkgs.legacyPackages.${system};
      neutron-collider = pkgs.callPackage ./packaging/nix/package.nix { };
    in
    {
      packages.${system} = {
        default = neutron-collider;
        inherit neutron-collider;
      };
      apps.${system} = {
        default = {
          type = "app";
          program = "${neutron-collider}/bin/neutron-collider";
          meta.description = "Neutron Collider (the app)";
        };
        neutron-collider = {
          type = "app";
          program = "${neutron-collider}/bin/neutron-collider";
          meta.description = "Neutron Collider (the app)";
        };
        neutron = {
          type = "app";
          program = "${neutron-collider}/bin/neutron";
          meta.description = "The neutron command (CLI)";
        };
        mudhut = {
          type = "app";
          program = "${neutron-collider}/bin/mudhut";
          meta.description = "Mud Hut (Adobe installer helper)";
        };
      };
      overlays.default = final: prev: {
        neutron-collider = final.callPackage ./packaging/nix/package.nix { };
      };
      nixosModules.default = import ./packaging/nix/module.nix self;
    };
}

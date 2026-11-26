{
  config,
  pkgs,
  lib,
  ...
}:

let
  sources = import ../../npins;
  deckcraft = pkgs.callPackage ./deckcraft.nix {
    src = sources.deckcraft;
  };
  gridcraft = pkgs.callPackage ./gridcraft.nix {
    src = sources.gridcraft;
  };
  # add sources with npins add <...>
in
{
  home.packages = [
    deckcraft
    gridcraft
  ];
}

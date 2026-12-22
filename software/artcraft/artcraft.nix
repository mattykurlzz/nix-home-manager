{
  config,
  pkgs,
  lib,
  role,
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
  photocraft = pkgs.callPackage ./photocraft.nix {
    src = sources.photocraft;
  };
  # add sources with npins add <...>
in
{
  home.packages = [
    deckcraft
  ]
  ++ lib.optionals (role == "work") [
    gridcraft
  ]
  ++ lib.optionals (role == "home") [
    photocraft
  ];
}

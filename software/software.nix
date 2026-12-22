{
  config,
  pkgs,
  role,
  hostsLlm,
  lib,
  ...
}:

{
  imports = [
    ./artcraft/artcraft.nix
    ./common.nix
    ./code-editors/code-editors.nix
    #     ./ask-sh.nix
    ./multimedia.nix
    ./rclone.nix
    ./tablet/tablet.nix
    ./yazi.nix
    ./window-manager/window-manager.nix
  ]
  ++ lib.optionals hostsLlm [ ./llm-hosting.nix ];
}

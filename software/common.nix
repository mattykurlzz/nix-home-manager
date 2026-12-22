{
  pkgs,
  lib,
  role,
  ...
}:

{
  home.packages =
    with pkgs;
    [
      kitty
      git
      docker
      docker-compose
      git-graph
      tree

      # For yazi gvfs mount
      glib
      npins
    ]
    ++ lib.optionals (role == "work") [
      pass
      tigervnc
    ];
}

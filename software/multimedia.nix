{ pkgs, role, ... }:

{
  home.packages =
    with pkgs;
    [
      (vivaldi.override {
        commandLineArgs = "--password-store=gnome-libsecret";
      })
      telegram-desktop

    xwayland-satellite
  ] ++ lib.optionals (role == "home") [ 
    spotify
    kdePackages.kdenlive
    vlc
    tor-browser
    discord
    steam
    mangohud
 ] ++ lib.optionals (role == "work") [ 
    mattermost-desktop
 ];

  xdg.mimeApps = {
    enable = true;
    defaultApplications = let
      browser = "vivaldi-stable.desktop";
    in {
      "text/html" = browser;
      "x-scheme-handler/http" = browser;
      "x-scheme-handler/https" = browser;
      "x-scheme-handler/about" = browser;
      "x-scheme-handler/unknown" = browser;
    };
  };
}

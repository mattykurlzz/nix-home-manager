# Huion HS611 tablet support: OpenTabletDriver (pen + settings GUI) and a
# python-evdev daemon that maps the tablet's pad keys and touch strip to niri
# actions.
#
# Architecture:
#   - OpenTabletDriver GUI (otd-gui) is the driver + settings frontend. In
#     OTD 0.6.x the GUI embeds its own daemon (launching otd-gui is sufficient;
#     running otd-daemon separately on top causes a stricter shutdown of the
#     daemon, so we never run a separate headless daemon). It handles pen
#     pressure, area mapping and exposes the virtual pen. It must run inside the
#     niri session (spawned by niri) so it inherits WAYLAND_DISPLAY; a systemd
#     user unit would not get the display env for its GTK window.
#   - The kernel hid-uclogic driver exposes three devices (Pen/Pad/Touch Strip).
#     A udev rule tags the kernel *Pen* device with LIBINPUT_IGNORE_DEVICE so
#     niri only sees OTD's virtual pen (no duplicate cursor).
#   - niri-tablet daemon (./tablet-daemon.py) reads the kernel *Pad* (BTN_0..9)
#     and *Touch Strip* devices and turns them into `niri msg action ...` calls:
#     express keys, pen-movement window switching ("swipe"), and the touch strip.
#
# The otd-gui launch line lives in dotfiles/.config/niri/config.kdl
# (spawn-sh-at-startup) because only niri can hand it WAYLAND_DISPLAY.

{ pkgs, config, lib, isDebian, ... }:

let
  udevRules = builtins.readFile ./99-hs611.rules;
  hs611Udev = pkgs.writeText "99-hs611.rules" udevRules;

  pythonEnv = pkgs.python3.withPackages (ps: [ ps.evdev ]);

  seedSettings = pkgs.writeText "otd-settings.json" (builtins.readFile ./otd-settings.json);
  otdSettingsHome = "%h/.config/OpenTabletDriver";
in
{
  home.packages = [
    pkgs.opentabletdriver
  ];
  # pythonEnv (with evdev) is used only by the niri-tablet service ExecStart,
  # NOT added to home.packages: it conflicts in buildEnv with another python
  # env already present (duplicate bin/pydoc).

  # Provide the udev rules as a normal home file for reference/documentation,
  # and also emit their store path so Debian install can reference them.
  home.file.".config/niri-tablet/99-hs611.rules".text = ''
    # Managed by home-manager (software/tablet/99-hs611.rules).
    # Install on Debian with sudo: install -m 644 ${hs611Udev} /etc/udev/rules.d/99-hs611.rules
    # then: sudo udevadm control --reload && sudo udevadm trigger
    ${udevRules}
  '';

  # Translated pad keys + touch strip into niri actions. Must run while niri is
  # up (it shells out to `niri msg action`), so tie it to graphical-session.
  systemd.user.services.niri-tablet = {
    Unit = {
      Description = "niri-tablet bridge daemon (HS611 pad keys + touch strip)";
      After = [ "niri.service" ];
      Wants = [ "niri.service" ];
    };
    Install = {
      WantedBy = [ "graphical-session.target" ];
    };
    Service = {
      Type = "simple";
      ExecStart = "${pythonEnv}/bin/python ${./tablet-daemon.py}";
      Restart = "on-failure";
      RestartSec = 2;
      # Ensure the daemon can run `niri msg` and the user-facing tools (rofi,
      # obsidian) that the pad bindings spawn, even though it has no session env.
      Environment = "PATH=${pkgs.niri}/bin:${pkgs.rofi}/bin:/run/current-system/sw/bin:/home/imamontov/.nix-profile/bin:/usr/bin:/bin";
    };
  };

  # First run only: seed OTD's settings.json so pressure/area/Rotation=180 are
  # applied immediately. A real file copy (not a store symlink), because the OTD
  # GUI rewrites this file as the user changes settings in the GUI. Later runs
  # leave an existing file untouched.
  home.activation.seedOtdSettings = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
    if [ ! -e "${otdSettingsHome}/settings.json" ]; then
      install -m 600 -D "${seedSettings}" "${otdSettingsHome}/settings.json"
      echo "hs611: seeded OpenTabletDriver settings (Rotation=180, area, pressure)."
    fi
  '';

  # Debian install hook: copy rules to /etc (requires sudo; harmless no-op if
  # already present). NixOS users should add the rules via services.udev instead.
  home.activation.installHs611Udev = lib.mkIf isDebian (lib.hm.dag.entryAfter [ "writeBoundary" ] ''
    if [ -r /etc/udev/rules.d/99-hs611.rules ] && ! diff -q /etc/udev/rules.d/99-hs611.rules ${hs611Udev} >/dev/null 2>&1; then
      echo "hs611: udev rules differ; install with: sudo install -m 644 ${hs611Udev} /etc/udev/rules.d/99-hs611.rules && sudo udevadm control --reload && sudo udevadm trigger"
    elif [ ! -r /etc/udev/rules.d/99-hs611.rules ]; then
      echo "hs611: udev rules not installed. Run: sudo install -m 644 ${hs611Udev} /etc/udev/rules.d/99-hs611.rules && sudo udevadm control --reload && sudo udevadm trigger"
    fi
  '');
}
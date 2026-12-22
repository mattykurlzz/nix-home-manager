#!/usr/bin/env python3
"""niri-tablet daemon: bridge Huion HS611 pad keys + sensor panel + touch strip
to niri and to a virtual input device.

Reads the kernel input devices for the HS611. The pad (the "HUION Huion
Tablet_HS611 Keyboard" device) actually emits keyboard KEY_* codes, frequently
as chord combos (e.g. Super+D, Ctrl+S). The pen is left to the kernel
hid_uclogic driver (niri/libinput); this daemon only reads the pen's ABS_X
non-exclusively to detect pen-lift swipes.

Each configured binding is a *chord*: a set of simultaneously-held pad keys.
When an entire chord is down the daemon fires its action once; when the chord
briefly releases it can fire again. Actions can be:

  - niri actions                (e.g. "open-overview")
  - spawn-sh shell commands     (e.g. rofi, obsidian)
  - virtual mouse buttons       (momentary click, or hold while the chord is held)
  - virtual mouse wheel         (scroll a notch)
  - virtual keyboard combos     (e.g. Ctrl+Z, or a bare key like E)
  - media via playerctl (only if playerctl exists)
  - volume via wpctl (only if wpctl exists)

The virtual input device is created on /dev/uinput (a udev rule grants the
`input` group access). If uinput is unavailable, mouse/scroll/keyboard actions
are logged and skipped; niri and spawn-sh actions still work.

Run as a systemd --user service; it has no NIRI_SOCKET env (user units don't
inherit the session), so it discovers the niri socket on /run/user/<uid> by glob.

Config: ~/.config/niri-tablet/config.json (managed by home-manager).
"""

import glob
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import time

try:
    import evdev
    from evdev import UInput, ecodes
except ImportError:
    print("python-evdev not available", file=sys.stderr)
    sys.exit(1)

CONF_PATH = os.getenv("NIRI_TABLET_CONF", os.path.expanduser("~/.config/niri-tablet/config.json"))
ECODES = evdev.ecodes.ecodes


def keycode(name):
    if isinstance(name, int):
        return name
    try:
        return ECODES[name]
    except KeyError:
        print(f"unknown key name: {name}", file=sys.stderr)
        return None


def parse_chord(spec):
    """Accept 'KEY_A+B', ['KEY_A','KEY_B'], or an int -> set of key codes."""
    if isinstance(spec, int):
        return {spec}
    if isinstance(spec, list):
        parts = spec
    elif isinstance(spec, str):
        parts = [p.strip() for p in spec.split("+") if p.strip()]
    else:
        return None
    codes = set()
    for p in parts:
        c = keycode(p)
        if c is None:
            return None
        codes.add(c)
    return codes


class Niri:
    def __init__(self, socket_glob):
        self.uid = os.getuid()
        self.socket_glob = socket_glob
        self._sock = None
        self._sock_time = 0.0
        self.bin = self._resolve_bin()

    def _resolve_bin(self):
        path = os.environ.get("PATH", "")
        extra = os.path.expanduser("~/.nix-profile/bin") + os.pathsep
        found = shutil.which("niri", path=extra + path)
        return found or "niri"

    def _discover_socket(self):
        cands = glob.glob(self.socket_glob.format(uid=self.uid))
        if not cands:
            return None
        return max(cands, key=lambda p: os.path.getmtime(p))

    def socket(self, force=False):
        now = time.monotonic()
        if force or self._sock is None or now - self._sock_time > 5.0:
            sock = self._discover_socket()
            if sock:
                self._sock = sock
            self._sock_time = now
        return self._sock

    def action(self, spec):
        """spec is a string like 'focus-column-right' or 'spawn-sh kitty'."""
        if not isinstance(spec, str) or not spec:
            return
        sock = self.socket()
        if not sock:
            print(f"[niri] no socket for action '{spec}'", file=sys.stderr)
            return
        tokens = spec.split()
        action, args = tokens[0], tokens[1:]
        cmd = [self.bin, "msg", "action", action]
        if action == "spawn-sh":
            # niri's spawn-sh expects the entire command as a SINGLE argument.
            cmd.append("--")
            cmd.append(" ".join(args))
        else:
            cmd.extend(args)
        env = dict(os.environ)
        env["NIRI_SOCKET"] = sock
        try:
            subprocess.run(
                cmd,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):  # noqa: BLE001
            self._sock = None


class VirtualInput:
    """A uinput device combining mouse buttons + wheel + keyboard keys."""

    ALLOWED = {
        "BTN_LEFT", "BTN_RIGHT", "BTN_MIDDLE",
        "BTN_SIDE", "BTN_EXTRA", "BTN_FORWARD", "BTN_BACK",
        "REL_WHEEL", "REL_HWHEEL",
    }

    def __init__(self, enable_keys=()):
        self.ui = None
        self._warned = False
        keys = {
            c for c in enable_keys
            if isinstance(c, int) and c in ecodes.keys
        }
        # Always allow mouse buttons regardless of enable_keys ordering.
        for name in ("BTN_LEFT", "BTN_RIGHT", "BTN_MIDDLE",
                     "BTN_SIDE", "BTN_EXTRA", "BTN_FORWARD", "BTN_BACK"):
            keys.add(ECODES.get(name, -1))
        try:
            rel = [ecodes.REL_X, ecodes.REL_Y,
                   ecodes.REL_WHEEL, ecodes.REL_HWHEEL]
            if hasattr(ecodes, "REL_WHEEL_HI_RES"):
                rel.append(ecodes.REL_WHEEL_HI_RES)
            if hasattr(ecodes, "REL_HWHEEL_HI_RES"):
                rel.append(ecodes.REL_HWHEEL_HI_RES)
            self.ui = UInput(
                events={
                    ecodes.EV_KEY: sorted(keys),
                    ecodes.EV_REL: rel,
                },
                name="niri-tablet virtual input",
                bustype=ecodes.BUS_VIRTUAL,
            )
        except Exception as e:  # noqa: BLE001
            self.ui = None
            print(f"uinput unavailable: {e}", file=sys.stderr)

    def _emit(self, evtype, code, value):
        if self.ui is None:
            if not self._warned:
                print("virtual input disabled; skipping mouse/keys actions", file=sys.stderr)
                self._warned = True
            return
        try:
            self.ui.write(evtype, code, value)
            self.ui.syn()
        except Exception:  # noqa: BLE001
            pass

    def key(self, code, down):
        self._emit(ecodes.EV_KEY, code, 1 if down else 0)

    def wheel(self, value):
        # A wheel notch (REL_WHEEL +-1).
        self._emit(ecodes.EV_REL, ecodes.REL_WHEEL, value)

    def wheel_hi_res(self, hi_value):
        # High-res wheel: 120 units == 1 notch. Smooth apps can scroll by
        # a fraction of a notch; also nudge REL_WHEEL when a whole notch
        # accumulates (for apps ignoring HI_RES).
        self._emit(ecodes.EV_REL, ecodes.REL_WHEEL_HI_RES, hi_value)

    def close(self):
        if self.ui is not None:
            try:
                self.ui.close()
            except Exception:  # noqa: BLE001
                pass


class Actions:
    """Dispatch one parsed binding's action."""

    def __init__(self, niri, vinput, cfg):
        self.niri = niri
        self.vi = vinput
        self.cfg = cfg
        self._tools = {}

    def _tool(self, name, *cmds):
        if name not in self._tools:
            path = shutil.which(name)
            self._tools[name] = path if path else None
        return self._tools[name]

    def run(self, action):
        """action is a dict: {type, value}. May return True if it did something."""
        atype = action.get("type")
        value = action.get("value", "")

        if atype == "niri":
            self.niri.action(str(value))
            return True

        if atype == "spawn-sh":
            self.niri.action(f"spawn-sh {value}")
            return True

        if atype in ("mouse", "mousehold", "mouse_release"):
            code = keycode(str(value))
            down = atype != "mouse_release"
            self.vi.key(code, down)
            if atype == "mouse":
                self.vi.key(code, False)
            return True

        if atype == "keys":
            codes = parse_chord(value) or set()
            for c in codes:
                self.vi.key(c, True)
            for c in codes:
                self.vi.key(c, False)
            return True

        if atype == "scroll":
            self.vi.wheel(int(value))
            return True

        if atype == "media":
            playerctl = self._tool("playerctl")
            if playerctl:
                subprocess.Popen(
                    [playerctl, str(value)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            return False

        if atype == "volume":
            wpctl = self._tool("wpctl")
            if wpctl:
                if value == "mute":
                    subprocess.Popen([wpctl, "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"])
                elif value == "up":
                    subprocess.Popen([wpctl, "set-volume", "@DEFAULT_AUDIO_SINK@", "5%+"])
                elif value == "down":
                    subprocess.Popen([wpctl, "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"])
                return True
            return False

        return False


class StripScroller:
    """Touch-strip scroller mapping coarse ABS_RX jumps to smooth high-res wheel.

    The strip reports an ABS_RX position (0..7) gated by ABS_MISC contact.
    Each position unit translates to `scale` notches; internally we track
    fractional notches in high-res wheel units (120 == 1 notch). A single
    coarse jump is discharged gradually: each loop pass emits a small, even
    high-res increment until it is used up, giving smooth, continuous scrolling
    instead of discrete whole-notch steps. A whole REL_WHEEL notch is also sent
    whenever 120 high-res units accumulate, so apps ignoring HI_RES still turn.
    There is no momentum: pending scroll is discarded the moment the finger
    lifts.
    """

    HI = 120.0                     # high-res units per wheel notch

    def __init__(self, emit_hi, emit_notch, scale=3.0, invert=False,
                 per_pass=12.0):
        self.emit_hi = emit_hi             # callable(hi_units) -> output
        self.emit_notch = emit_notch       # callable(notches) -> legacy output
        self.scale = scale                 # notches per ABS_RX position unit
        self.invert = invert
        self.per_pass = per_pass           # high-res units emitted each pass
        self.pos = None
        self.touching = False
        self.acc = 0.0                     # pending hi-res units (-120..+)
        self._notch_acc = 0.0              # whole-notch accumulator

    def touch(self, t):
        self.touching = True
        self.pos = None
        self.acc = 0.0
        self._notch_acc = 0.0

    def release(self, t):
        self.touching = False
        self.acc = 0.0

    def update(self, pos, t):
        if self.pos is not None and self.touching:
            self.acc += (pos - self.pos) * self.scale * self.HI
        self.pos = pos

    def active(self):
        return self.touching

    def tick(self, t):
        """Emit a fixed high-res increment in the pending direction."""
        if not self.touching or abs(self.acc) < 1.0:
            return 0
        step = self.per_pass if self.acc > 0 else -self.per_pass
        self.acc -= step
        hi = -step if self.invert else step
        self.emit_hi(int(hi))
        # Deliver a whole notch to legacy clients as we cross boundaries.
        self._notch_acc -= step
        if abs(self._notch_acc) >= self.HI:
            n = int(self._notch_acc / self.HI)
            self._notch_acc -= n * self.HI
            self.emit_notch(-n if self.invert else n)
        return 1


def tilts(dev, tilt_code):
    return tilt_code in {a for a, _ in dev.capabilities().get(evdev.ecodes.EV_ABS, [])}


def discover(tablet_name):
    """Return {role: InputDevice} for the HS611 roles, classified by node name.

    Under the digimend (hid_uclogic) driver the tablet exposes distinct nodes:
      - Pen:                the drawing pen (BTN_TOOL_PEN), used for swipes.
      - Pad:                the 10 express keys as BTN_0..BTN_9 (codes 256..265).
      - Keyboard:           sensor Super+D / Super+Tab combos.
      - Consumer Control:   sensor media / volume / mute keys.
      - Touch Strip:        the strip, as ABS_RX (0..7) gated by ABS_MISC.
    """
    roles = {"pen": None, "pad": None, "keyboard": None, "consumer": None, "strip": None}
    pen_cands = []
    EV_ABS = evdev.ecodes.EV_ABS
    for path in glob.glob("/dev/input/event*"):
        try:
            dev = evdev.InputDevice(path)
        except (PermissionError, FileNotFoundError):
            continue
        name = dev.name or ""
        if tablet_name and tablet_name.lower() not in name.lower():
            dev.close()
            continue

        caps = dev.capabilities()
        key_codes = set(caps.get(evdev.ecodes.EV_KEY, []))
        pen_btn = getattr(evdev.ecodes, "BTN_TOOL_PEN", None)
        if pen_btn is not None and pen_btn in key_codes:
            pen_cands.append(dev)
            continue

        if "Consumer Control" in name:
            roles["consumer"] = dev
        elif "Touch Strip" in name:
            roles["strip"] = dev
        elif "Keyboard" in name:
            roles["keyboard"] = dev
        elif "Pad" in name and "Group" not in name:
            roles["pad"] = dev
        else:
            dev.close()

    if pen_cands:
        tilt = getattr(evdev.ecodes, "ABS_TILT_X", -1)
        best = next(
            (d for d in pen_cands if " Pen" in d.name and tilts(d, tilt)),
            next((d for d in pen_cands if tilts(d, tilt)), pen_cands[0]),
        )
        roles["pen"] = best
        for d in pen_cands:
            if d is not best:
                d.close()
    for k in list(roles):
        if roles[k] is None:
            roles.pop(k)
    return roles


class Binding:
    """A pad chord -> action mapping.

    A binding has either a `hold` action (fired with a synthetic mouse-button
    press when the chord begins and a release when it ends) or a `click`
    action (fired once each time the chord fully activates).
    """

    def __init__(self, keys, hold_action, click_action):
        self.keys = keys               # set of key codes
        self.hold_action = hold_action  # dict fired while held (or None)
        self.click_action = click_action  # dict fired once per activation (or None)

    def on_press(self, actions):
        # Entered a fully-held state.
        if self.click_action is not None:
            actions.run(self.click_action)
        if self.hold_action is not None:
            actions.run(self.hold_action)

    def on_release(self, actions):
        if self.hold_action is not None:
            actions.run({"type": "mouse_release", "value": self.hold_action.get("value")})


def build_bindings(cfg):
    """Parse cfg['pad'] list of {keys, hold, click} into Binding objects."""
    bindings = []
    raw = cfg.get("pad", [])
    if isinstance(raw, dict):
        raw = [raw]
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        keys = parse_chord(entry.get("keys"))
        if not keys:
            print(f"pad binding: bad keys {entry.get('keys')!r}, skipping", file=sys.stderr)
            continue
        click = entry.get("click")
        hold = entry.get("hold")
        bindings.append(Binding(keys, hold, click))
    return bindings


def main():
    cfg = {}
    try:
        with open(CONF_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
    except FileNotFoundError:
        print(f"config not found: {CONF_PATH}", file=sys.stderr)
    except json.JSONDecodeError as e:
        print(f"config parse error: {e}", file=sys.stderr)
        return

    binding_entries = cfg.get("pad", [])
    if isinstance(binding_entries, dict):
        binding_entries = [binding_entries]
    wanted_keys = set()
    for entry in binding_entries:
        if not isinstance(entry, dict):
            continue
        for act in (entry.get("click"), entry.get("hold")):
            if act and act.get("type") in ("mouse", "mousehold", "mouse_release"):
                c = keycode(str(act.get("value")))
                if c is not None:
                    wanted_keys.add(c)
            elif act and act.get("type") == "keys":
                wanted_keys |= (parse_chord(str(act.get("value"))) or set())

    niri = Niri(cfg.get("socket_glob", "/run/user/{uid}/niri.wayland-*.sock"))
    vi = VirtualInput(enable_keys=wanted_keys)
    actions = Actions(niri, vi, cfg)

    bindings = build_bindings(cfg)

    swipe_cfg = cfg.get("swipe", {})
    pnav_cfg = cfg.get("pen_nav", {})
    strip_cfg = cfg.get("touch_strip", {})

    swipe_key = parse_chord(swipe_cfg.get("trigger"))
    if swipe_key:
        swipe_trigger = next(iter(swipe_key))
    else:
        swipe_trigger = None
    swipe_threshold = int(swipe_cfg.get("threshold", 3000))
    swipe_right = swipe_cfg.get("right", "focus-column-right-or-first")
    swipe_left = swipe_cfg.get("left", "focus-column-left-or-last")
    swipe_cooldown = float(swipe_cfg.get("cooldown_ms", 350)) / 1000.0

    pnav_trigger = parse_chord(pnav_cfg.get("trigger"))
    pnav_thr_x = int(pnav_cfg.get("threshold_x", 3000))
    pnav_thr_y = int(pnav_cfg.get("threshold_y", 2200))
    pnav_cooldown = float(pnav_cfg.get("cooldown_ms", 200)) / 1000.0
    pnav_momentum = int(pnav_cfg.get("momentum", 2))
    pnav_right = pnav_cfg.get("right", "focus-column-right-or-first")
    pnav_left = pnav_cfg.get("left", "focus-column-left-or-last")
    pnav_up = pnav_cfg.get("up", "focus-window-up")
    pnav_down = pnav_cfg.get("down", "focus-window-down")

    # Pen-nav is a MODE: the trigger key toggles it on/off (not a hold). While
    # the mode is on, pad bindings are suppressed (no stray clicks) and pen
    # strokes navigate. State is exported to a file (status_file) so waybar can
    # show the current mode.
    status_file = cfg.get("status_file",
                          os.path.expanduser("~/.cache/niri-tablet/mode"))
    status_dir = os.path.dirname(status_file)

    def _status_text():
        return "nav" if pnav_active else "draw"

    def _write_status():
        try:
            os.makedirs(status_dir, exist_ok=True)
            with open(status_file, "w", encoding="utf-8") as f:
                if pnav_active:
                    f.write('{"class":"nav","text":"󰶮","tooltip":"Tablet: navigation mode"}\n')
                else:
                    f.write('{"class":"draw","text":"󰃻","tooltip":"Tablet: draw mode"}\n')
        except OSError:
            pass

    def _toggle_pnav():
        nonlocal pnav_active, pnav_contact, pnav_mom_x, pnav_mom_y
        pnav_active = not pnav_active
        pnav_contact = False
        pnav_mom_x = pnav_mom_y = 0
        if debug:
            print(f"[pnav] {'armed (nav mode)' if pnav_active else 'disarmed (draw mode)'}",
                  file=sys.stderr)
        _write_status()

    if pnav_trigger:
        def _on_reload(signo, frame):
            _toggle_pnav()
        signal.signal(signal.SIGUSR1, _on_reload)

    strip_up = strip_cfg.get("up", "scroll")
    strip_down = strip_cfg.get("down", "scroll")
    strip_scale = float(strip_cfg.get("scroll_per_unit", 3.0))
    strip_invert = bool(strip_cfg.get("invert", False))
    strip_per_pass = float(strip_cfg.get("per_pass", 6.0))
    strip_poll = float(strip_cfg.get("poll_ms", 8)) / 1000.0

    def _strip_emit_notch(notches):
        # Legacy whole-notch fallback (both directions).
        for _ in range(abs(notches)):
            actions.run({"type": "scroll", "value": "1" if notches > 0 else "-1"})

    if hasattr(vi, "wheel_hi_res"):
        _strip_emit_hi = vi.wheel_hi_res
        _strip_emit_notch = vi.wheel
    else:
        # No HI_RES support on this kernel: fall back to whole notches only.
        _strip_emit_hi = lambda hi: None  # noqa: E731
        _strip_emit_notch = _strip_emit_notch

    strip_scroller = StripScroller(
        _strip_emit_hi, _strip_emit_notch,
        scale=strip_scale, invert=strip_invert, per_pass=strip_per_pass)

    print("niri-tablet daemon starting", file=sys.stderr)

    devices = {}    # fd -> InputDevice
    role_of = {}    # fd -> role
    held_of = {}    # fd -> set of currently-down key codes on that node
    last_swipe_fire = 0.0
    swipe_active = False
    swipe_base_x = None
    pnav_active = False
    pnav_contact = False
    pnav_start_x = None
    pnav_start_y = None
    pnav_last_x = None
    pnav_last_y = None
    pnav_mom_x = 0
    pnav_mom_y = 0
    pnav_mom_dir_x = 0
    pnav_mom_dir_y = 0
    pnav_mom_tx = 0.0
    pnav_mom_ty = 0.0
    pnav_last_fire = 0.0
    active_bind = set()  # bindings currently in fully-held state

    tablet_name = cfg.get("tablet_name", "")
    debug = bool(cfg.get("debug"))

    if pnav_trigger:
        _write_status()

    try:
        while True:
            roles_present = set(role_of.values())
            if not {"pen", "pad", "keyboard", "consumer", "strip"}.issubset(roles_present):
                found = discover(tablet_name)
                want_fds = {d.fd for d in found.values() if d is not None}
                for fd in list(devices):
                    if fd not in want_fds:
                        devices.pop(fd, None).close()
                        role_of.pop(fd, None)
                        held_of.pop(fd, None)
                for role, dev in found.items():
                    if dev is not None and role not in role_of.values():
                        if role != "pen":
                            try:
                                dev.grab()
                            except Exception:  # noqa: BLE001
                                pass
                        devices[dev.fd] = dev
                        role_of[dev.fd] = role
                        held_of[dev.fd] = set()
                        print(f"acquired {role}: {dev.name} ({dev.path})", file=sys.stderr)

            if not devices:
                time.sleep(0.5)
                continue

            momentum_pending = pnav_mom_x or pnav_mom_y
            timeout = strip_poll if strip_scroller.active() else (
                pnav_cooldown if momentum_pending else 0.2)
            r, _, _ = select.select(list(devices), [], [], timeout)
            now = time.monotonic()
            for fd in r:
                dev, role = devices[fd], role_of[fd]
                event_lines = []
                try:
                    event_lines = list(dev.read())
                except OSError:
                    devices.pop(fd, None).close()
                    role_of.pop(fd, None)
                    held_of.pop(fd, None)
                    continue

                for ev in event_lines:
                    if ev.type == ecodes.EV_KEY and role == "pen" and ev.code == ecodes.BTN_TOUCH:
                        # Pen-nav counts a completed STROKE: pen must touch the
                        # tablet and move in one motion. On touch-down we arm the
                        # stroke; on touch-up we fire based on displacement and
                        # seed a little momentum that keeps navigating briefly.
                        if debug:
                            print(f"[pnav] pen BTN_TOUCH val={ev.value} active={pnav_active}", file=sys.stderr)
                        if not pnav_active:
                            continue
                        if ev.value == 1 and not pnav_contact:
                            pnav_contact = True
                            pnav_start_x = pnav_last_x
                            pnav_start_y = pnav_last_y
                            pnav_mom_x = pnav_mom_y = 0
                        elif ev.value == 0 and pnav_contact:
                            pnav_contact = False
                            dx = 0 if pnav_start_x is None else (pnav_last_x - pnav_start_x)
                            dy = 0 if pnav_start_y is None else (pnav_last_y - pnav_start_y)
                            if abs(dx) > pnav_thr_x:
                                n = int(abs(dx) / max(pnav_thr_x, 1))
                                niri.action(pnav_right if dx > 0 else pnav_left)
                                pnav_mom_dir_x = 1 if dx > 0 else -1
                                pnav_mom_x = min(n - 1, pnav_momentum)
                                pnav_last_fire = now
                            if abs(dy) > pnav_thr_y:
                                n = int(abs(dy) / max(pnav_thr_y, 1))
                                niri.action(pnav_down if dy > 0 else pnav_up)
                                pnav_mom_dir_y = 1 if dy > 0 else -1
                                pnav_mom_y = min(n - 1, pnav_momentum)
                                pnav_last_fire = now

                    elif ev.type == ecodes.EV_KEY and role in ("pad", "keyboard", "consumer"):
                        name = ecodes.KEY.get(ev.code, f"code{ev.code}")
                        if debug:
                            try:
                                print(f"{role} key: {name} ({ev.code}) value={ev.value}", file=sys.stderr)
                            except Exception:  # noqa: BLE001
                                pass

                        hset = held_of[fd]
                        if ev.value == 0:
                            hset.discard(ev.code)
                        elif ev.value in (1, 2):
                            hset.add(ev.code)

                        # Pen-nav is a MODE toggled by the trigger key (edge
                        # triggered). The trigger fires even while the mode is on
                        # so it can be switched back off. SWIPE trigger (pad-side)
                        # toggles the same way.
                        if ev.value == 1:
                            if pnav_trigger and {ev.code} == pnav_trigger:
                                _toggle_pnav()
                                continue
                            if swipe_trigger and {ev.code} == swipe_trigger:
                                swipe_active = not swipe_active
                                if debug:
                                    print(f"[swipe] {'armed' if swipe_active else 'disarmed'}",
                                          file=sys.stderr)
                                continue

                        # In pen-nav mode, suppress pad/sensor bindings entirely so
                        # holding a stroke never fires a stray click/action.
                        if pnav_active:
                            continue

                        # Re-evaluate every binding against this node's held set:
                        # activate when its chord is fully held, deactivate on release.
                        for b in bindings:
                            complete = b.keys <= hset
                            if complete and b not in active_bind:
                                active_bind.add(b)
                                b.on_press(actions)
                            elif not complete and b in active_bind:
                                active_bind.discard(b)
                                b.on_release(actions)

                    elif ev.type == ecodes.EV_ABS and role in ("pen", "strip"):
                        axis, value = ev.code, ev.value
                        if role == "pen":
                            # Track pen position, used only to measure a stroke's
                            # net displacement on the next BTN_TOUCH release.
                            if axis == ecodes.ABS_X:
                                pnav_last_x = value
                            elif axis == ecodes.ABS_Y:
                                pnav_last_y = value
                        elif role == "strip" and axis == ecodes.ABS_MISC:
                            # 0 -> released, non-zero -> finger present.
                            if value != 0:
                                strip_scroller.touch(now)
                            else:
                                strip_scroller.release(now)
                        elif role == "strip" and axis == ecodes.ABS_RX and strip_scroller.touching:
                            strip_scroller.update(value, now)

            # Drive kinetic strip scrolling each loop pass so momentum can
            # decay smoothly even without new ABS events.
            strip_scroller.tick(now)

            # Pen-nav momentum: after a stroke lifts, keep navigating in the
            # last direction a little longer, spaced by pnav_cooldown.
            if pnav_active and not pnav_contact and momentum_pending:
                if now - pnav_last_fire >= pnav_cooldown:
                    if pnav_mom_x > 0:
                        niri.action(pnav_right if pnav_mom_dir_x > 0 else pnav_left)
                        pnav_mom_x -= 1
                    elif pnav_mom_y > 0:
                        niri.action(pnav_down if pnav_mom_dir_y > 0 else pnav_up)
                        pnav_mom_y -= 1
                    pnav_last_fire = now

    except KeyboardInterrupt:
        pass
    finally:
        for dev in devices.values():
            try:
                dev.ungrab()
            except Exception:  # noqa: BLE001
                pass
            dev.close()
        vi.close()


if __name__ == "__main__":
    main()
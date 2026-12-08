#!/usr/bin/python3
"""Cloud Console system menu. Opened by holding the Xbox button for 3 s or View + Menu for 2 s
(gfn-hotkeys; in Steam only View + Menu, Steam owns the Xbox button), the power key
or Ctrl+Alt+Del. Controller (D-pad/stick, A, B, X, Y) or keyboard.

  Main      switch app, restart the current app, audio, controllers, Bluetooth, settings, sleep, power
  Settings  start-up app, display mode, screen sleep, network (speed test, Wi-Fi, remote-help QR),
            storage (extra disks for Steam), about, updates, save logs to USB, factory reset

Root jobs go through two commands the kiosk user may run with sudo and no password:
/usr/local/bin/gfn-update (updates) and /usr/local/bin/gfn-admin (Wi-Fi, logs, factory reset)."""
import json
import os
import socket
import subprocess
import threading
import time
import urllib.request

import pygame

CFG = os.path.expanduser("~/.config/gfn-appliance")
CHOICE, STARTUP, SLEEP, OUTPUT_CONF = (f"{CFG}/{n}" for n in ("app", "startup", "screen-sleep", "sway-output.conf"))
# Flatpak id per app; Boosteroid is a native .deb (no Flatpak id).
APPS = {"geforcenow": "com.nvidia.geforcenow", "boosteroid": "", "steam": "com.valvesoftware.Steam",
        "moonlight": "com.moonlight_stream.Moonlight"}
NAMES = {"geforcenow": "GeForce NOW", "boosteroid": "Boosteroid", "moonlight": "Moonlight (stream from PC)",
         "steam": "Steam"}
SHORT = {"geforcenow": "GeForce NOW", "boosteroid": "Boosteroid", "moonlight": "Moonlight", "steam": "Steam"}
# Main-menu cards: subtitle and accent colour per app.
CARDS = {"geforcenow": ("Cloud gaming", (118, 185, 0)), "boosteroid": ("Cloud gaming", (255, 140, 66)),
         "steam": ("Big Picture", (102, 160, 230)), "moonlight": ("Stream from your PC", (170, 120, 230))}
HIDDEN = f"{CFG}/hidden-apps"  # one app per line: not shown on the main menu (Settings > Apps)
WORDMARK = "/usr/share/gfn/branding/wordmark.png"


def installed(a):
    if a == "boosteroid":
        import glob
        return bool(glob.glob("/usr/share/applications/[Bb]oosteroid*.desktop"))
    return os.path.isdir(f"/var/lib/flatpak/app/{APPS[a]}") or \
        os.path.isdir(os.path.expanduser(f"~/.local/share/flatpak/app/{APPS[a]}"))


def hidden_apps():
    try:
        return set(open(HIDDEN).read().split())
    except OSError:
        return set()


def shown_apps():
    """Apps on the main menu: installed and not hidden. The running app always shows."""
    hid = hidden_apps()
    out = [a for a in APPS if installed(a) and a not in hid]
    return out if current in out else [current] + out
ADMIN = ["sudo", "-n", "/usr/local/bin/gfn-admin"]
REPO = "NickUK12/cloud-console"
SLEEP_CHOICES = [0, 5, 10, 15, 30, 60]

BG, FG, DIM, ACC, SEL, BAD, WARN = (12, 14, 18), (235, 238, 242), (140, 146, 156), (34, 211, 238), \
    (36, 40, 48), (240, 100, 100), (240, 190, 80)


def read(path, default=""):
    try:
        with open(path) as f:
            return f.read().strip() or default
    except OSError:
        return default


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def sh(cmd, timeout=6, stdin=None):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=stdin).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


current = read(CHOICE, "geforcenow")
if current not in APPS:
    current = "geforcenow"
VERSION = read("/etc/gfn/version", "unknown")
DAEMON = "--daemon" in __import__("sys").argv


class Item:
    """One row. value: shown on the right (with ◀ ▶ when adjust is set). help: one line shown while
    selected. header=True: a group heading, not selectable."""

    def __init__(self, label, act=None, adjust=None, color=None, value=None, help=None, header=False, row=0):
        self.label, self.act, self.adjust, self.color = label, act, adjust, color
        self.value, self.help, self.header, self.row = value, help, header, row


def header(text):
    return Item(text, header=True)


# ---------------------------------------------------------------- actions

class Hide(Exception):
    """Menu closed. Standalone: the process ends. Resident (--daemon): the window stays on
    workspace 2, hidden, and the next open just switches to it."""


def leave():
    raise Hide


def switch(app):
    # Remembers the previous app (double-tap the Xbox button to go back) and stops the running one;
    # gfn-app-loop starts the new one. From the start-up menu it also ends the wait (gfn-home flag).
    sh(["/usr/local/bin/gfn-switch", app])
    leave()


def restart_app():
    if current == "boosteroid":  # ignores a polite stop: force it after 2 s
        sh(["sh", "-c", "pkill -x Boosteroid; sleep 2; pkill -9 -x Boosteroid"], timeout=6)
    else:
        sh(["flatpak", "kill", APPS[current]])  # gfn-app-loop starts it again
    leave()


def power(verb):
    pygame.quit()
    subprocess.run(["systemctl", verb])
    raise SystemExit


def bluetooth():
    if DAEMON:  # run it on top and come back hidden; the resident menu stays loaded
        subprocess.run(["/usr/bin/python3", "/usr/local/lib/gfn/btmenu.py"])
        leave()
    pygame.quit()  # hand over to the Bluetooth menu (same overlay, same lock)
    os.execv("/usr/bin/python3", ["python3", "/usr/local/lib/gfn/btmenu.py"])


def ip_address():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))  # no packet is sent; just picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return None


# ---------------------------------------------------------------- audio (PipeWire via wpctl / pw-dump)

def sinks():
    try:
        data = json.loads(sh(["pw-dump"]) or "[]")
    except ValueError:
        return [], None
    out, default = [], None
    for o in data:
        if o.get("type") == "PipeWire:Interface:Node":
            p = (o.get("info") or {}).get("props") or {}
            if p.get("media.class") == "Audio/Sink":
                out.append((o["id"], p.get("node.name", ""), p.get("node.description") or p.get("node.name", "?")))
        elif o.get("type") == "PipeWire:Interface:Metadata" and (o.get("props") or {}).get("metadata.name") == "default":
            for m in o.get("metadata") or []:
                if m.get("key") == "default.audio.sink":
                    v = m.get("value")
                    if isinstance(v, str):
                        try:
                            v = json.loads(v)
                        except ValueError:
                            v = {}
                    default = (v or {}).get("name")
    return out, default


def sink_label(name, desc):
    if name.startswith("bluez_output"):
        return f"Bluetooth: {desc}"
    if "hdmi" in name.lower() or "HDMI" in desc:
        return "TV (HDMI)"
    if "analog" in name.lower():
        return "Headphones / speakers (jack)"
    return desc


def volume():
    out = sh(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])  # "Volume: 0.40 [MUTED]"
    try:
        return round(float(out.split()[1]) * 100), "MUTED" in out
    except (IndexError, ValueError):
        return None, False


def set_volume(step):
    sh(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"])
    sh(["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"5%{'+' if step > 0 else '-'}"])


def screen_audio():
    vol, muted = volume()
    items = []
    if vol is not None:
        bar = "■" * (vol // 10) + "□" * (10 - vol // 10)
        items.append(Item(f"Volume  {bar}  {'muted' if muted else f'{vol}%'}",
                          lambda: sh(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]), adjust=set_volume))
    out, default = sinks()
    for sid, name, desc in out:
        mark = "●  " if name == default else ""
        items.append(Item(mark + sink_label(name, desc), lambda i=sid: sh(["wpctl", "set-default", str(i)]),
                          color=ACC if name == default else None))
    if not out:
        items.append(Item("No sound outputs found (is the TV on?)", color=DIM))
    items.append(Item("Back", back))
    return "Audio", ["Left / right: volume      A on volume: mute      A on an output: use it"], items


# ---------------------------------------------------------------- controllers

BUTTON_LAYOUT = f"{CFG}/button-layout"  # auto | position (read by gfn-hotkeys too)
LAYOUT_VALUES = ["auto", "position"]


def pad_family(name, vendor=None):
    """xbox | playstation | nintendo | 8bitdo | generic. 8BitDo pads take on the id of the mode
    they're in (X-input looks like Xbox, Switch mode like Nintendo)."""
    n = (name or "").lower()
    if vendor == 0x045E or "xbox" in n or "x-box" in n:
        return "xbox"
    if vendor == 0x054C or "dualsense" in n or "dualshock" in n or n == "wireless controller":
        return "playstation"
    if vendor == 0x057E or "nintendo" in n or "pro controller" in n or "joy-con" in n:
        return "nintendo"
    if "8bitdo" in n or vendor == 0x2DC8:
        return "8bitdo"
    return "generic"


FAMILY_LABEL = {"xbox": "Xbox", "playstation": "PlayStation", "nintendo": "Nintendo layout", "8bitdo": "8BitDo",
                "generic": "Controller"}


def layout_label():
    v = read(BUTTON_LAYOUT, "auto")
    return "Bottom button" if v == "position" else "Automatic"


def modalias_vendor(m):
    """Vendor id from a BlueZ Modalias such as 'usb:v045Ep0B13d0509'."""
    try:
        return int(str(m).split(":v", 1)[1][:4], 16)
    except (IndexError, ValueError):
        return None


def sysfs_batteries():
    """Battery % that pad drivers publish themselves (hid-playstation, hid-nintendo, xpad...),
    keyed by lower-case MAC: covers pads whose battery BlueZ can't read."""
    import glob
    out = {}
    for d in glob.glob("/sys/class/power_supply/*"):
        if read(d + "/scope", "").strip() != "Device" or not os.path.exists(d + "/capacity"):
            continue
        uniq = ""
        for line in read(d + "/device/uevent", "").splitlines():
            if line.startswith("HID_UNIQ="):
                uniq = line.split("=", 1)[1].lower()
        try:
            out[uniq or os.path.basename(d)] = int(read(d + "/capacity", "").strip())
        except ValueError:
            pass
    return out

def screen_controllers():
    items, info = [], ["Select a wireless controller to turn it off"]
    sys_batt = sysfs_batteries()
    try:
        import dbus
        import gfnbt
        b = dbus.SystemBus()
        if b.name_has_owner(gfnbt.BUS):
            objs = gfnbt.objects(b)
            for path, ifaces in objs.items():
                p = ifaces.get(gfnbt.DEVICE)
                if not p or not p.get("Connected") or gfnbt.kind(p) not in ("gamepad", "input"):
                    continue
                batt = ifaces.get("org.bluez.Battery1", {}).get("Percentage")
                if batt is None:
                    batt = sys_batt.get(str(p.get("Address", "")).lower())
                name = str(p.get("Alias", p.get("Name", "Controller")))
                fam = FAMILY_LABEL[pad_family(name, modalias_vendor(p.get("Modalias", "")))]
                label = f"{name}  ·  {fam}     " + (f"battery {int(batt)}%" if batt is not None else "battery unknown")
                color = BAD if batt is not None and int(batt) <= 20 else None
                items.append(Item(label, lambda path=str(path): disconnect(path), color=color))
    except Exception as e:  # no BlueZ / no adapter: still list wired pads
        info.append(f"Bluetooth unavailable ({type(e).__name__})")
    try:
        import evdev
        for path in evdev.list_devices():
            d = evdev.InputDevice(path)
            keys = d.capabilities().get(evdev.ecodes.EV_KEY, [])
            if d.info.bustype == 0x03 and evdev.ecodes.BTN_SOUTH in keys:
                fam = FAMILY_LABEL[pad_family(d.name, d.info.vendor)]
                items.append(Item(f"{d.name}  ·  {fam}     (USB)", color=DIM))
    except Exception:
        pass
    if not items:
        items.append(Item("No controllers connected", color=DIM))
    items.append(Item("Confirm button", lambda: cycle(BUTTON_LAYOUT, LAYOUT_VALUES, 1, "auto"), value=layout_label(),
                      adjust=lambda st: cycle(BUTTON_LAYOUT, LAYOUT_VALUES, st, "auto"),
                      help="Automatic: A confirms on every pad, so on Nintendo-style pads (Switch Pro, 8BitDo in "
                           "Switch mode) that's the right button. Bottom button: always Xbox-style."))
    items.append(Item("How to pair", lambda: go("pair_help"), help="Pairing steps for Xbox, PlayStation, Switch and 8BitDo"))
    items.append(Item("Back", back))
    return "Controllers", info, items


PAIR_TIPS = [
    "Put the controller in pairing mode and it joins by itself in a few seconds.",
    "Xbox: hold the small pair button on top until the logo flashes fast.",
    "PlayStation 4 / 5: hold Share (or Create) + PS until the light bar flashes.",
    "Switch Pro: hold the small sync button on top until the lights run.",
    "8BitDo: switch on in X-input mode (Start + X on most models), then hold pair for 3 s.",
    "Any controller also works plugged in with a USB cable.",
]


def screen_pair_help():
    return "Pairing a controller", PAIR_TIPS, [Item("Back", back)]



def disconnect(path):
    import dbus
    import gfnbt
    try:
        gfnbt.device(dbus.SystemBus(), path).Disconnect(timeout=10)
    except Exception:
        pass
    rebuild()


# ---------------------------------------------------------------- settings

def cycle(path, values, step, default):
    cur = read(path, default)
    i = values.index(cur) if cur in values else 0
    write(path, values[(i + step) % len(values)])
    rebuild()


STARTUP_VALUES = ["menu", "last"] + list(APPS)
HOME_FLAG = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "gfn-home")


def at_home():
    """Box started on the menu and nothing has been picked yet: no app is running."""
    return os.path.exists(HOME_FLAG)


def startup_label():
    v = read(STARTUP, "menu")
    return "show the menu" if v == "menu" else "last used" if v == "last" else SHORT.get(v, v)


def sleep_label():
    v = read(SLEEP, "0")
    return "never" if v in ("0", "") else f"after {v} min idle"


latest = {"state": "idle", "version": None}


def check_latest():
    """Ask GitHub for the newest appliance release (in the background, once per menu opening)."""
    if latest["state"] != "idle":
        return

    def work():
        try:
            req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                         headers={"User-Agent": "cloud-console"})
            tag = json.load(urllib.request.urlopen(req, timeout=8))["tag_name"].lstrip("v")
            newer = [int(x) for x in tag.split(".") if x.isdigit()] > \
                [int(x) for x in VERSION.split(".") if x.isdigit()]
            latest.update(state="done", version=tag if newer else None)
        except Exception:
            latest.update(state="failed")
    latest["state"] = "checking"
    threading.Thread(target=work, daemon=True).start()


def update_value():
    if latest["state"] == "checking":
        return "checking…"
    if latest["state"] == "failed":
        return "offline?"
    return f"{latest['version']} available" if latest["version"] else "Cloud Console up to date"


def status_strip():
    lines, _ = net_info()
    conn = lines[0].split(":", 1)[1].split("(")[0].strip() if lines and ":" in lines[0] else "offline"
    temp = ""
    for hw in sorted(os.listdir("/sys/class/hwmon")):
        if read(f"/sys/class/hwmon/{hw}/name") in ("k10temp", "coretemp"):
            t = read(f"/sys/class/hwmon/{hw}/temp1_input")
            temp = f"CPU {int(t) // 1000}°C" if t.isdigit() else ""
    parts = [f"Version {VERSION}", ip_address() or "not connected", conn, temp]
    return "     ·     ".join(p for p in parts if p)


MOONLIGHT_CONF = os.path.expanduser(
    "~/.var/app/com.moonlight_stream.Moonlight/config/Moonlight Game Streaming Project/Moonlight.conf")
# label, width, height, fps, bitrate (kb/s)
MOONLIGHT_PRESETS = [("1080p 60", 1920, 1080, 60, 30000), ("1440p 60", 2560, 1440, 60, 60000),
                     ("1440p 60 high bitrate", 2560, 1440, 60, 100000), ("4K 60", 3840, 2160, 60, 150000)]


def moonlight_get():
    vals = dict(l.split("=", 1) for l in read(MOONLIGHT_CONF).splitlines() if "=" in l)
    for i, (label, w_, h_, fps, br) in enumerate(MOONLIGHT_PRESETS):
        if vals.get("width") == str(w_) and vals.get("height") == str(h_) and vals.get("bitrate") == str(br):
            return i
    return -1


def moonlight_set(step):
    i = (moonlight_get() + step) % len(MOONLIGHT_PRESETS)
    label, w_, h_, fps, br = MOONLIGHT_PRESETS[i]
    new = {"width": w_, "height": h_, "fps": fps, "bitrate": br}
    lines = read(MOONLIGHT_CONF).splitlines() or ["[General]"]
    if not any(l.strip() == "[General]" for l in lines):
        lines.insert(0, "[General]")
    out, seen = [], set()
    for l in lines:
        k = l.split("=", 1)[0]
        if k in new:
            out.append(f"{k}={new[k]}")
            seen.add(k)
        else:
            out.append(l)
    g = out.index("[General]") + 1
    for k in new:
        if k not in seen:
            out.insert(g, f"{k}={new[k]}")
    # Moonlight writes its settings back when it exits: stop it first, then write, so ours stick.
    if current == "moonlight":
        sh(["flatpak", "kill", APPS["moonlight"]])
        time.sleep(1)
    write(MOONLIGHT_CONF, "\n".join(out) + "\n")
    rebuild()


def moonlight_label():
    i = moonlight_get()
    return MOONLIGHT_PRESETS[i][0] if i >= 0 else "custom"


# Settings: categories in a sidebar on the left, the chosen category's settings in a panel on
# the right. Up/down moves in whichever side has focus; A / right enters the panel, B / left
# (on a row that can't be changed with left/right) goes back to the sidebar.
SETTINGS_CATS = [  # key, name, icon, colour, subtitle
    ("audio", "Audio", "audio", (250, 204, 21), "Speakers, TV or headset, and volume"),
    ("controllers", "Controllers", "pad", (102, 160, 230), "Connected controllers, batteries and buttons"),
    ("bluetooth", "Bluetooth", "bt", (59, 130, 246), "Pair a new controller, headset or keyboard"),
    ("playback", "Playback", "play", (118, 185, 0), "What the box does when it starts and while you play"),
    ("network", "Network", "net", (34, 211, 238), "Connection, speed test and Wi-Fi"),
    ("apps", "Apps", "grid", (255, 140, 66), "Which services appear on the main menu"),
    ("storage", "Storage", "disk", (170, 120, 230), "Extra disks for Steam games"),
    ("system", "Maintenance", "gear", (167, 139, 250), "Updates, password, logs and reset"),
]
set_ui = {"cat": 0, "side": True}


def no_back(items):
    return [i for i in items if i.label != "Back"]


def settings_items(key):
    """(info lines, items) for one Settings category."""
    if key == "playback":
        sleep_vals = [str(v) for v in SLEEP_CHOICES]
        return [], [
            Item("Start-up app", lambda: cycle(STARTUP, STARTUP_VALUES, 1, "menu"), value=startup_label(),
                 adjust=lambda st: cycle(STARTUP, STARTUP_VALUES, st, "menu"),
                 help="What the box shows when it starts: this menu, the last app you used, or always the same app."),
            Item("Display resolution", lambda: go("display"), value=current_mode_label(),
                 help="Resolution and refresh rate sent to the TV. Reverts by itself if the picture doesn't come back."),
            Item("Screen sleep", lambda: cycle(SLEEP, sleep_vals, 1, "0"), value=sleep_label(),
                 adjust=lambda st: cycle(SLEEP, sleep_vals, st, "0"),
                 help="Turns the screen off when no button, key or stick is used for this long. Any input wakes it."),
            Item("Moonlight quality", lambda: moonlight_set(1), value=moonlight_label(), adjust=moonlight_set,
                 help="Resolution and bitrate for streaming from your PC. Higher needs a faster network and PC."),
        ]
    if key == "audio":
        _, info, items = screen_audio()
        return ["Left / right: volume   ·   A on volume: mute   ·   A on an output: use it"], no_back(items)
    if key == "bluetooth":
        return ["Controllers also pair by themselves: just put one in pairing mode."], [
            Item("Pair a new device", bluetooth, help="Scans for nearby controllers, headsets and keyboards."),
            Item("How to pair a controller", lambda: go("pair_help"), help="Steps for Xbox, PlayStation, Switch and 8BitDo")]
    if key == "controllers":
        _, info, items = screen_controllers()
        return info, no_back(items)
    if key == "network":
        lines, _ = net_info()
        return lines[1:4], [
            Item("Network details", lambda: go("network"), value=(lines or [""])[0].split(":", 1)[-1].split("(")[0].strip(),
                 help="Connection details, speed test, Wi-Fi and a QR code for remote help."),
        ]
    if key == "apps":
        _, info, items = screen_apps()
        return info, no_back(items)
    if key == "storage":
        _, info, items = screen_storage()
        return info, no_back(items)
    return [status_strip()], [
        Item("Check for updates", lambda: start_task("Updates", cmd=["sudo", "-n", "/usr/local/bin/gfn-update", "all"],
                                                     finish=update_finish),
             value=update_value(), color=ACC if latest["version"] else None,
             help="Updates Cloud Console, the streaming apps and Ubuntu. Takes a few minutes."),
        Item("Change password", lambda: open_keyboard("New password for the gfn user", password_step2, secret=True),
             help="Password for SSH and sudo. Still \"gfn\" unless you've changed it: worth changing."),
        Item("About this box", lambda: go("about"), help="Versions, graphics, temperatures, uptime and app versions."),
        Item("Save logs to USB stick", lambda: start_task("Save logs", cmd=ADMIN + ["logs"]),
             help="Writes a support bundle (app and system logs) to a plugged-in USB stick."),
        Item("Factory reset", lambda: go("reset"), color=WARN,
             help="Signs out of everything and forgets devices and networks. Apps stay installed."),
    ]


def screen_settings():
    check_latest()
    key = SETTINGS_CATS[set_ui["cat"]][0]
    info, items = settings_items(key)
    return "System", info, items


def settings_nav(dx, dy):
    """Up/down/left/right on the Settings screen."""
    global sel
    if set_ui["side"]:
        if dy:
            set_ui["cat"] = (set_ui["cat"] + dy) % len(SETTINGS_CATS)
            sel = 0
            rebuild()
            if selectable():
                sel = selectable()[0]
        elif dx > 0 and selectable():
            set_ui["side"] = False
        return
    if dy:
        move(dy)
    elif dx:
        it = view[2][sel] if 0 <= sel < len(view[2]) else None
        if it and it.adjust:
            adjust(dx)
        elif dx < 0:
            set_ui["side"] = True


def current_mode_label():
    outs = outputs()
    m = (outs[0].get("current_mode") if outs else None) or {}
    return f"{m['width']} × {m['height']}  {round(m['refresh'] / 1000)} Hz" if m.get("width") else "no screen"


new_password = {"first": ""}


def password_step2(first):
    if len(first) < 4:
        return start_task("Change password", func=lambda out: (out(">> Too short: use at least 4 characters"), False)[1])
    new_password["first"] = first
    open_keyboard("Type the new password again", password_set, secret=True)


def password_set(second):
    if second != new_password["first"]:
        return start_task("Change password", func=lambda out: (out(">> The two passwords didn't match. Nothing changed."), False)[1])
    start_task("Change password", cmd=ADMIN + ["set-password"], stdin=second + "\n")


def update_finish():
    if os.path.exists("/run/gfn-reboot-required"):
        return [Item("Restart now", lambda: power("reboot"))]
    return []


# ---------------------------------------------------------------- display (sway outputs)

def outputs():
    try:
        return [o for o in json.loads(sh(["swaymsg", "-t", "get_outputs", "-r"]) or "[]") if o.get("active")]
    except ValueError:
        return []


def mode_str(m):
    return f"{m['width']}x{m['height']}@{m['refresh'] / 1000:.3f}Hz"


display_undo = {}


def set_mode(out, m):
    old = out.get("current_mode")
    display_undo.update(name=out["name"], old=old, old_conf=read(OUTPUT_CONF), deadline=time.monotonic() + 15)
    if m is None:  # automatic: the TV's best mode at about 60 Hz, nothing saved
        write(OUTPUT_CONF, "")
        m = sorted(out["modes"], key=lambda x: (x["width"] * x["height"], -abs(x["refresh"] - 60000)))[-1]
    else:
        write(OUTPUT_CONF, f"output {out['name']} mode {mode_str(m)}\n")
    sh(["swaymsg", "output", out["name"], "mode", mode_str(m)])
    go("display_confirm")


def keep_mode():
    display_undo.clear()
    back()


def revert_mode():
    if display_undo:
        write(OUTPUT_CONF, display_undo["old_conf"] + ("\n" if display_undo["old_conf"] else ""))
        if display_undo.get("old"):
            sh(["swaymsg", "output", display_undo["name"], "mode", mode_str(display_undo["old"])])
        display_undo.clear()
    back()


def screen_display():
    outs = outputs()
    if not outs:
        return "Display", ["No screen found"], [Item("Back", back)]
    out = outs[0]
    cur = out.get("current_mode") or {}
    seen, modes = set(), []
    for m in sorted(out["modes"], key=lambda x: (x["width"] * x["height"], x["refresh"]), reverse=True):
        key = (m["width"], m["height"], round(m["refresh"] / 1000))
        if key not in seen:
            seen.add(key)
            modes.append(m)
    items = [Item("Automatic (TV's best)", lambda: set_mode(out, None))]
    for m in modes:
        on = (m["width"], m["height"], round(m["refresh"] / 1000)) == \
             (cur.get("width"), cur.get("height"), round(cur.get("refresh", 0) / 1000))
        items.append(Item(f"{'●  ' if on else ''}{m['width']} × {m['height']}   {round(m['refresh'] / 1000)} Hz",
                          lambda m=m: set_mode(out, m), color=ACC if on else None))
    items.append(Item("Back", back))
    return "Display", [f"{out.get('make', '')} {out.get('model', '')} on {out['name']}".strip(),
                       "Streams look best when this matches the app's stream resolution"], items


def screen_display_confirm():
    left = max(0, int(display_undo.get("deadline", 0) - time.monotonic()))
    if display_undo and left <= 0:
        revert_mode()
        return screen_display()
    return "Keep this resolution?", [f"Going back to the old one in {left} s"], \
        [Item("Keep", keep_mode), Item("Go back", revert_mode)]


# ---------------------------------------------------------------- network

def net_info():
    lines, wifi = [], None
    route = None
    try:
        for row in open("/proc/net/route").read().splitlines()[1:]:
            f = row.split()
            if f[1] == "00000000":
                route = f
                break
    except OSError:
        pass
    for d in sorted(os.listdir("/sys/class/net")):
        if os.path.isdir(f"/sys/class/net/{d}/wireless"):
            wifi = d
    if route:
        dev = route[0]
        gw = socket.inet_ntoa(int(route[2], 16).to_bytes(4, "little"))
        if os.path.isdir(f"/sys/class/net/{dev}/wireless"):
            kind = "Wi-Fi"
        else:
            speed = read(f"/sys/class/net/{dev}/speed", "?")
            kind = f"Wired, {speed} Mb/s" if speed not in ("?", "-1") else "Wired"
            if speed not in ("?", "-1") and int(speed) < 1000:
                kind += "  (check the cable: gigabit expected)"
        lines += [f"Connection: {kind}  ({dev})", f"IP address: {ip_address()}     Router: {gw}"]
    else:
        lines.append("Not connected")
    return lines, wifi


def screen_network():
    lines, wifi = net_info()
    items = [Item("Speed test", lambda: start_task("Speed test", func=speedtest)),
             Item("Remote help (QR code)", lambda: go("qr"))]
    if wifi:
        items.append(Item("Wi-Fi", lambda: go("wifi")))
    items.append(Item("Back", back))
    return "Network", lines, items


def speedtest(out):
    out(">> Latency (lower is better)")
    for host, label in (("play.geforcenow.com", "GeForce NOW"), ("1.1.1.1", "Internet")):
        times = []
        for _ in range(6):
            t = time.monotonic()
            try:
                socket.create_connection((host, 443), timeout=3).close()
                times.append((time.monotonic() - t) * 1000)
            except OSError:
                pass
        out(f"{label}: {min(times):.0f} ms" if times else f"{label}: could not connect")
    out(">> Download speed (about 10 seconds)")
    # Cloudflare's test endpoint caps one request at about 25 MB: four parallel streams, repeated.
    got, start, errors = [0], time.monotonic(), []
    url = "https://speed.cloudflare.com/__down?bytes=25000000"

    def stream():
        while time.monotonic() - start < 10:
            try:
                r = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "cloud-console"}),
                                           timeout=10)
                while time.monotonic() - start < 10:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    got[0] += len(chunk)
            except OSError as e:
                errors.append(e)
                return
    workers = [threading.Thread(target=stream, daemon=True) for _ in range(4)]
    for t in workers:
        t.start()
    while any(t.is_alive() for t in workers):
        time.sleep(2)
        out(f"   {got[0] * 8 / (time.monotonic() - start) / 1e6:.0f} Mb/s …")
    if not got[0]:
        out(f"Download test failed: {errors[0] if errors else 'no data'}")
        return False
    mbps = got[0] * 8 / (time.monotonic() - start) / 1e6
    out(f"Download: {mbps:.0f} Mb/s")
    need = "enough for 4K streaming" if mbps >= 45 else "enough for 1080p60" if mbps >= 25 else \
        "enough for 720p only" if mbps >= 15 else "too slow for smooth streaming"
    out(f">> {need}")
    return True


def qr_matrix():
    try:
        import qrcode
        q = qrcode.QRCode(border=2)
        q.add_data(f"ssh gfn@{ip_address()}")
        q.make(fit=True)
        return q.get_matrix()
    except Exception:
        return None


def screen_qr():
    ip = ip_address() or "not connected"
    return "Remote help", [f"Scan for the box's address:  ssh gfn@{ip}", "Password: the one set for the gfn user"], \
        [Item("Back", back)]


# ---------------------------------------------------------------- Wi-Fi (iwd, through gfn-admin)

wifi_state = {"loading": False, "nets": [], "connected": "", "error": ""}


def wifi_scan():
    def work():
        out = sh(ADMIN + ["wifi-list"], timeout=30)
        nets, con, err = [], "", ""
        for line in out.splitlines():
            f = line.split("\t")
            if f[0] == "NODEV":
                err = "No Wi-Fi adapter"
            elif f[0] == "CONNECTED":
                con = f[1] if len(f) > 1 else ""
            elif len(f) >= 2 and f[0].strip():
                nets.append((f[0].strip(), f[1].strip(), f[2].strip() if len(f) > 2 else ""))
        if not out:
            err = "Could not scan"
        wifi_state.update(loading=False, nets=nets, connected=con, error=err)
    wifi_state["loading"] = True
    threading.Thread(target=work, daemon=True).start()


def wifi_connect(ssid, password=""):
    start_task(f"Wi-Fi: {ssid}", cmd=ADMIN + ["wifi-connect", ssid], stdin=password + "\n")


def screen_wifi():
    if wifi_state["loading"]:
        return "Wi-Fi", ["Scanning…"], [Item("Back", back)]
    items = []
    for ssid, sec, sig in wifi_state["nets"]:
        on = ssid == wifi_state["connected"]
        bars = sig.count("*")
        label = f"{'●  ' if on else ''}{ssid}     {'▮' * bars}{'▯' * (4 - bars)}{'' if sec == 'open' else '   (password)'}"
        if sec == "open":
            act = (lambda s=ssid: wifi_connect(s))
        else:
            act = (lambda s=ssid: open_keyboard(f"Password for {s}", lambda pw, s=s: wifi_connect(s, pw), secret=True))
        items.append(Item(label, act, color=ACC if on else None))
    items += [Item("Scan again", wifi_scan), Item("Back", back)]
    info = [wifi_state["error"]] if wifi_state["error"] else \
        [f"Connected to {wifi_state['connected']}" if wifi_state["connected"] else "Not connected to Wi-Fi",
         "Wired Ethernet is still best for streaming"]
    return "Wi-Fi", info, items


# ---------------------------------------------------------------- on-screen keyboard

KB_ROWS = ["1234567890", "qwertyuiop", "asdfghjkl'", "zxcvbnm,.-", "!@#$%&*?_/"]
KB_SPECIAL = ["Shift", "Space", "Delete", "Done"]
kb = {"title": "", "text": "", "done": None, "shift": False, "r": 1, "c": 0, "secret": False}


def open_keyboard(title, done, secret=False):
    kb.update(title=title, text="", done=done, shift=False, r=1, c=0, secret=secret)
    go("keyboard")


def kb_rows():
    rows = [list(r.upper() if kb["shift"] else r) for r in KB_ROWS]
    return rows + [KB_SPECIAL]


def kb_press():
    key = kb_rows()[kb["r"]][kb["c"]]
    if key == "Shift":
        kb["shift"] = not kb["shift"]
    elif key == "Space":
        kb["text"] += " "
    elif key == "Delete":
        kb["text"] = kb["text"][:-1]
    elif key == "Done":
        kb_done()
    else:
        kb["text"] += key


def kb_done():
    stack.pop()  # leave the keyboard; the callback may open the next screen
    kb["done"](kb["text"])


def kb_move(dr, dc):
    rows = kb_rows()
    kb["r"] = (kb["r"] + dr) % len(rows)
    kb["c"] = (kb["c"] + dc) % len(rows[kb["r"]]) if dc else min(kb["c"], len(rows[kb["r"]]) - 1)


def screen_keyboard():
    return kb["title"], ["A: type    X: delete    Y: shift    Start: done    B: cancel"], []


# ---------------------------------------------------------------- about

app_versions = None


def vram():
    for c in sorted(os.listdir("/sys/class/drm")):
        t = read(f"/sys/class/drm/{c}/device/mem_info_vram_total")
        if t.isdigit() and int(t):
            return f"{int(t) / 1073741824:.1f} GB" if int(t) >= 1073741824 else f"{int(t) // 1048576} MB"
    return ""


def screen_about():
    global app_versions
    if app_versions is None:
        app_versions = {}
        for line in sh(["flatpak", "list", "--app", "--columns=application,version"]).splitlines():
            f = line.split("\t")
            if len(f) == 2:
                app_versions[f[0]] = f[1]
    os_name = next((l.split("=", 1)[1].strip('"') for l in read("/etc/os-release").splitlines()
                    if l.startswith("PRETTY_NAME=")), "Linux")
    gpu = next((l.split(": ", 1)[-1] for l in sh(["lspci"]).splitlines() if " VGA " in l or "Display" in l), "?")
    temps = []
    for hw in sorted(os.listdir("/sys/class/hwmon")):
        name = read(f"/sys/class/hwmon/{hw}/name")
        t = read(f"/sys/class/hwmon/{hw}/temp1_input")
        if name in ("k10temp", "coretemp", "amdgpu") and t.isdigit():
            temps.append(f"{'CPU' if name != 'amdgpu' else 'GPU'} {int(t) // 1000}°C")
    up = int(float(read("/proc/uptime", "0").split()[0]))
    mem = {l.split(":")[0]: int(l.split()[1]) for l in read("/proc/meminfo").splitlines() if l.split()[1].isdigit()}
    used = (mem.get("MemTotal", 0) - mem.get("MemAvailable", 0)) / 1048576
    lines = [f"Cloud Console {VERSION}     {os_name}     kernel {os.uname().release}",
             f"Graphics: {gpu[:70]}" + (f"     Video memory {vram()}" if vram() else ""),
             f"Temperature: {', '.join(temps) or 'unknown'}     Up {up // 86400}d {up % 86400 // 3600}h {up % 3600 // 60}m"
             f"     Memory {used:.1f} / {mem.get('MemTotal', 0) / 1048576:.1f} GB",
             f"IP address: {ip_address() or 'not connected'}     Hostname: {socket.gethostname()}", ""]
    if "boosteroid" not in app_versions:
        app_versions["boosteroid"] = sh(["dpkg-query", "-W", "-f=${Version}", "boosteroid"]).strip() or "not installed"
    lines += [f"{SHORT[a]}: {app_versions.get(i or a, 'not installed')}" for a, i in APPS.items()]
    return "About this box", lines, [Item("Back", back)]


# ---------------------------------------------------------------- apps shown on the main menu

def app_locked(a):
    """Why an app can't be hidden ("" if it can): the running app and the start-up app stay."""
    if a == current and not at_home():
        return "in use"
    if a == read(STARTUP, "menu"):
        return "start-up app"
    return ""


def set_app_shown(a, show):
    hid = hidden_apps()
    if show:
        hid.discard(a)
    elif not app_locked(a):
        hid.add(a)
    write(HIDDEN, "\n".join(sorted(hid)) + "\n")


def toggle_app(a):
    set_app_shown(a, a in hidden_apps())


def screen_apps():
    hid = hidden_apps()
    items = []
    for a in APPS:
        if not installed(a):
            items.append(Item(SHORT[a], value="not installed", color=DIM,
                              help=f"{SHORT[a]} isn't installed on this box." +
                                   (" Its installer needs a boosteroid*.deb in payload/extras." if a == "boosteroid" else "")))
            continue
        lock = app_locked(a)
        if lock:  # no arrows: it can't change, and the line says why
            items.append(Item(SHORT[a], lambda: None, value=f"Shown · {lock}",
                              help=("Running now, so it stays on the menu." if lock == "in use" else
                                    "It's the start-up app (Settings), so it stays on the menu.")))
            continue
        shown = a not in hid
        # ◀ = hide, ▶ = show (pressing again does nothing), A switches between them.
        items.append(Item(SHORT[a], lambda a=a: toggle_app(a), adjust=lambda s, a=a: set_app_shown(a, s > 0),
                          value="Shown" if shown else "Hidden", color=None if shown else DIM,
                          help="◀ hide   ▶ show   A: switch. Hidden apps stay installed."))
    items.append(Item("Back", back))
    return "Apps", ["Hide the services you don't use. They stay installed and can be shown again here."], items


# ---------------------------------------------------------------- storage (extra disks for Steam)

disk_state = {"part": None, "disk": None}


def gb(n):
    if n is None:
        return "?"
    n = int(n)
    return f"{n / 1e12:.1f} TB" if n >= 1e12 else f"{n / 1e9:.0f} GB"


def disks():
    try:
        return json.loads(sh(ADMIN + ["disks"], timeout=8) or "[]")
    except ValueError:
        return []


def storage_value():
    st = os.statvfs("/")
    return f"{gb(st.f_bavail * st.f_frsize)} free"


def part_status(p):
    if p["managed"] and p["mount"]:
        return f"✓ Games · {gb(p['free'])} free", ACC
    if p["managed"]:
        return "Set up · not connected", WARN
    if not p["fstype"]:
        return "Empty · format to use", DIM
    if p["fstype"] in ("exfat", "vfat"):
        return f"{p['fstype']} · format to use", DIM
    return f"{p['fstype']} · not set up", DIM


def screen_storage():
    st = os.statvfs("/")
    info = [f"System disk: {gb(st.f_bavail * st.f_frsize)} free of {gb(st.f_blocks * st.f_frsize)}"]
    items = []
    found = disks()
    for d in found:
        items.append(header(f"{d['kind'].upper()}   {d['model'] or d['disk']}   {gb(d['size'])}"))
        if not d["parts"]:
            items.append(Item("Empty disk", lambda d=d: pick_disk(d, None), value="Format for games", color=DIM,
                              help="No partitions on it. Format it to use it for Steam games."))
        for p in d["parts"]:
            val, col = part_status(p)
            items.append(Item(p["label"] or os.path.basename(p["path"]), lambda d=d, p=p: pick_disk(d, p),
                              value=val, color=col, help=f"{p['path']}  ·  {gb(p['size'])}"))
    if not found:
        info += ["", "No extra disks found. Plug in a USB disk or fit an internal one,",
                 "then it shows up here (internal disks after a restart)."]
    items.append(Item("Back", back))
    return "Storage", info, items


def pick_disk(d, p):
    disk_state.update(disk=d, part=p)
    go("disk")


def screen_disk():
    d, p = disk_state["disk"], disk_state["part"]
    name = (p["label"] or os.path.basename(p["path"])) if p else "Empty disk"
    info = [f"{d['kind']}  ·  {d['model'] or d['disk']}  ·  {gb(d['size'])}"]
    items = []
    if p:
        val, col = part_status(p)
        info.append((val, col))
        if p["managed"]:
            items.append(Item("Stop using this disk", lambda: start_task("Stop using", cmd=ADMIN + ["disk-remove", p["path"]],
                                                                       finish=storage_done),
                              help="Unmounts it so you can unplug it. Games on it stay there for later."))
        elif p["fstype"] in ("ext4", "btrfs", "xfs", "ntfs", "ntfs3"):
            items.append(Item("Use for Steam games", lambda: start_task("Set up disk", cmd=ADMIN + ["disk-setup", p["path"]],
                                                                       finish=storage_done),
                              help="Keeps what's on it. Mounts it at every start, then add it in Steam once."))
    items.append(Item("Format for games…", lambda: go("disk_format"), color=WARN,
                      help="Erases the whole disk and makes it ready for Steam (ext4)."))
    items.append(Item("Back", back))
    return name, info, items


def screen_disk_format():
    d = disk_state["disk"]
    what = f"{d['model'] or d['disk']} ({gb(d['size'])}, {d['kind']})"
    return "Format for games", [
        (f"This erases EVERYTHING on {what}:", WARN),
        ("every partition and every file on it, not just the one you picked.", WARN),
        "It becomes one ext4 disk called \"Games\", ready for Steam."], [
        Item("Cancel", back),
        Item(f"Erase {what}", lambda: start_task("Format disk", cmd=ADMIN + ["disk-format", d["disk"]],
                                                 finish=storage_done), color=BAD)]


def storage_done():
    if task.ok:
        return [Item("Back to Storage", back_to_storage)]
    return []


def back_to_storage():
    global sel
    while stack and stack[-1] != "storage":
        stack.pop()
    sel = 0
    rebuild()


# ---------------------------------------------------------------- factory reset

def screen_reset():
    return "Factory reset", [
        ("This signs out of every app, forgets all Bluetooth devices and Wi-Fi networks,", WARN),
        ("removes Moonlight's PC pairing and resets these settings. Then the box restarts.", WARN),
        "Apps stay installed. You will need to sign in again."], [
        Item("Cancel", back),
        Item("Erase everything and restart", lambda: start_task("Factory reset", cmd=ADMIN + ["factory-reset"]),
             color=BAD)]


# ---------------------------------------------------------------- background tasks (updates, logs, ...)

class Task:
    """Runs a command (or a function that reports lines) and collects its output for the screen."""

    def __init__(self, title, cmd=None, func=None, stdin=None, finish=None):
        self.title, self.lines, self.done, self.ok, self.finish = title, [], False, False, finish
        threading.Thread(target=self.work, args=(cmd, func, stdin), daemon=True).start()

    def work(self, cmd, func, stdin):
        try:
            if func:
                self.ok = func(self.lines.append) is not False
            else:
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                     text=True, bufsize=1)
                if stdin is not None:
                    p.stdin.write(stdin)
                    p.stdin.close()
                for line in p.stdout:
                    if line.strip():
                        self.lines.append(line.rstrip())
                self.ok = p.wait() == 0
        except Exception as e:
            self.lines.append(f">> Could not start: {e}")
        self.done = True


task = None


def start_task(title, **kw):
    global task
    task = Task(title, **kw)
    go("task")


def screen_task():
    if not task.done:
        return task.title, [], []
    extra = task.finish() if task.finish else []
    return task.title, [], extra + [Item("Done", back)]


# ---------------------------------------------------------------- main menu

def screen_main():
    # Drawn as a grid (draw_main): app cards, then tools, then power. row = which line it sits on.
    home = at_home()
    items = [Item(SHORT[a], (restart_app if a == current and not home else lambda a=a: switch(a)), value=a, row=0,
                  help=(f"Start {SHORT[a]}" if home else f"Restart {SHORT[a]}" if a == current else f"Switch to {SHORT[a]}"))
             for a in shown_apps()]
    items.append(Item("System", lambda: go("settings"), row=1,
                      help="Audio, controllers, Bluetooth and settings"))
    items.insert(0, Item("Power", lambda: go("power"), row=-1, help="Sleep, restart or shut down"))
    return "", [], items


def screen_system():
    return "System", [], [
        Item("Audio", lambda: go("audio"), help="Speakers, TV or headset, and volume"),
        Item("Controllers", lambda: go("controllers"), help="Connected controllers and battery"),
        Item("Bluetooth", bluetooth, help="Pair a new controller or headset"),
        Item("Settings", lambda: go("settings"), help="Display, network, updates and more"),
        Item("Back", back)]


def screen_power():
    return "Power", [], [
        Item("Sleep", lambda: power("suspend"), help="Press the Xbox button to wake it"),
        Item("Restart", lambda: power("reboot")),
        Item("Shut down", lambda: power("poweroff"), color=BAD),
        Item("Cancel", back)]


# ---------------------------------------------------------------- first-boot wizard

wiz = {"app": None}


def screen_wizard():
    return "Welcome to Cloud Console", [
        "This box plays games streamed from the cloud or from your own PC.",
        "Hold the Xbox button (or View + Menu) for the menu: switch apps, sound, settings, power.",
        "Double-tap it to jump back to the previous app."], [
        Item("Get started", lambda: go("wizard_pad")), Item("Skip setup", wizard_finish)]


def screen_wizard_pad():
    _, _, items = screen_controllers()
    pads = [i for i in items if i.label != "Back"]
    for i in pads:
        i.act = None
        i.color = ACC if "No controllers" not in i.label else DIM
    return "Controller", [
        "Put your controller in pairing mode: it joins by itself in a few seconds. A USB cable works too.",
        "Xbox: hold the pair button on top.   PlayStation: hold Share/Create + PS.",
        "Switch Pro: hold the sync button.   8BitDo: start with Start + X, then hold pair."], pads + [Item("Next", lambda: go("wizard_apps"))]


def screen_wizard_apps():
    _, _, items = screen_apps()
    items[-1] = Item("Next", lambda: go("wizard_app"))
    return "Which services do you use?", ["Hide the ones you don't use. Change it later in Settings > Apps."], items


def screen_wizard_app():
    def pick(a):
        wiz["app"] = a
        go("wizard_password")
    return "What do you want to play?", ["You can switch any time from the menu"], \
        [Item(NAMES[a], lambda a=a: pick(a)) for a in shown_apps()]


def screen_wizard_password():
    return "Password", ["The box is set up with the password \"gfn\". Changing it is a good idea",
                        "if anyone else can reach your network."], [
        Item("Change password", lambda: open_keyboard("New password for the gfn user", password_step2, secret=True)),
        Item("Finish", wizard_finish)]


def wizard_finish():
    write(f"{CFG}/setup-done", time.strftime("%F %T"))
    if wiz["app"]:
        sh(["/usr/local/bin/gfn-switch", wiz["app"]])
    leave()


SCREENS = {"wizard": screen_wizard, "wizard_pad": screen_wizard_pad, "wizard_app": screen_wizard_app,
           "wizard_password": screen_wizard_password,
"main": screen_main, "apps": screen_apps, "wizard_apps": screen_wizard_apps, "storage": screen_storage, "disk": screen_disk, "disk_format": screen_disk_format, "system": screen_system, "power": screen_power, "audio": screen_audio, "controllers": screen_controllers, "pair_help": screen_pair_help,
           "settings": screen_settings, "display": screen_display, "display_confirm": screen_display_confirm,
           "network": screen_network, "qr": screen_qr, "wifi": screen_wifi, "keyboard": screen_keyboard,
           "about": screen_about, "reset": screen_reset, "task": screen_task}
REFRESH = {"audio": 2, "storage": 3, "controllers": 3, "about": 3, "network": 5, "display_confirm": 0.5, "wifi": 0.5, "settings": 1, "task": 0.3, "wizard_pad": 2}

# ---------------------------------------------------------------- navigation

stack, sel, view = [], 0, ("", [], [])
built_at = 0.0


def rebuild():
    global view, built_at, sel, dirty
    dirty = True
    view = SCREENS[stack[-1]]()
    built_at = time.monotonic()
    sel = min(sel, max(len(view[2]) - 1, 0))


saved_sel = {}


def go(name):
    global sel
    if stack:
        saved_sel[stack[-1]] = sel  # B comes back to this row
    stack.append(name)
    sel = 0
    if name == "settings":
        set_ui.update(cat=0, side=True)
    if name == "wifi":
        wifi_scan()
    rebuild()
    if selectable() and sel not in selectable():
        sel = selectable()[0]


def back():
    global sel
    if stack[-1] == "task" and not task.done:
        return  # don't leave mid-job
    if stack[-1] == "display_confirm" and display_undo:
        return revert_mode()
    if stack[-1] == "settings" and not set_ui["side"]:
        set_ui["side"] = True
        return
    stack.pop()
    if not stack:
        leave()
    sel = saved_sel.pop(stack[-1], 0)
    rebuild()


def selectable():
    return [i for i, it in enumerate(view[2]) if it.act]


def move(step):
    global sel
    sel_ok = selectable()
    if not sel_ok:
        return
    if sel not in sel_ok:
        sel = sel_ok[0]
        return
    sel = sel_ok[(sel_ok.index(sel) + step) % len(sel_ok)]


def choose():
    items = view[2]
    if stack[-1] == "settings" and set_ui["side"]:
        if selectable():
            set_ui["side"] = False
        return
    if 0 <= sel < len(items) and items[sel].act:
        items[sel].act()
        if stack:
            rebuild()


def adjust(step):
    items = view[2]
    if 0 <= sel < len(items) and items[sel].adjust:
        items[sel].adjust(step)
        rebuild()


# ---------------------------------------------------------------- drawing

# Controllers through SDL's GameController API: it knows Xbox, PlayStation, Switch, 8BitDo and most
# other pads and reports the face buttons by position (labels off), whatever order the driver uses.
os.environ.setdefault("SDL_GAMECONTROLLER_USE_BUTTON_LABELS", "0")
pygame.init()
pygame.joystick.init()
import pygame._sdl2.controller as sdlc  # noqa: E402
sdlc.init()
pygame.key.set_repeat(400, 60)
scr = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
pygame.mouse.set_visible(False)


def font(size, bold=False):
    # Straight from file: SysFont scans every font, which made the menu slow to appear.
    try:
        return pygame.font.Font("/usr/share/fonts/truetype/noto/NotoSans-%s.ttf" % ("Bold" if bold else "Regular"), size)
    except (OSError, FileNotFoundError):
        return pygame.font.Font(None, size)


SYMBOLS = "/usr/share/fonts/truetype/noto/NotoSansSymbols2-Regular.ttf"
sym_fonts = {}


def text(fnt, txt, color):
    """Render txt; arrows, shapes and bars come from Noto Sans Symbols 2 (Noto Sans draws boxes)."""
    if all(ord(c) < 0x2190 for c in txt):
        return fnt.render(txt, True, color)
    size = fnt.get_height()
    if size not in sym_fonts:
        try:
            sym_fonts[size] = pygame.font.Font(SYMBOLS, int(size * 0.62))
        except (OSError, FileNotFoundError):
            sym_fonts[size] = fnt
    runs, cur = [], ""
    for c in txt:
        sym = ord(c) >= 0x2190
        if runs and runs[-1][0] == sym:
            runs[-1][1] += c
        else:
            runs.append([sym, c])
    imgs = [(sym_fonts[size] if sym else fnt).render(t, True, color) for sym, t in runs]
    out = pygame.Surface((sum(i.get_width() for i in imgs), max(i.get_height() for i in imgs)), pygame.SRCALPHA)
    x = 0
    for i in imgs:
        out.blit(i, (x, (out.get_height() - i.get_height()) // 2))
        x += i.get_width()
    return out


def layout():
    global w, h, u, f_title, f_row, f_small
    w, h = scr.get_size()
    u = max(h // 30, 18)
    f_title, f_row, f_small = font(int(u * 1.6), bold=True), font(int(u * 1.1)), font(int(u * 0.7))


layout()


def centre(fnt, txt, color, y):
    img = text(fnt, txt, color)
    scr.blit(img, ((w - img.get_width()) // 2, y))
    return img.get_height()


def draw_list(items, top):
    two_col = any(it.value is not None or it.header for it in items)
    bw, bh, gap = min(u * 30, w - u * 2), int(u * (1.7 if two_col else 2.0)), u // (4 if two_col else 2)
    rows = max(1, (h - u * 5 - top) // (bh + gap))
    first = min(max(0, sel - rows // 2), max(0, len(items) - rows))
    if first:
        centre(f_small, "▲", DIM, top - u)
    for n, it in enumerate(items[first:first + rows]):
        i = first + n
        x, y = (w - bw) // 2, top + n * (bh + gap)
        if it.header:
            img = f_small.render(it.label, True, ACC)
            scr.blit(img, (x + u // 2, y + bh - img.get_height() - u // 6))
            pygame.draw.line(scr, SEL, (x + u // 2, y + bh), (x + bw - u // 2, y + bh), 2)
            continue
        on = i == sel and it.act
        if on:
            pygame.draw.rect(scr, SEL, (x, y, bw, bh), border_radius=u // 3)
            pygame.draw.rect(scr, ACC, (x, y, bw, bh), 2, border_radius=u // 3)
        color = ACC if on else (it.color or FG)
        img = text(f_row, it.label, color)
        cy = y + (bh - img.get_height()) // 2
        if not two_col:
            scr.blit(img, ((w - img.get_width()) // 2, cy))
            continue
        scr.blit(img, (x + u, cy))
        if it.value is not None:
            val = f"◀  {it.value}  ▶" if it.adjust and on else it.value
            vimg = text(f_row, val, (it.color if it.color and not on else ACC if on else DIM))
            scr.blit(vimg, (x + bw - u - vimg.get_width(), cy))
    if first + rows < len(items):
        centre(f_small, "▼", DIM, top + rows * (bh + gap))
    if 0 <= sel < len(items) and items[sel].help:
        centre(f_small, items[sel].help, FG, h - u * 4)


def draw_qr(top):
    m = qr_matrix()
    if not m:
        centre(f_row, "QR codes need python3-qrcode", DIM, top)
        return top + u * 2
    size = min(h // 2, w // 3)
    cell = max(2, size // len(m))
    x0 = (w - cell * len(m)) // 2
    pygame.draw.rect(scr, (255, 255, 255), (x0, top, cell * len(m), cell * len(m)))
    for r, row in enumerate(m):
        for c, on in enumerate(row):
            if on:
                pygame.draw.rect(scr, (0, 0, 0), (x0 + c * cell, top + r * cell, cell, cell))
    return top + cell * len(m) + u


def draw_keyboard(top):
    shown = "•" * len(kb["text"]) if kb["secret"] else kb["text"]
    box = pygame.Rect((w - u * 30) // 2, top, u * 30, int(u * 2.2))
    pygame.draw.rect(scr, SEL, box, border_radius=u // 3)
    img = text(f_row, (shown + "_")[-40:], FG)
    scr.blit(img, (box.x + u, box.y + (box.h - img.get_height()) // 2))
    y = top + u * 4
    for r, row in enumerate(kb_rows()):
        kw = int(u * 2.6) if r < len(KB_ROWS) else u * 6
        total = len(row) * (kw + u // 3)
        x = (w - total) // 2
        for c, key in enumerate(row):
            rect = pygame.Rect(x + c * (kw + u // 3), y, kw, int(u * 2.4))
            on = (r, c) == (kb["r"], kb["c"])
            pygame.draw.rect(scr, SEL, rect, border_radius=u // 4)
            if on or (key == "Shift" and kb["shift"]):
                pygame.draw.rect(scr, ACC, rect, 2, border_radius=u // 4)
            img = text(f_row if len(key) == 1 else f_small, key, ACC if on else FG)
            scr.blit(img, img.get_rect(center=rect.center))
        y += int(u * 2.8)


def draw_icon(kind, r, col):
    """Small line icons for the Settings sidebar, drawn with shapes (no icon font needed)."""
    cx, cy, k = r.centerx, r.centery, r.w / 56
    lw = max(2, int(3 * k))
    if kind == "play":
        pygame.draw.polygon(scr, col, [(cx - 9 * k, cy - 13 * k), (cx - 9 * k, cy + 13 * k), (cx + 13 * k, cy)])
    elif kind == "pad":
        body = pygame.Rect(0, 0, 34 * k, 20 * k)
        body.center = (cx, cy + 2 * k)
        pygame.draw.rect(scr, col, body, lw, border_radius=int(10 * k))
        pygame.draw.line(scr, col, (cx - 11 * k, cy + 2 * k), (cx - 5 * k, cy + 2 * k), lw)
        pygame.draw.line(scr, col, (cx - 8 * k, cy - 1 * k), (cx - 8 * k, cy + 5 * k), lw)
        pygame.draw.circle(scr, col, (cx + 8 * k, cy + 2 * k), 2.5 * k)
    elif kind == "audio":
        pygame.draw.polygon(scr, col, [(cx - 14 * k, cy - 5 * k), (cx - 7 * k, cy - 5 * k), (cx + 1 * k, cy - 12 * k),
                                       (cx + 1 * k, cy + 12 * k), (cx - 7 * k, cy + 5 * k), (cx - 14 * k, cy + 5 * k)])
        for rad in (7, 13):
            rr = pygame.Rect(0, 0, rad * 2 * k, rad * 2 * k)
            rr.center = (cx + 1 * k, cy)
            pygame.draw.arc(scr, col, rr, -0.8, 0.8, lw)
    elif kind == "bt":
        pts = [(cx - 8 * k, cy - 7 * k), (cx + 8 * k, cy + 7 * k), (cx, cy + 14 * k), (cx, cy - 14 * k),
               (cx + 8 * k, cy - 7 * k), (cx - 8 * k, cy + 7 * k)]
        pygame.draw.lines(scr, col, False, pts, lw)
    elif kind == "net":
        for rad in (6, 12, 18):
            rr = pygame.Rect(0, 0, rad * 2 * k, rad * 2 * k)
            rr.center = (cx, cy + 9 * k)
            pygame.draw.arc(scr, col, rr, 0.8, 2.35, lw)
        pygame.draw.circle(scr, col, (cx, cy + 9 * k), 2.5 * k)
    elif kind == "grid":
        for gx in (-1, 1):
            for gy in (-1, 1):
                q = pygame.Rect(0, 0, 11 * k, 11 * k)
                q.center = (cx + gx * 7 * k, cy + gy * 7 * k)
                pygame.draw.rect(scr, col, q, border_radius=int(3 * k))
    elif kind == "disk":
        for dy_ in (-8, 4):
            q = pygame.Rect(0, 0, 28 * k, 10 * k)
            q.center = (cx, cy + dy_ * k)
            pygame.draw.rect(scr, col, q, lw, border_radius=int(3 * k))
            pygame.draw.circle(scr, col, (q.right - 6 * k, q.centery), 1.8 * k)
    else:  # gear
        import math
        for t in range(8):
            ang = t * math.pi / 4
            pygame.draw.line(scr, col, (cx + math.cos(ang) * 8 * k, cy + math.sin(ang) * 8 * k),
                             (cx + math.cos(ang) * 15 * k, cy + math.sin(ang) * 15 * k), int(5 * k))
        pygame.draw.circle(scr, col, (cx, cy), 10 * k, lw + 1)


def value_pill(txt, right, cy, on, arrows, color=None, fnt=None):
    fnt = fnt or f_row
    img = text(fnt, txt, (15, 18, 24) if on else (color or FG))
    pad = int(fnt.get_height() * 0.6)
    aw = int(fnt.get_height() * 1.3) if arrows else 0
    r = pygame.Rect(0, 0, img.get_width() + pad * 2 + aw, int(fnt.get_height() * 1.15))
    r.midright = (right, cy)
    pygame.draw.rect(scr, ACC if on else (48, 54, 66), r, border_radius=r.h // 2)
    scr.blit(img, img.get_rect(center=r.center))
    if arrows:
        for ch, x in (("‹", r.x + aw * 0.4), ("›", r.right - aw * 0.4)):
            a = fnt.render(ch, True, (15, 18, 24))
            scr.blit(a, a.get_rect(center=(x, r.centery - 2)))


def wrap(fnt, txt, width):
    """Split txt into lines that fit width pixels."""
    lines, cur = [], ""
    for word in txt.split(" "):
        trial = (cur + " " + word).strip()
        if cur and fnt.size(trial)[0] > width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + ([cur] if cur else [])


def draw_settings():
    """System page, sized like a console's settings (text about 2/3 of the other menus):
    a full-height sidebar column on the left, the chosen section's rows on the right."""
    sf = bg_cache.get("set_fonts")
    if not sf or sf[0] != u:
        sf = (u, font(int(u * 1.2), bold=True), font(int(u * 0.78)), font(int(u * 0.56)))
        bg_cache["set_fonts"] = sf
    _, ft, fr, fs = sf
    backdrop()
    _, info, items = view
    side = set_ui["side"]
    # sidebar column
    sw = int(w * 0.25)
    pygame.draw.rect(scr, (17, 20, 26), (0, 0, sw, h))
    pygame.draw.line(scr, (34, 38, 48), (sw, 0), (sw, h), 2)
    wm = wordmark(fr.get_height() * 1.9)
    lx = int(w * 0.055)
    if wm:
        scr.blit(wm, (lx - wm.get_height() * 0.06, int(h * 0.065)))
    top = int(h * 0.19)
    rh = int(fr.get_height() * 1.75)
    for n, (_, name, ic, col, _) in enumerate(SETTINGS_CATS):
        r = pygame.Rect(0, top + n * int(rh * 1.06), sw, rh)
        cur = n == set_ui["cat"]
        if cur:
            pygame.draw.rect(scr, (44, 50, 62) if side else (30, 34, 43), r)
            pygame.draw.rect(scr, col, (0, r.y, max(4, u // 6), r.h))
            if side:
                pygame.draw.rect(scr, ACC, r.inflate(-4, 0), 2)
        isz = int(fr.get_height() * 1.05)
        ib = pygame.Rect(lx, r.y + (rh - isz) // 2, isz, isz)
        pygame.draw.rect(scr, tuple(int(v * 0.3) for v in col), ib, border_radius=isz // 4)
        draw_icon(ic, ib, col)
        scr.blit(fr.render(name, True, FG if cur else DIM), (ib.right + int(u * 0.6), r.centery - fr.get_height() // 2))
    # content
    _, name, _, col, sub = SETTINGS_CATS[set_ui["cat"]]
    cx0 = sw + int(w * 0.04)
    cw = min(int(w * 0.6), w - cx0 - int(w * 0.06))
    y = int(h * 0.065)
    scr.blit(ft.render(name, True, FG), (cx0, y))
    y += ft.get_height() + u // 8
    scr.blit(fs.render(sub, True, DIM), (cx0, y))
    y += fs.get_height() + u // 2
    for line in info[:4]:
        txt, c = line if isinstance(line, tuple) else (line, DIM)
        for part in wrap(fs, txt, cw)[:2]:
            scr.blit(text(fs, part, c), (cx0, y))
            y += fs.get_height()
    y = max(y + u // 2, top)
    rh2, gap = int(fr.get_height() * 2.0), max(3, u // 6)
    help_y = h - int(u * 4.2)
    rows = max(1, (help_y - y) // (rh2 + gap))
    first = min(max(0, sel - rows // 2), max(0, len(items) - rows))
    for n, it in enumerate(items[first:first + rows]):
        i = first + n
        r = pygame.Rect(cx0, y + n * (rh2 + gap), cw, rh2)
        if it.header:
            img = fs.render(it.label, True, ACC)
            scr.blit(img, (r.x + u // 3, r.bottom - img.get_height() - u // 6))
            continue
        on = i == sel and not side and it.act
        pygame.draw.rect(scr, (44, 50, 62) if on else (27, 31, 39), r, border_radius=u // 5)
        if on:
            pygame.draw.rect(scr, ACC, r, 2, border_radius=u // 5)
        lab = text(fr, it.label, it.color or (FG if it.act else DIM))
        maxw = r.w - u * 2 - (int(r.w * 0.45) if it.value is not None else 0)
        if lab.get_width() > maxw > 0:
            lab = pygame.transform.smoothscale(lab, (maxw, int(lab.get_height() * maxw / lab.get_width())))
        scr.blit(lab, (r.x + int(u * 0.8), r.centery - lab.get_height() // 2))
        if it.value is not None:
            val = str(it.value) + ("" if it.adjust or not it.act else "   ›")
            value_pill(val, r.right - int(u * 0.5), r.centery, on, bool(it.adjust) and on,
                       color=it.color if it.color else None, fnt=fs)
        elif it.act and on:
            a = fr.render("›", True, ACC)
            scr.blit(a, a.get_rect(midright=(r.right - int(u * 0.7), r.centery - 2)))
    if first:
        a = text(fs, "▲", DIM)
        scr.blit(a, (cx0 + cw // 2 - a.get_width() // 2, y - a.get_height()))
    if first + rows < len(items):
        a = text(fs, "▼", DIM)
        scr.blit(a, (cx0 + cw // 2 - a.get_width() // 2, y + rows * (rh2 + gap)))
    tip = items[sel].help if not side and 0 <= sel < len(items) and items[sel].help else \
        "Press A or ▶ to open" if side and selectable() else ""
    for n, part in enumerate(wrap(fs, tip, cw)[:2] if tip else []):
        scr.blit(text(fs, part, DIM), (cx0, help_y + u * 0.4 + n * fs.get_height()))
    t = fs.render(time.strftime("%H:%M"), True, DIM)
    scr.blit(t, (w - int(w * 0.04) - t.get_width(), int(h * 0.07)))
    hint = "▲▼ choose     A / ▶ open     B: back" if side else "▲▼ choose     ◀▶ change     A: select     B: sections"
    hi = text(fs, hint, DIM)
    scr.blit(hi, (cx0, h - int(u * 1.6)))
    pygame.display.flip()


def draw():
    if stack[-1] == "main":
        return draw_main()
    if stack[-1] == "settings":
        return draw_settings()
    scr.fill(BG)
    title, info, items = view
    y = h // 10
    y += centre(f_title, title, FG, y) + u
    for line in info:
        text, color = line if isinstance(line, tuple) else (line, DIM)
        y += centre(f_small, text, color, y) + u // 3
    y += u
    name = stack[-1]
    if name == "qr":
        y = draw_qr(y)
    elif name == "keyboard":
        draw_keyboard(y)
    elif name == "task":
        lines = task.lines[-14:]
        for line in lines:
            color = ACC if line.startswith(">>") else DIM
            if any(s in line.lower() for s in ("fail", "could not", "error", "no usb")):
                color = BAD
            img = f_small.render(line[:110], True, color)
            scr.blit(img, (max(u, w // 2 - u * 20), y))
            y += int(u * 1.05)
        if not task.done:
            centre(f_row, "Working… please wait", FG, h - u * 8)
        else:
            centre(f_row, "Finished" if task.ok else "Finished with problems (see above)",
                   ACC if task.ok else BAD, h - u * 10)
            y = h - u * 7 - max(0, len(items) - 1) * int(u * 2.5)
    if name != "keyboard":
        draw_list(items, y)
    hint = "Please wait…" if name == "task" and not task.done else \
        "" if name == "keyboard" else "A / Enter: select     B / Esc: back"
    centre(f_small, hint, DIM, h - u * 2)
    pygame.display.flip()


def backdrop():
    # Soft vertical gradient instead of a flat fill.
    if bg_cache.get("size") != (w, h):
        g = pygame.Surface((w, h))
        for y in range(h):
            t = y / h
            g.fill((int(18 - 8 * t), int(22 - 10 * t), int(30 - 14 * t)), (0, y, w, 1))
        bg_cache.update(size=(w, h), img=g)
    scr.blit(bg_cache["img"], (0, 0))


bg_cache, ip_cache = {}, {}


ICON_DIRS = ["/var/lib/flatpak/exports/share/icons/hicolor", os.path.expanduser("~/.local/share/flatpak/exports/share/icons/hicolor")]
ICON_CACHE = os.path.expanduser("~/.cache/gfn-appliance/icons")


def app_icon_src(a):
    """Path of the app's installed icon file (largest), SVG or PNG, or None."""
    import glob
    if a == "boosteroid":
        found = glob.glob("/usr/share/icons/Boosteroid/*.svg")
    else:
        found = []
        for d in ICON_DIRS:
            found += glob.glob(f"{d}/*/apps/{APPS[a]}.svg")
    return found[0] if found else None


GLYPHS = "/usr/share/gfn/glyphs"  # single-colour logo shapes (setup downloads NVIDIA + Steam from Simple Icons)


def app_glyph(a):
    """PNG of the app's logo as a plain white shape (no background), or None.
    GeForce NOW / Steam come from GLYPHS; Boosteroid / Moonlight are cut from their installed SVG icons."""
    import re
    out = f"{ICON_CACHE}/glyph-{a}.png"
    if os.path.exists(out):
        return out
    svg = None
    try:
        if a in ("geforcenow", "steam"):
            src = f"{GLYPHS}/{'nvidia' if a == 'geforcenow' else 'steam'}.svg"
            svg = open(src).read().replace("<svg ", '<svg fill="white" ', 1)
        elif a == "boosteroid":
            src = (app_icon_src(a) or "")
            m = re.search(r'<path d="([^"]+)" fill="white"', open(src).read())
            if m:
                svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="15 15 30 30"><path fill="white" d="{m.group(1)}"/></svg>'
        elif a == "moonlight":
            src = (app_icon_src(a) or "")
            m = re.search(r'<path[^>]* d="([^"]+)"', open(src).read())
            if m:
                svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256"><circle cx="128" cy="128" r="112" '
                       f'fill="none" stroke="white" stroke-width="24"/><path fill="white" d="{m.group(1)}"/></svg>')
    except (OSError, TypeError):
        return None
    if not svg:
        return None
    os.makedirs(ICON_CACHE, exist_ok=True)
    tmp = out + ".svg"
    with open(tmp, "w") as f:
        f.write(svg)
    sh(["rsvg-convert", "-w", "768", "-h", "768", "--keep-aspect-ratio", tmp, "-o", out], timeout=10)
    return out if os.path.exists(out) else None


def card_art(a, size, col, on):
    """Background for an app card: a dark wash of the card colour with the app's logo shape,
    large and in the card colour, running off the right edge. Cached per app, size and selection."""
    key = ("art", a, size, on)
    if key in bg_cache:
        return bg_cache[key]
    w_, h_ = size
    surf = pygame.Surface(size, pygame.SRCALPHA)
    k = 0.24 if on else 0.18
    surf.fill(tuple(int(c * k + 14) for c in col))
    path = app_glyph(a)
    if path:
        try:
            g = pygame.image.load(path).convert_alpha()
            side = int(h_ * 1.15)
            g = pygame.transform.smoothscale(g, (side, int(g.get_height() * side / g.get_width())))
            g.fill((*col, 255), special_flags=pygame.BLEND_RGBA_MULT)
            g.set_alpha(150 if on else 115)
            surf.blit(g, (int(w_ - g.get_width() * 0.72), (h_ - g.get_height()) // 2))
        except (pygame.error, FileNotFoundError, ValueError):
            pass
    # darken the bottom so the name and subtitle always read
    shade = pygame.Surface(size, pygame.SRCALPHA)
    for y in range(h_):
        t = max(0.0, (y - h_ * 0.35) / (h_ * 0.65))
        shade.fill((10, 12, 16, int(200 * t)), (0, y, w_, 1))
    surf.blit(shade, (0, 0))
    # keep it inside the card's rounded corners
    mask = pygame.Surface(size, pygame.SRCALPHA)
    pygame.draw.rect(mask, (255, 255, 255, 255), (0, 0, w_, h_), border_radius=u // 2)
    surf.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
    bg_cache[key] = surf
    return surf


def wordmark(height):
    """The Cloud Console logo + name, scaled to height (None if the image is missing)."""
    key = int(height)
    if bg_cache.get("wm_h") != key:
        try:
            img = pygame.image.load(WORDMARK).convert_alpha()
            bg_cache["wm"] = pygame.transform.smoothscale(img, (int(img.get_width() * key / img.get_height()), key))
        except (pygame.error, FileNotFoundError):
            bg_cache["wm"] = None
        bg_cache["wm_h"] = key
    return bg_cache["wm"]


def draw_main():
    backdrop()
    items = view[2]
    pad = u * 3
    # top bar: title left, clock right, status line under it
    wm = wordmark(f_title.get_height() * 2.2)
    if wm:
        scr.blit(wm, (pad - wm.get_height() * 0.06, u * 2 - wm.get_height() * 0.12))
    else:
        scr.blit(f_title.render("Cloud Console", True, FG), (pad, u * 2))
    # power icon (drawn, so no font glyph needed), clock to its left
    pr = pygame.Rect(0, 0, int(u * 3.2), int(u * 3.2))
    pr.topright = (w - pad, u * 2)
    pon = view[2][sel].row == -1 if 0 <= sel < len(view[2]) else False
    pygame.draw.circle(scr, (40, 45, 56) if pon else (28, 32, 40), pr.center, pr.w // 2)
    if pon:
        pygame.draw.circle(scr, ACC, pr.center, pr.w // 2 + u // 5, 3)
    ic, r, lw = (ACC if pon else FG), int(u * 0.8), max(3, u // 6)
    pygame.draw.arc(scr, ic, pygame.Rect(pr.centerx - r, pr.centery - r, 2 * r, 2 * r), 2.0, 7.43, lw)
    pygame.draw.line(scr, ic, (pr.centerx, pr.centery - r - lw // 2), (pr.centerx, pr.centery - u * 0.1), lw)
    clk = f_title.render(time.strftime("%H:%M"), True, FG)
    scr.blit(clk, (pr.x - u * 1.5 - clk.get_width(), pr.centery - clk.get_height() // 2))
    if time.monotonic() - ip_cache.get("t", -99) > 5:
        ip_cache.update(t=time.monotonic(), ip=ip_address())
    ip = ip_cache["ip"]
    st = ("Choose what to play" if at_home() else f"Playing {SHORT[current]}") + "   ·   " + ("Online" if ip else "Offline")  # IP: Settings > Network
    scr.blit(text(f_small, st, DIM), (pad, u * 2 + f_title.get_height() * 1.95))

    def tile(rect, on, radius):
        if on:
            glow = rect.inflate(u // 2, u // 2)
            pygame.draw.rect(scr, (*ACC,), glow, 3, border_radius=radius + u // 4)
        pygame.draw.rect(scr, (40, 45, 56) if on else (28, 32, 40), rect, border_radius=radius)

    # row 0: app cards
    apps = [i for i, it in enumerate(items) if it.row == 0]
    gap = u
    cw = min(u * 16, (w - pad * 2 - gap * (len(apps) - 1)) // len(apps))
    ch = int(cw * (0.56 if len(apps) <= 3 else 0.72))
    x0 = (w - (cw * len(apps) + gap * (len(apps) - 1))) // 2
    y = int(u * 2 + f_title.get_height() * 1.95 + f_small.get_height() + u * 2.6)
    scr.blit(f_small.render("APPS", True, DIM), (x0, y - u * 1.4))
    for n, i in enumerate(apps):
        it = items[i]
        on = i == sel
        sub, col = CARDS[it.value]
        r = pygame.Rect(x0 + n * (cw + gap), y, cw, ch)
        if on:
            r = r.inflate(u // 2, u // 2)
        tile(r, on, u // 2)
        art = card_art(it.value, r.size, col, on)
        if art:
            scr.blit(art, r.topleft)
        band = pygame.Rect(r.x, r.y, r.w, u // 3)
        pygame.draw.rect(scr, col, band, border_top_left_radius=u // 2, border_top_right_radius=u // 2)
        name = f_title.render(it.label, True, FG)
        if name.get_width() > r.w - u * 2:  # long name on a narrow card: shrink to fit
            name = pygame.transform.smoothscale(name, (r.w - u * 2, int(name.get_height() * (r.w - u * 2) / name.get_width())))
        scr.blit(name, (r.x + u, r.bottom - u * 1.2 - name.get_height() - f_small.get_height()))
        scr.blit(f_small.render(sub, True, DIM), (r.x + u, r.bottom - u * 1.2 - f_small.get_height()))
        if it.value == current and not at_home():
            badge = f_small.render("  PLAYING  ", True, BG)
            br = pygame.Rect(r.x + u, r.y + u, badge.get_width(), badge.get_height())
            pygame.draw.rect(scr, col, br, border_radius=br.h // 2)
            scr.blit(badge, br)

    # row 1: tools, row 2: power
    def strip(row, y, hgt, label):
        idx = [i for i, it in enumerate(items) if it.row == row]
        total = cw * len(apps) + gap * (len(apps) - 1)
        tw = (total - gap * (len(idx) - 1)) // len(idx)
        scr.blit(f_small.render(label, True, DIM), (x0, y - u * 1.4))
        for n, i in enumerate(idx):
            on = i == sel
            r = pygame.Rect(x0 + n * (tw + gap), y, tw, hgt)
            tile(r, on, u // 3)
            col = (BAD if items[i].label == "Shut down" else ACC) if on else FG
            img = f_row.render(items[i].label, True, col)
            scr.blit(img, img.get_rect(center=r.center))
        return y + hgt

    total = cw * len(apps) + gap * (len(apps) - 1)
    si = next(i for i, it in enumerate(items) if it.row == 1)
    r = pygame.Rect(0, 0, total // 2, int(u * 3))
    r.midtop = (w // 2, y + ch + u * 3)
    tile(r, si == sel, u // 3)
    lbl = f_row.render("System", True, ACC if si == sel else FG)
    scr.blit(lbl, lbl.get_rect(center=r.center))
    y = r.bottom
    if 0 <= sel < len(items) and items[sel].help:
        centre(f_row, items[sel].help, FG, (y + h - u * 2 - f_row.get_height()) // 2)
    centre(f_small, "A: select" if at_home() else
           "A: select     B: close     double-tap Xbox: previous app (not in Steam)", DIM, h - u * 2)
    pygame.display.flip()


# ---------------------------------------------------------------- input

def handle_key(ev):
    if stack[-1] == "keyboard":
        if ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            kb_done()
        elif ev.key == pygame.K_BACKSPACE:
            kb["text"] = kb["text"][:-1]
        elif ev.key == pygame.K_ESCAPE:
            back()
        return
    if ev.key == pygame.K_UP:
        move(-1)
    elif ev.key == pygame.K_DOWN:
        move(1)
    elif ev.key == pygame.K_LEFT:
        adjust(-1)
    elif ev.key == pygame.K_RIGHT:
        adjust(1)
    elif ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
        choose()
    elif ev.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
        back()


def grid_move(dx, dy):
    global sel
    items = view[2]
    cur = items[sel] if 0 <= sel < len(items) else items[0]
    if dx:
        same = [i for i, it in enumerate(items) if it.row == cur.row]
        sel = same[(same.index(sel) + dx) % len(same)] if sel in same else same[0]
    elif dy:
        rows = sorted({it.row for it in items})
        r = rows[(rows.index(cur.row) + dy) % len(rows)]
        same = [i for i, it in enumerate(items) if it.row == r]
        # keep roughly the same horizontal position
        pos = [i for i, it in enumerate(items) if it.row == cur.row].index(sel) if sel in range(len(items)) else 0
        frac = pos / max(1, sum(1 for it in items if it.row == cur.row) - 1)
        sel = same[round(frac * (len(same) - 1))]


def direction(dx, dy):
    if stack[-1] == "main":
        grid_move(dx, dy)
    elif stack[-1] == "settings":
        settings_nav(dx, dy)
    elif stack[-1] == "keyboard":
        kb_move(dy, dx)
    elif dy:
        move(dy)
    elif dx:
        adjust(dx)


def button(b):
    kbd = stack[-1] == "keyboard"
    if b == 0:
        kb_press() if kbd else choose()
    elif b == 1:
        back()
    elif kbd and b == 2:
        kb["text"] = kb["text"][:-1]
    elif kbd and b == 3:
        kb["shift"] = not kb["shift"]
    elif kbd and b == 7:  # Start / Menu
        kb_done()
    if stack:
        rebuild()


import sys  # noqa: E402

FIFO = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "gfn-menu.fifo")
SHOW = pygame.USEREVENT + 1
hidden = False
dirty = True


def open_main():
    global current, sel, hidden
    current = read(CHOICE, "geforcenow")
    if current not in APPS:
        current = "geforcenow"
    stack.clear()
    saved_sel.clear()
    stack.append("main")
    rebuild()
    sel = 1 + shown_apps().index(current)  # start on the app that's running (item 0 is the power icon)
    hidden = False


def hide():
    global hidden
    if at_home():  # start-up menu: nothing behind it, so closing just goes back to the top
        open_main()
        return
    hidden = True
    stack.clear()
    stack.append("main")
    scr.fill(BG)
    pygame.display.flip()
    subprocess.run(["swaymsg", "-q", "workspace", "1"])


def fifo_reader():
    # gfn-overlay writes "show" here; blocking reads in a thread, handed to the event loop.
    while True:
        with open(FIFO) as f:
            for line in f:
                if line.strip() == "show":
                    pygame.event.post(pygame.event.Event(SHOW))


OSK_OUT = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "gfn-osk.txt")


def osk_done(txt):
    # gfn-overlay types this into the app once its window has focus again, then deletes the file.
    fd = os.open(OSK_OUT, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(txt)
    leave()


if "--wizard" in sys.argv:
    stack.append("wizard")
    rebuild()
elif "--osk" in sys.argv:  # on-screen keyboard for an app's text field (Y in controller-mouse mode)
    open_keyboard("Type into the selected field", osk_done)
else:
    open_main()
if DAEMON:
    try:
        os.unlink(FIFO)
    except OSError:
        pass
    os.mkfifo(FIFO, 0o600)
    threading.Thread(target=fifo_reader, daemon=True).start()
axis_ready, joys, clock = {0: True, 1: True}, {}, pygame.time.Clock()
held_dir = {"hat": None, 0: None, 1: None, "at": 0.0}
pad_fams = {}  # instance id -> family, for pads opened as SDL game controllers
DPAD = {11: (0, -1), 12: (0, 1), 13: (-1, 0), 14: (1, 0)}
CTRL_TO_LEGACY = {0: 0, 1: 1, 2: 2, 3: 3, 6: 7}  # A, B, X (left), Y (top), Start -> the menu's Xbox numbering


def stick(axis, v):
    """Left stick as a D-pad: one step past 0.7, re-armed under 0.3, repeats while held."""
    if abs(v) < 0.3:
        axis_ready[axis] = True
        held_dir[axis] = None
    elif abs(v) > 0.7 and axis_ready[axis]:
        axis_ready[axis] = False
        sg = 1 if v > 0 else -1
        d = (sg if axis == 0 else 0, sg if axis == 1 else 0)
        held_dir.update({axis: d, "at": time.monotonic() + 0.4})
        direction(*d)
drawn_at = 0.0
try:
    while True:
        try:
            events = pygame.event.get() if not hidden else [pygame.event.wait(1000)]
            for ev in events:
                if ev.type == pygame.NOEVENT:
                    continue
                if ev.type == pygame.QUIT:
                    raise SystemExit
                if ev.type == SHOW:
                    held_dir.update(hat=None, at=0.0)
                    held_dir[0] = held_dir[1] = None
                    open_main()
                    continue
                if ev.type == pygame.JOYDEVICEADDED:
                    j = pygame.joystick.Joystick(ev.device_index)
                    iid = j.get_instance_id()
                    if sdlc.is_controller(ev.device_index):
                        g = j.get_guid()
                        try:
                            vendor = int(g[10:12] + g[8:10], 16)
                        except ValueError:
                            vendor = None
                        joys[iid] = sdlc.Controller(ev.device_index)
                        pad_fams[iid] = pad_family(j.get_name(), vendor)
                    else:
                        joys[iid] = j
                    continue
                if ev.type in (pygame.JOYBUTTONDOWN, pygame.JOYHATMOTION, pygame.JOYAXISMOTION) and \
                        getattr(ev, "instance_id", None) in pad_fams:
                    continue  # this pad is read through its CONTROLLER* events
                if ev.type in (pygame.WINDOWSIZECHANGED, pygame.VIDEORESIZE):
                    scr = pygame.display.get_surface()
                    layout()
                    bg_cache.clear()
                if hidden:
                    continue  # the window sits on workspace 2 between opens: ignore the pad
                dirty = True
                if ev.type == pygame.TEXTINPUT and stack[-1] == "keyboard":
                    kb["text"] += ev.text
                elif ev.type == pygame.KEYDOWN:
                    handle_key(ev)
                elif ev.type == pygame.JOYHATMOTION:
                    d = (ev.value[0], -ev.value[1])
                    held_dir.update(hat=d if any(d) else None, at=time.monotonic() + 0.4)
                    if any(d):
                        direction(*d)
                elif ev.type == pygame.CONTROLLERBUTTONDOWN:
                    if ev.button in DPAD:
                        d = DPAD[ev.button]
                        held_dir.update(hat=d, at=time.monotonic() + 0.4)
                        direction(*d)
                    else:
                        b = ev.button
                        if b in (0, 1) and pad_fams.get(ev.instance_id) == "nintendo" and read(BUTTON_LAYOUT, "auto") != "position":
                            b = 1 - b  # Nintendo layout: the right button (A) confirms, the bottom one (B) goes back
                        if b in CTRL_TO_LEGACY:
                            button(CTRL_TO_LEGACY[b])
                elif ev.type == pygame.CONTROLLERBUTTONUP:
                    if ev.button in DPAD and held_dir.get("hat") == DPAD[ev.button]:
                        held_dir["hat"] = None
                    dirty = False
                elif ev.type == pygame.CONTROLLERAXISMOTION:
                    if ev.axis in (0, 1):
                        stick(ev.axis, ev.value / 32767)
                    else:
                        dirty = False
                elif ev.type == pygame.JOYAXISMOTION and ev.axis in (0, 1):
                    stick(ev.axis, ev.value)
                elif ev.type == pygame.JOYBUTTONDOWN:
                    button(ev.button)
                else:
                    dirty = ev.type in (pygame.WINDOWSIZECHANGED, pygame.VIDEORESIZE, pygame.WINDOWEXPOSED)
            if hidden:
                continue
            # Hold the D-pad or stick to repeat (after 0.4 s, then every 0.12 s), like a TV remote.
            rep_d = held_dir.get("hat") or held_dir.get(0) or held_dir.get(1)
            if rep_d and time.monotonic() >= held_dir["at"]:
                held_dir["at"] = time.monotonic() + 0.12
                direction(*rep_d)
                dirty = True
            if stack and stack[-1] in REFRESH and time.monotonic() - built_at > REFRESH[stack[-1]]:
                rebuild()
            # Draw only when something changed (or once a second for the clock): no 30 fps
            # full-screen redraws competing with the stream behind.
            if dirty or time.monotonic() - drawn_at > 1:
                draw()
                dirty, drawn_at = False, time.monotonic()
            clock.tick(30)
        except Hide:
            if not DAEMON:
                raise SystemExit
            hide()
except SystemExit:
    pass
pygame.quit()

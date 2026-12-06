#!/usr/bin/python3
"""GFN appliance system menu: switch app (GeForce NOW / Moonlight / Steam), Bluetooth, Settings
(updates, version, network), restart, shut down.
Controller (D-pad, A, B) or keyboard. Opened by holding the Xbox button for 3 s (gfn-hotkeys), the
power key or Ctrl+Alt+Del. Power uses logind, which lets the active local session power off.
Updates run /usr/local/bin/gfn-update via a passwordless sudo rule for just that command."""
import os
import socket
import subprocess
import threading

import pygame

CHOICE = os.path.expanduser("~/.config/gfn-appliance/app")
APPS = {"geforcenow": "com.nvidia.geforcenow", "steam": "com.valvesoftware.Steam",
        "moonlight": "com.moonlight_stream.Moonlight"}
try:
    current = open(CHOICE).read().strip() or "geforcenow"
except OSError:
    current = "geforcenow"
try:
    VERSION = open("/etc/gfn/version").read().strip()
except OSError:
    VERSION = "unknown"

BG, FG, DIM, ACC, SEL, BAD = (12, 14, 18), (235, 238, 242), (140, 146, 156), (118, 185, 0), (36, 40, 48), (240, 100, 100)


def switch(app):
    os.makedirs(os.path.dirname(CHOICE), exist_ok=True)
    with open(CHOICE, "w") as f:
        f.write(app)
    if app != current:  # stop the running app; gfn-app-loop starts the new one
        subprocess.run(["flatpak", "kill", APPS[current]], stderr=subprocess.DEVNULL)
    raise SystemExit


def ip_address():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))  # no packet is sent; just picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return "not connected"


def run(cmd):
    pygame.quit()
    subprocess.run(cmd)
    raise SystemExit


def bluetooth():
    pygame.quit()  # hand over to the Bluetooth menu (same overlay, same lock)
    os.execv("/usr/bin/python3", ["python3", "/usr/local/lib/gfn/btmenu.py"])


def cur(app):
    return "  (current)" if current == app else ""


class Updater:
    """Runs gfn-update in the background and collects its output lines for the screen."""

    def __init__(self):
        self.lines, self.done, self.ok = [], False, False
        threading.Thread(target=self.work, daemon=True).start()

    def work(self):
        try:
            p = subprocess.Popen(["sudo", "-n", "/usr/local/bin/gfn-update", "all"], stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, bufsize=1)
            for line in p.stdout:
                line = line.rstrip()
                if line:
                    self.lines.append(line)
            self.ok = p.wait() == 0
        except OSError as e:
            self.lines.append(f">> Could not start the updater: {e}")
        self.done = True

    @property
    def restart_needed(self):
        return os.path.exists("/run/gfn-reboot-required")


# Screens: list of (label, action). Actions: callable, or ("screen", name).
SCREENS = {
    "main": [
        ("GeForce NOW" + cur("geforcenow"), lambda: switch("geforcenow")),
        ("Moonlight (stream from PC)" + cur("moonlight"), lambda: switch("moonlight")),
        ("Steam" + cur("steam"), lambda: switch("steam")),
        ("Bluetooth devices", bluetooth),
        ("Settings", ("screen", "settings")),
        ("Restart", lambda: run(["systemctl", "reboot"])),
        ("Shut down", lambda: run(["systemctl", "poweroff"])),
        ("Cancel", lambda: (_ for _ in ()).throw(SystemExit)),
    ],
    "settings": [
        ("Check for updates", ("screen", "update")),
        ("Back", ("screen", "main")),
    ],
}

pygame.init()
pygame.joystick.init()
scr = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
pygame.mouse.set_visible(False)
w, h = scr.get_size()
u = max(h // 30, 18)


def font(size, bold=False):
    # Straight from file: SysFont scans every font, which made the menu slow to appear.
    try:
        return pygame.font.Font("/usr/share/fonts/truetype/noto/NotoSans-%s.ttf" % ("Bold" if bold else "Regular"), size)
    except (OSError, FileNotFoundError):
        return pygame.font.Font(None, size)


f_title, f_row, f_small = font(int(u * 1.6), bold=True), font(int(u * 1.2)), font(int(u * 0.7))
screen, sel, axis_ready, joys, clock = "main", 0, True, {}, pygame.time.Clock()
sel = len(SCREENS["main"]) - 1
updater = None


def options():
    if screen == "update":
        if not updater or not updater.done:
            return []
        opts = [("Restart now", lambda: run(["systemctl", "reboot"]))] if updater.restart_needed else []
        return opts + [("Done", ("screen", "settings"))]
    return SCREENS[screen]


def go(name):
    global screen, sel, updater
    screen, sel = name, 0
    if name == "update":
        updater = Updater()


def choose():
    opts = options()
    if not opts:
        return
    act = opts[sel][1]
    if isinstance(act, tuple):
        go(act[1])
    else:
        act()


def back():
    if screen == "main":
        raise SystemExit
    if screen == "update" and updater and not updater.done:
        return  # don't leave mid-update
    go("main" if screen == "settings" else "settings")


def move(step):
    global sel
    n = len(options())
    if n:
        sel = (sel + step) % n


def draw_list(opts, top):
    for i, (label, _) in enumerate(opts):
        bw, bh = u * 18, int(u * 2.0)
        x, y = (w - bw) // 2, top + i * (bh + u // 2)
        if i == sel:
            pygame.draw.rect(scr, SEL, (x, y, bw, bh), border_radius=u // 3)
            pygame.draw.rect(scr, ACC, (x, y, bw, bh), 2, border_radius=u // 3)
        img = f_row.render(label, True, ACC if i == sel else FG)
        scr.blit(img, ((w - img.get_width()) // 2, y + (bh - img.get_height()) // 2))


def centre(fnt, text, color, y):
    img = fnt.render(text, True, color)
    scr.blit(img, ((w - img.get_width()) // 2, y))


def draw():
    scr.fill(BG)
    title = {"main": "Menu", "settings": "Settings", "update": "Updates"}[screen]
    centre(f_title, title, FG, h // 8)
    top = h // 8 + u * 3
    if screen == "settings":
        centre(f_small, f"Appliance version {VERSION}     IP address {ip_address()}", DIM, top)
        top += u * 2
    if screen == "update":
        lines = updater.lines[-14:] if updater else []
        y = top
        for line in lines:
            color = ACC if line.startswith(">>") else DIM
            if "fail" in line.lower() or "could not" in line.lower():
                color = BAD
            img = f_small.render(line[:110], True, color)
            scr.blit(img, (w // 2 - u * 20, y))
            y += int(u * 1.05)
        status = "Updating… please don't switch off" if not updater.done else \
            ("All up to date" if updater.ok else "Finished with problems (see above)")
        centre(f_row, status, ACC if updater.done and updater.ok else FG, h - u * 9)
        top = h - u * 7
    draw_list(options(), top)
    hint = "A / Enter: select     B / Esc: back" if screen != "update" or updater.done else "Please wait…"
    centre(f_small, hint, DIM, h - u * 2)
    pygame.display.flip()


try:
    while True:
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                raise SystemExit
            if ev.type == pygame.JOYDEVICEADDED:
                j = pygame.joystick.Joystick(ev.device_index)
                joys[j.get_instance_id()] = j
            elif ev.type == pygame.KEYDOWN:
                if ev.key == pygame.K_UP:
                    move(-1)
                elif ev.key == pygame.K_DOWN:
                    move(1)
                elif ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                    choose()
                elif ev.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
                    back()
            elif ev.type == pygame.JOYHATMOTION and ev.value[1]:
                move(-ev.value[1])
            elif ev.type == pygame.JOYAXISMOTION and ev.axis == 1:
                if abs(ev.value) < 0.3:
                    axis_ready = True
                elif abs(ev.value) > 0.7 and axis_ready:
                    axis_ready = False
                    move(1 if ev.value > 0 else -1)
            elif ev.type == pygame.JOYBUTTONDOWN:
                if ev.button == 0:
                    choose()
                elif ev.button == 1:
                    back()
        draw()
        clock.tick(30)
except SystemExit:
    pass
pygame.quit()

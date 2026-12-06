#!/usr/bin/python3
"""GFN appliance Bluetooth menu: full-screen, TV-sized, driven by controller or keyboard.

Up/Down (D-pad, stick, arrows) move. A / Enter selects. B / Esc goes back or closes.
Launched by /usr/local/bin/gfn-btmenu (which switches sway to workspace 2 and back).
"""
import os
import sys
import threading

import dbus
import pygame

sys.path.insert(0, "/usr/local/lib/gfn")
import gfnbt  # noqa: E402

BG, FG, DIM, ACC, OK, BAD, SEL = (12, 14, 18), (235, 238, 242), (140, 146, 156), (118, 185, 0), (90, 220, 120), (240, 100, 100), (36, 40, 48)
ICON = {"gamepad": "🎮", "input": "⌨", "audio": "🎧", "other": "•"}


FONT_DIR = "/usr/share/fonts/truetype/noto/"


def font(size, bold=False):
    """Load Noto straight from its file: pygame's SysFont scans every font (slow on first use)."""
    path = FONT_DIR + ("NotoSans-Bold.ttf" if bold else "NotoSans-Regular.ttf")
    try:
        return pygame.font.Font(path, size)
    except (OSError, FileNotFoundError):
        return pygame.font.Font(None, size)


class Menu:
    def __init__(self):
        pygame.init()
        pygame.joystick.init()
        pygame.display.set_caption("gfn-btmenu")
        self.screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        pygame.mouse.set_visible(False)
        w, h = self.screen.get_size()
        u = max(h // 30, 18)
        self.u = u
        self.f_title = font(int(u * 1.6), bold=True)
        self.f_row = font(u)
        self.f_small = font(int(u * 0.7))
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.adapter = None
        self.devs = []
        self.sel = 0
        self.popup = None        # (device, [(label, action)], index)
        self.status = "Scanning for devices…"
        self.working = False
        self.last_refresh = 0
        self.axis_ready = True
        self.joys = {}
        # All BlueZ calls happen on this thread, so a slow or missing adapter never freezes the UI.
        threading.Thread(target=self.worker, daemon=True).start()

    # ---- bluetooth (worker thread) ------------------------------------------------------
    def worker(self):
        self.bus = dbus.SystemBus(private=True)
        scanning = False
        while True:
            try:
                if not self.bus.name_has_owner(gfnbt.BUS):
                    self.status = "No Bluetooth adapter found. Plug in a USB Bluetooth dongle."
                    scanning = False
                else:
                    ap = gfnbt.adapter_path(self.bus)
                    if not ap:
                        self.status = "No Bluetooth adapter found. Plug in a USB Bluetooth dongle."
                    else:
                        if not scanning:
                            gfnbt.set_adapter(self.bus, ap, "Powered", dbus.Boolean(True))
                            try:
                                dbus.Interface(self.bus.get_object(gfnbt.BUS, ap), gfnbt.ADAPTER).StartDiscovery(timeout=5)
                            except dbus.DBusException as e:
                                if "InProgress" not in e.get_dbus_name():
                                    raise
                            scanning = True
                            if not self.working:
                                self.status = "Scanning for devices…"
                        devs = gfnbt.devices(self.bus)
                        with self.lock:
                            self.devs = devs
            except dbus.DBusException as e:
                self.status = f"Bluetooth error: {e.get_dbus_message() or e.get_dbus_name()}"
                scanning = False
            self.wake.wait(1.5)
            self.wake.clear()

    def rows(self):
        with self.lock:
            devs = list(self.devs)
        found = [d for d in devs if not d["paired"]]
        paired = [d for d in devs if d["paired"]]
        return [("head", "Nearby devices")] + [("dev", d) for d in found] + \
               [("head", "Paired devices")] + [("dev", d) for d in paired] + [("close", "Close")]

    def run_bg(self, label, fn):
        if self.working:
            return
        self.working = True
        self.status = label

        def go():
            try:
                fn()
                self.status = "Done."
            except dbus.DBusException as e:
                self.status = f"Failed: {e.get_dbus_message() or e.get_dbus_name()}. Put it in pairing mode and try again."
            finally:
                self.working = False
                self.wake.set()
        threading.Thread(target=go, daemon=True).start()

    # ---- actions --------------------------------------------------------------------------
    def activate(self):
        rows = self.rows()
        if not rows:
            return
        kind, item = rows[self.sel]
        if kind == "close":
            raise SystemExit
        if kind != "dev":
            return
        d = item
        if not d["paired"]:
            self.run_bg(f"Pairing {d['name']}…", lambda: gfnbt.pair_trust_connect(dbus.SystemBus(private=True), d["path"]))
            return
        opts = []
        if d["connected"]:
            opts.append(("Disconnect", lambda: gfnbt.device(dbus.SystemBus(private=True), d["path"]).Disconnect(timeout=10)))
        else:
            opts.append(("Connect", lambda: gfnbt.device(dbus.SystemBus(private=True), d["path"]).Connect(timeout=30)))
        opts.append(("Forget this device", lambda: gfnbt.remove(dbus.SystemBus(private=True), d["path"])))
        opts.append(("Back", None))
        self.popup = [d, opts, 0]

    def popup_select(self):
        d, opts, i = self.popup
        label, fn = opts[i]
        self.popup = None
        if fn:
            self.run_bg(f"{label}: {d['name']}…", fn)

    def move(self, step):
        if self.popup:
            self.popup[2] = (self.popup[2] + step) % len(self.popup[1])
            return
        rows = self.rows()
        i = self.sel
        for _ in range(len(rows)):
            i = (i + step) % len(rows)
            if rows[i][0] != "head":
                break
        self.sel = i

    def back(self):
        if self.popup:
            self.popup = None
        else:
            raise SystemExit

    # ---- input ----------------------------------------------------------------------------
    def handle(self, ev):
        if ev.type == pygame.QUIT:
            raise SystemExit
        if ev.type == pygame.JOYDEVICEADDED:
            j = pygame.joystick.Joystick(ev.device_index)
            self.joys[j.get_instance_id()] = j
        elif ev.type == pygame.JOYDEVICEREMOVED:
            self.joys.pop(ev.instance_id, None)
        elif ev.type == pygame.KEYDOWN:
            if ev.key in (pygame.K_UP, pygame.K_w):
                self.move(-1)
            elif ev.key in (pygame.K_DOWN, pygame.K_s):
                self.move(1)
            elif ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                self.popup_select() if self.popup else self.activate()
            elif ev.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE, pygame.K_F12):
                self.back()
        elif ev.type == pygame.JOYHATMOTION and ev.value[1]:
            self.move(-ev.value[1])
        elif ev.type == pygame.JOYAXISMOTION and ev.axis == 1:
            if abs(ev.value) < 0.3:
                self.axis_ready = True
            elif abs(ev.value) > 0.7 and self.axis_ready:
                self.axis_ready = False
                self.move(1 if ev.value > 0 else -1)
        elif ev.type == pygame.JOYBUTTONDOWN:
            if ev.button == 0:      # A
                self.popup_select() if self.popup else self.activate()
            elif ev.button == 1:    # B
                self.back()

    # ---- drawing --------------------------------------------------------------------------
    def text(self, font, s, color, x, y):
        img = font.render(s, True, color)
        self.screen.blit(img, (x, y))
        return img.get_height()

    def draw(self):
        u, scr = self.u, self.screen
        w, h = scr.get_size()
        scr.fill(BG)
        x = u * 3
        y = u * 2
        y += self.text(self.f_title, "Bluetooth", FG, x, y) + u // 2
        y += self.text(self.f_small, "Xbox controller: hold the small pair button on top until the logo flashes fast. "
                                     "It appears under Nearby devices; select it to pair.", DIM, x, y) + u
        for i, (kind, item) in enumerate(self.rows()):
            if y > h - u * 4:
                break
            if kind == "head":
                y += u // 2
                y += self.text(self.f_small, item.upper(), ACC, x, y) + u // 3
                continue
            selected = i == self.sel and not self.popup
            rh = int(u * 1.8)
            if selected:
                pygame.draw.rect(scr, SEL, (x - u // 2, y, w - x * 2 + u, rh), border_radius=u // 3)
                pygame.draw.rect(scr, ACC, (x - u // 2, y, w - x * 2 + u, rh), 2, border_radius=u // 3)
            ty = y + (rh - self.f_row.get_height()) // 2
            if kind == "close":
                self.text(self.f_row, "Close", FG, x, ty)
            else:
                self.text(self.f_row, f"{ICON[item['kind']]}  {item['name']}", FG, x, ty)
                if item["paired"]:
                    st, col = ("Connected", OK) if item["connected"] else ("Not connected", DIM)
                else:
                    st, col = ("Select to pair", DIM)
                img = self.f_small.render(st, True, col)
                scr.blit(img, (w - x - img.get_width(), y + (rh - img.get_height()) // 2))
            y += rh + u // 4
        # footer
        self.text(self.f_small, self.status, ACC if self.working else FG, x, h - u * 3)
        self.text(self.f_small, "A / Enter: select     B / Esc: back", DIM, x, h - u * 2)
        if self.popup:
            d, opts, idx = self.popup
            pw, ph = u * 22, u * (3 + 2 * len(opts))
            px, py = (w - pw) // 2, (h - ph) // 2
            pygame.draw.rect(scr, (24, 27, 33), (px, py, pw, ph), border_radius=u // 2)
            pygame.draw.rect(scr, ACC, (px, py, pw, ph), 2, border_radius=u // 2)
            self.text(self.f_row, d["name"], FG, px + u, py + u // 2)
            for j, (label, _) in enumerate(opts):
                oy = py + u * 2 + j * u * 2
                if j == idx:
                    pygame.draw.rect(scr, SEL, (px + u // 2, oy, pw - u, int(u * 1.7)), border_radius=u // 3)
                self.text(self.f_row, label, ACC if j == idx else FG, px + u, oy + u // 6)
        pygame.display.flip()

    def loop(self):
        clock = pygame.time.Clock()
        try:
            while True:
                for ev in pygame.event.get():
                    self.handle(ev)
                rows = self.rows()
                if self.sel >= len(rows) or rows[self.sel][0] == "head":
                    self.sel = len(rows) - 1 if self.sel >= len(rows) else self.sel + 1
                self.draw()
                clock.tick(30)
        finally:
            pygame.quit()


if __name__ == "__main__":
    try:
        Menu().loop()
    except SystemExit:
        pass
    # Leave at once: don't wait on a BlueZ call still running in the worker. BlueZ stops our
    # discovery by itself when this process's D-Bus connection closes.
    os._exit(0)

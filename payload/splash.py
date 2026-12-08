#!/usr/bin/python3
"""Draws the loading screen shown behind an app while it starts ("Starting Moonlight…").
Usage: splash.py <app> <out.png> [WxH]. Rendered offscreen; sway shows it as the wallpaper."""
import os
import sys

os.environ["SDL_VIDEODRIVER"] = "dummy"
import pygame  # noqa: E402

NAMES = {"geforcenow": ("GeForce NOW", "Cloud gaming"), "boosteroid": ("Boosteroid", "Cloud gaming"),
         "moonlight": ("Moonlight", "Streaming from your PC"), "steam": ("Steam", "Big Picture")}
WORDMARK = "/usr/share/gfn/branding/wordmark.png"
CYAN, VIOLET = (34, 211, 238), (167, 139, 250)

app, out = sys.argv[1], sys.argv[2]
w, h = (int(x) for x in (sys.argv[3] if len(sys.argv) > 3 else "1920x1080").split("x"))
title, sub = NAMES.get(app, (app, ""))
pygame.font.init()
s = pygame.Surface((w, h))
for y in range(h):  # same soft gradient as the menu
    t = y / h
    s.fill((int(18 - 8 * t), int(22 - 10 * t), int(30 - 14 * t)), (0, y, w, 1))
u = h // 30
F = "/usr/share/fonts/truetype/noto/NotoSans-%s.ttf"
big, small = pygame.font.Font(F % "Bold", int(u * 2.4)), pygame.font.Font(F % "Regular", int(u * 1.0))

# Cloud Console wordmark: top centre, or large in the middle for the start-up menu's background
home = app == "home"
try:
    wm = pygame.image.load(WORDMARK)
    ww = int(w * (0.4 if home else 0.22))
    wm = pygame.transform.smoothscale(wm, (ww, int(wm.get_height() * ww / wm.get_width())))
    s.blit(wm, ((w - ww) // 2, (h - wm.get_height()) // 2 if home else int(h * 0.1)))
except (pygame.error, FileNotFoundError):
    pass
if home:
    pygame.image.save(s, out)
    sys.exit(0)

for img, y in [(small.render("Starting", True, (140, 146, 156)), h // 2 - u * 3),
               (big.render(title, True, (235, 238, 242)), h // 2 - u),
               (small.render(sub, True, (140, 146, 156)), h // 2 + u * 2.4)]:
    s.blit(img, ((w - img.get_width()) // 2, y))

# accent bar in the logo's cyan -> violet gradient
bw, bh = u * 8, max(4, u // 5)
bar = pygame.Surface((bw, bh), pygame.SRCALPHA)
for x in range(bw):
    t = x / bw
    bar.fill(tuple(int(a + (b - a) * t) for a, b in zip(CYAN, VIOLET)), (x, 0, 1, bh))
mask = pygame.Surface((bw, bh), pygame.SRCALPHA)
pygame.draw.rect(mask, (255, 255, 255, 255), (0, 0, bw, bh), border_radius=bh // 2)
bar.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
s.blit(bar, ((w - bw) // 2, h // 2 + u * 4.4))

hint = small.render("Hold the Xbox button, or View + Menu, for the menu", True, (90, 96, 106))
s.blit(hint, ((w - hint.get_width()) // 2, h - u * 3))
pygame.image.save(s, out)

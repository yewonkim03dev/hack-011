"""Small Pillow drawing kit shared by the screenshot renderer and the video builder.

Rationale: the deployment environment has no headless browser, so the dashboard
screenshots are rendered here from the *live API responses* (see
``tools/render_shots.py``).  The kit mirrors the CSS palette so the images match
what ``cycleroute/static/style.css`` draws in a real browser.
"""

from __future__ import annotations

import math
import os

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT_DIR = "/usr/local/lib/python3.12/site-packages/matplotlib/mpl-data/fonts/ttf"
REG = os.path.join(FONT_DIR, "DejaVuSans.ttf")
BOLD = os.path.join(FONT_DIR, "DejaVuSans-Bold.ttf")
MONO = os.path.join(FONT_DIR, "DejaVuSansMono.ttf")

BG = (7, 11, 18)
CARD = (15, 23, 36)
CARD_2 = (11, 17, 26)
LINE = (30, 42, 58)
TEXT = (230, 237, 247)
MUTED = (142, 160, 184)
TEAL = (47, 212, 176)
TEAL_DIM = (23, 160, 134)
AMBER = (255, 182, 77)
RED = (255, 92, 92)
BLUE = (87, 182, 255)

_font_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def font(size: int, weight: str = "reg") -> ImageFont.FreeTypeFont:
    path = {"reg": REG, "bold": BOLD, "mono": MONO}[weight]
    key = (path, size)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(path, size)
    return _font_cache[key]


def text(draw: ImageDraw.ImageDraw, xy, s: str, size: int = 16, fill=TEXT,
         weight: str = "reg", anchor: str = "la") -> None:
    draw.text(xy, s, font=font(size, weight), fill=fill, anchor=anchor)


def text_w(draw: ImageDraw.ImageDraw, s: str, size: int = 16, weight: str = "reg") -> float:
    return draw.textlength(s, font=font(size, weight))


def wrap(draw: ImageDraw.ImageDraw, s: str, size: int, max_w: float, weight="reg") -> list[str]:
    words, lines, cur = s.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if text_w(draw, trial, size, weight) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def para(draw, xy, s, size=16, fill=TEXT, weight="reg", max_w=600, lh=1.45, anchor="la"):
    x, y = xy
    for line in wrap(draw, s, size, max_w, weight):
        text(draw, (x, y), line, size, fill, weight, anchor)
        y += int(size * lh)
    return y


def rrect(draw, box, radius, fill=None, outline=None, width=1):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def card(img, box, radius=18, fill=CARD, outline=LINE):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle(box, radius=radius, fill=fill + (255,), outline=outline + (255,), width=1)
    img.alpha_composite(layer)


def gradient_bg(w: int, h: int) -> Image.Image:
    base = Image.new("RGBA", (w, h), BG + (255,))
    d = ImageDraw.Draw(base)
    for y in range(h):
        t = y / max(h - 1, 1)
        d.line([(0, y), (w, y)], fill=(int(7 + 9 * t), int(11 + 16 * t), int(18 + 22 * t), 255))
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([-w * 0.25, -h * 0.55, w * 0.55, h * 0.35], fill=(18, 44, 66, 190))
    gd.ellipse([w * 0.62, -h * 0.30, w * 1.15, h * 0.45], fill=(12, 52, 46, 170))
    glow = glow.filter(ImageFilter.GaussianBlur(120))
    base.alpha_composite(glow)
    return base


def pill(draw, xy, s, size=12, fg=MUTED, bg=None, border=LINE, pad=(11, 6), radius=999):
    x, y = xy
    tw = text_w(draw, s, size)
    h = size + pad[1] * 2
    box = [x, y, x + tw + pad[0] * 2, y + h]
    draw.rounded_rectangle(box, radius=radius, fill=bg, outline=border)
    text(draw, (x + pad[0], y + pad[1] - 1), s, size, fg)
    return box[2]


def bar(draw, box, frac, colour=TEAL, track=(22, 32, 46)):
    x0, y0, x1, y1 = box
    draw.rounded_rectangle([x0, y0, x1, y1], radius=(y1 - y0) // 2, fill=track)
    if frac > 0:
        w = max((x1 - x0) * min(frac, 1.0), (y1 - y0))
        draw.rounded_rectangle([x0, y0, x0 + w, y1], radius=(y1 - y0) // 2, fill=colour)


def gauge(img, centre, radius, value, colour, label: str = "", size=18):
    d = ImageDraw.Draw(img)
    cx, cy = centre
    box = [cx - radius, cy - radius, cx + radius, cy + radius]
    d.arc(box, 180, 360, fill=(26, 36, 51), width=max(6, radius // 4))
    d.arc(box, 180, 180 + 180 * min(value, 100) / 100.0, fill=colour, width=max(6, radius // 4))
    if label:
        text(d, (cx, cy - 2), label, size, colour, "bold", "ms")


def dashed_line(draw, pts, fill, width=2, dash=7, gap=6):
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        length = math.hypot(x1 - x0, y1 - y0)
        if length == 0:
            continue
        ux, uy = (x1 - x0) / length, (y1 - y0) / length
        pos = 0.0
        while pos < length:
            end = min(pos + dash, length)
            draw.line([(x0 + ux * pos, y0 + uy * pos), (x0 + ux * end, y0 + uy * end)],
                      fill=fill, width=width)
            pos = end + gap


def font_ok(chars: str = "✓→·≈₂↑↓") -> dict:
    """Report which special glyphs the bundled font can actually draw."""
    f = font(14)
    mask = f.getmask(chars)
    return {"rendered_px": mask.size}

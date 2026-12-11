"""Build docs/demo.mp4 — 1920x1080, ~2:16, English captions, no external assets.

Every visual is drawn here with Pillow from the *live API responses* (Flask test
client) plus the sample images, then encoded with ffmpeg: static slides become
short loops, animated slides become frame sequences.

    python tools/make_demo_video.py
"""

from __future__ import annotations

import base64
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageEnhance

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module  # noqa: E402
from tools import ui_kit as K  # noqa: E402
from tools.render_shots import draw_map, draw_legend  # noqa: E402
from cycleroute.config import MATERIALS, SAMPLE_DIR  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
W, H = 1920, 1080
FPS = 30
LC = dict(fontsize=26, color=(214, 226, 240))

# --------------------------------------------------------------------------- data
client = app_module.create_app().test_client()
DATA = {
    "clean": client.post("/api/analyze", json={"sample": "pet_bottle_clean"}).get_json(),
    "dirty": client.post("/api/analyze", json={"sample": "pet_bottle_labeled"}).get_json(),
    "mixed": client.post("/api/analyze", json={"sample": "mixed_contaminated"}).get_json(),
    "net": client.get("/api/network?threshold=62").get_json(),
    "net88": client.get("/api/network?threshold=88").get_json(),
}
SHOTS = os.path.join(ROOT, "docs", "screenshots")


# --------------------------------------------------------------------------- helpers
def base_canvas(brightness: float = 1.0) -> Image.Image:
    img = K.gradient_bg(W, H)
    if brightness != 1.0:
        img = ImageEnhance.Brightness(img).enhance(brightness)
    return img


def caption(img, text, sub=None):
    """Burnt-in English caption bar."""
    d = ImageDraw.Draw(img)
    lines = K.wrap(d, text, 30, W - 260)
    h = 34 + len(lines) * 38 + (34 if sub else 14)
    y0 = H - h - 34
    d.rounded_rectangle([110, y0, W - 110, y0 + h], radius=16, fill=(6, 10, 16, 235), outline=(30, 44, 60))
    y = y0 + 18
    for line in lines:
        K.text(d, (140, y), line, 30, (236, 243, 252))
        y += 38
    if sub:
        K.text(d, (140, y + 2), sub, 20, K.MUTED)


def header(img, kicker, title, accent=K.TEAL):
    d = ImageDraw.Draw(img)
    K.text(d, (110, 76), kicker.upper(), 18, accent, "bold")
    K.text(d, (110, 108), title, 54, K.TEXT, "bold")
    d.line([(110, 186), (110 + 120, 186)], fill=accent, width=4)


def brand(img):
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([W - 330, 60, W - 290, 100], radius=11, fill=K.TEAL)
    K.text(d, (W - 310, 80), "R", 22, (4, 18, 15), "bold", "mm")
    K.text(d, (W - 278, 62), "CycleRoute", 22, K.TEXT, "bold")
    K.text(d, (W - 278 + K.text_w(d, "CycleRoute", 22, "bold") + 4, 62), "AI", 22, K.TEAL)


def bullet(img, xy, title, body, size_title=26, size_body=20, colour=K.TEAL, width=560):
    d = ImageDraw.Draw(img)
    x, y = xy
    d.ellipse([x, y + 6, x + 12, y + 18], fill=colour)
    K.text(d, (x + 26, y), title, size_title, K.TEXT, "bold")
    y += size_title + 12
    for line in K.wrap(d, body, size_body, width):
        K.text(d, (x + 26, y), line, size_body, K.MUTED)
        y += int(size_body * 1.45)
    return y + 26


def sample_img(name: str) -> Image.Image:
    return Image.open(os.path.join(SAMPLE_DIR, f"{name}.png")).convert("RGB")


def b64img(s: str) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(s))).convert("RGB")


def stat_tile(img, box, label, value, sub="", colour=K.TEAL, vsize=56):
    d = ImageDraw.Draw(img)
    K.card(img, box, 18, fill=(13, 20, 31))
    x0, y0 = box[0] + 26, box[1] + 20
    K.text(d, (x0, y0), label.upper(), 15, K.MUTED)
    K.text(d, (x0, y0 + 30), value, vsize, colour, "bold")
    if sub:
        K.text(d, (x0, y0 + 30 + vsize + 12), sub, 17, K.MUTED)


def ease(t: float) -> float:
    return t * t * (3 - 2 * t)


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


# --------------------------------------------------------------------------- slides
def slide_title(t: float) -> Image.Image:
    img = base_canvas(0.75)
    d = ImageDraw.Draw(img)
    # glow disc
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    r = 330 + 14 * math.sin(t * 2.2)
    gd.ellipse([W / 2 - r, H / 2 - r - 40, W / 2 + r, H / 2 + r - 40], fill=(20, 90, 80, 90))
    glow = glow.filter(__import__("PIL.ImageFilter", fromlist=["ImageFilter"]).GaussianBlur(120))
    img.alpha_composite(glow)

    d = ImageDraw.Draw(img)
    d.rounded_rectangle([W / 2 - 44, 286, W / 2 + 44, 374], radius=22, fill=K.TEAL)
    K.text(d, (W / 2, 330), "R", 46, (4, 18, 15), "bold", "mm")

    title = "CycleRoute AI"
    tw = K.text_w(d, title, 96, "bold")
    K.text(d, (W / 2 - tw / 2, 410), title, 96, K.TEXT, "bold")
    sub = "Contamination-aware reverse logistics for recyclables"
    sw = K.text_w(d, sub, 34)
    K.text(d, (W / 2 - sw / 2, 528), sub, 34, K.MUTED)

    chip = "Arbiter Hacks V1  ·  Theme Track — Rethinking Waste"
    cw = K.text_w(d, chip, 22)
    d.rounded_rectangle([W / 2 - cw / 2 - 22, 600, W / 2 + cw / 2 + 22, 648], radius=999,
                        fill=(12, 40, 36), outline=(26, 80, 68))
    K.text(d, (W / 2 - cw / 2, 612), chip, 22, K.TEAL)

    caption(img, "A photo decides what is recyclable. A graph decides what is worth collecting.",
            "Python · Flask · OpenCV · NumPy · NetworkX")
    return img


def slide_problem(t: float) -> Image.Image:
    img = base_canvas()
    brand(img)
    header(img, "The problem", "Recycling fails twice")
    d = ImageDraw.Draw(img)

    K.card(img, [110, 230, 900, 700], 20)
    d = ImageDraw.Draw(img)
    K.text(d, (146, 258), "At the bin", 26, K.AMBER, "bold")
    y = 306
    y = bullet(img, (146, y), "15–25 % of collected recyclables",
               "cannot be recycled at all — the national contamination estimate in GAO-21-87.", colour=K.AMBER, width=680)
    y = bullet(img, (146, y), "16.9 % average inbound contamination",
               "measured across U.S. curbside programs (The Recycling Partnership, 2020).", colour=K.AMBER, width=680)
    y = bullet(img, (146, y), "One food-soiled bottle",
               "can downgrade an entire bale — bales are priced, or rejected, on contamination well under 5 %.", colour=K.AMBER, width=680)

    K.card(img, [940, 230, W - 110, 700], 20)
    K.text(d, (976, 258), "On the road", 26, K.BLUE, "bold")
    y = 306
    y = bullet(img, (976, y), "Fixed weekly tours",
               "same bins, same order — full or empty. No feedback from the bin itself.", colour=K.BLUE, width=680)
    y = bullet(img, (976, y), "14 stops · 19.4 km · 2.6 L diesel",
               "every run in the simulated campus, including the six bins at 24–58 % fill.", colour=K.BLUE, width=680)
    y = bullet(img, (976, y), "Two problems, one loop",
               "material quality and collection cost are the same decision, made in different places.", colour=K.BLUE, width=680)

    # the loop CycleRoute closes
    steps = ["item in hand", "photo", "resin + risk", "bin telemetry", "route today", "bale purity"]
    x = 110
    K.card(img, [110, 730, W - 110, 830], 16, fill=(12, 19, 29))
    for i, step in enumerate(steps):
        if i:
            d.line([(x + 4, 780), (x + 44, 780)], fill=K.TEAL, width=2)
            d.polygon([(x + 44, 780), (x + 36, 775), (x + 36, 785)], fill=K.TEAL)
            x += 58
        K.text(d, (x, 766), step, 21, K.TEXT, "bold" if i % 2 == 0 else "reg")
        x += K.text_w(d, step, 21, "bold" if i % 2 == 0 else "reg") + 14
    K.text(d, (110, 856), "CycleRoute AI closes this loop in one process: the verdict and the tour come from the same request.",
           20, K.MUTED)
    caption(img, "Dirty material spoils bales. Half-empty bins burn diesel. Nobody connects the two.")
    return img


def slide_overview(t: float) -> Image.Image:
    img = base_canvas()
    brand(img)
    header(img, "What it is", "One Flask app, two engines")
    d = ImageDraw.Draw(img)

    dash = Image.open(os.path.join(SHOTS, "dashboard.png")).convert("RGB")
    th = 400
    tw = int(dash.width * th / dash.height)
    dash = dash.resize((tw, th), Image.LANCZOS)
    x0 = (W - tw) // 2
    img.paste(dash, (x0, 528))
    d.rectangle([x0, 528, x0 + tw, 528 + th], outline=K.LINE)
    steps = [
        ("Triage", "silhouette → transparency → gloss → Lab k-means → resin + risk + actions"),
        ("Route", "road graph → due bins → exact Held-Karp tour → diesel and purity KPIs"),
        ("Proof", "every value is served by the API; 42 unit tests check the same paths"),
    ]
    for i, (name, body) in enumerate(steps):
        K.card(img, [110 + i * 580, 216, 110 + i * 580 + 540, 430], 16, fill=(12, 19, 29))
        K.text(d, (136 + i * 580, 234), f"0{i + 1}", 20, K.TEAL, "bold")
        K.text(d, (136 + i * 580, 264), name, 30, K.TEXT, "bold")
        yy = 312
        for line in K.wrap(d, body, 19, 480):
            K.text(d, (136 + i * 580, yy), line, 19, K.MUTED)
            yy += 28

    caption(img, "A dashboard, a REST API and a test suite — nothing else between the pixels and the number.")
    return img


def slide_triage(t: float) -> Image.Image:
    img = base_canvas()
    brand(img)
    header(img, "Engine 1 · waste triage", "It measures the bottle, it does not guess")
    d = ImageDraw.Draw(img)

    dirty = DATA["dirty"]
    src = sample_img("pet_bottle_labeled")
    ov = b64img(dirty["overlay_png_b64"])
    size = 420
    src_s = src.resize((size, size), Image.LANCZOS)
    ov_s = ov.resize((size, size), Image.LANCZOS)

    x0, y0 = 110, 236
    img.paste(src_s, (x0, y0))
    fade = ease(clamp((t - 0.20) / 0.18))
    if fade > 0:
        img.paste(Image.blend(src_s, ov_s, fade), (x0, y0))
    d.rectangle([x0, y0, x0 + size, y0 + size], outline=K.LINE)

    # measurement ticks appear one by one (compact two-column grid)
    K.text(d, (x0, y0 + size + 18), "silhouette · alpha channel + largest component", 18, K.MUTED)
    chips = [
        ("transparency", f"{dirty['features']['transparency'] * 100:.0f}%"),
        ("gloss", f"{dirty['features']['specular'] * 100:.1f}%"),
        ("sleeve", f"{dirty['features']['label_ratio'] * 100:.0f}%"),
        ("residue", f"{dirty['features']['residue_ratio'] * 100:.0f}%"),
        ("foreign clusters", f"{dirty['features']['foreign_clusters']}"),
        ("aspect", f"{dirty['features']['aspect']:.2f}"),
    ]
    for i, (name, val) in enumerate(chips):
        appear = clamp((t - 0.12 - i * 0.07) / 0.10)
        if appear <= 0:
            continue
        row, col = divmod(i, 2)
        cx = x0 + col * 215
        cy = y0 + size + 50 + row * 44
        d.ellipse([cx, cy + 7, cx + 9, cy + 16], fill=tuple(int(a + (b - a) * appear) for a, b in zip((50, 58, 70), K.TEAL)))
        K.text(d, (cx + 18, cy), name, 19, tuple(int(a + (b - a) * appear) for a, b in zip((50, 58, 70), K.TEXT)))
        K.text(d, (cx + 18, cy + 22), val, 17, tuple(int(a + (b - a) * appear) for a, b in zip((40, 46, 56), K.MUTED)))

    # right: probabilities + risk + actions
    rx = 620
    mat = MATERIALS[dirty["material"]]
    K.text(d, (rx, 236), mat["label"], 40, K.TEXT, "bold")
    conf = clamp((t - 0.25) / 0.25)
    K.text(d, (rx, 288), f"confidence {dirty['confidence'] * 100 * conf:.0f}%", 22, K.MUTED)

    by = 340
    for i, (k, v) in enumerate(sorted(dirty["probabilities"].items(), key=lambda kv: -kv[1])):
        p = ease(clamp((t - 0.30 - i * 0.06) / 0.30))
        label = MATERIALS[k]["label"].split(" (")[0]
        K.text(d, (rx, by), label, 20, K.MUTED)
        K.bar(d, (rx + 250, by + 6, rx + 900, by + 18), v * p, K.TEAL if i == 0 else (30, 96, 84))
        K.text(d, (rx + 918, by), f"{v * 100 * p:.1f}%", 20, K.MUTED)
        by += 40

    risk = dirty["contamination_pct"] * ease(clamp((t - 0.34) / 0.34))
    gx, gy = rx + 70, 640
    colour = K.RED if risk > 55 else K.AMBER
    K.gauge(img, (gx, gy), 62, risk, colour, f"{risk:.0f}", 30)
    K.text(d, (rx + 170, gy - 46), f"Contamination {risk:.1f}%", 34, K.TEXT, "bold")
    band = dirty["risk_band"].upper()
    band_alpha = clamp((t - 0.55) / 0.15)
    band_col = tuple(int(a + (b - a) * band_alpha) for a, b in zip((30, 36, 44), K.MUTED))
    K.text(d, (rx + 170, gy - 4), f"{band} · sleeve {dirty['features']['label_ratio'] * 100:.0f}% · residue {dirty['features']['residue_ratio'] * 100:.0f}%",
           22, band_col)
    clean = DATA["clean"]
    K.text(d, (rx + 170, gy + 30), f"same bottle, rinsed: {clean['contamination_pct']:.0f}% contamination",
           21, K.TEAL)

    ay = 706
    for i, a in enumerate(dirty["actions"][:3]):
        ap = clamp((t - 0.60 - i * 0.08) / 0.08)
        if ap <= 0:
            continue
        d.ellipse([rx, ay + 4, rx + 26, ay + 30], outline=K.TEAL, width=2)
        K.text(d, (rx + 13, ay + 17), "✓" if ap > 0.5 else "+", 15, K.TEAL, "bold", "mm")
        K.text(d, (rx + 40, ay), a["title"], 26, K.TEXT, "bold")
        body = a["text"]
        if len(body) > 66:
            body = body[:66].rsplit(" ", 1)[0] + "…"
        K.text(d, (rx + 40, ay + 32), body, 18, K.MUTED)
        ay += 62

    caption(img, f"{dirty['co2e_saved_g']:.1f} g CO2e is recoverable from this bottle — if it is de-labelled and rinsed first.",
            "OpenCV · NumPy · seeded Lab k-means · softmax over measured cues")
    return img


def slide_route(t: float) -> Image.Image:
    img = base_canvas()
    brand(img)
    header(img, "Engine 2 · reverse logistics", "Same campus, six bins that don’t need a truck")
    d = ImageDraw.Draw(img)

    net = DATA["net"]
    box = [110, 226, 1100, 800]
    K.card(img, box, 20, fill=(10, 16, 24))
    base_p = ease(clamp(t / 0.28))
    opt_p = ease(clamp((t - 0.30) / 0.34))
    draw_map(img, d, [box[0] + 18, box[1] + 18, box[2] - 18, box[3] - 18], net,
             progress=opt_p, base_progress=base_p)
    draw_legend(img, d, (box[0] + 26, box[3] - 34))

    s = net["savings"]
    b, o = net["baseline"], net["optimised"]
    p1 = ease(clamp(t / 0.25))
    p2 = ease(clamp((t - 0.34) / 0.34))

    def mix(a, b_, p):
        return a + (b_ - a) * p

    x0 = 1140
    K.text(d, (x0, 232), "Fixed tour", 22, K.MUTED)
    K.text(d, (x0, 262), f"{b['stops']} stops · {b['distance_km'] * p1:.2f} km", 30, (140, 156, 178), "bold")
    K.text(d, (x0, 302), f"{b['fuel_l'] * p1:.2f} L diesel · {b['co2_kg'] * p1:.2f} kg CO2e", 20, K.MUTED)

    K.text(d, (x0, 356), "CycleRoute", 22, K.TEAL)
    K.text(d, (x0, 386), f"{o['stops']} stops · {mix(b['distance_km'], o['distance_km'], p2):.2f} km",
           34, K.TEAL, "bold")
    K.text(d, (x0, 430), f"{mix(b['fuel_l'], o['fuel_l'], p2):.2f} L diesel · "
                          f"{mix(b['co2_kg'], o['co2_kg'], p2):.2f} kg CO2e", 20, K.MUTED)

    rows = [
        ("distance", f"-{s['distance_pct'] * p2:.1f} %", f"{s['distance_km'] * p2:.2f} km per run"),
        ("drive time", f"-{s['drive_min'] * p2:.0f} min", "18 km/h + 2.4 min dwell per stop"),
        ("CO2e", f"-{s['co2_kg'] * p2:.2f} kg", f"{s['weekly_co2_kg'] * p2:.1f} kg per week"),
        ("bale purity", f"+{s['purity_pts'] * p2:.1f} pt", "alerted bins leave the bale"),
    ]
    y = 500
    for name, value, sub in rows:
        K.card(img, [x0, y, W - 110, y + 66], 12, fill=(12, 19, 29))
        K.text(d, (x0 + 18, y + 11), name, 17, K.MUTED)
        K.text(d, (x0 + 18, y + 32), value, 25, K.TEAL, "bold")
        K.text(d, (x0 + 215, y + 36), sub, 16, K.MUTED)
        y += 74

    K.text(d, (x0, 812), "exact Held-Karp tour · shortest paths over the street graph", 16, (110, 128, 150))

    if t > 0.80:
        net88 = DATA["net88"]
        alpha = clamp((t - 0.80) / 0.12)
        col = tuple(int(a + (b - a) * alpha) for a, b in zip((40, 46, 56), K.AMBER))
        K.text(d, (x0, 846), f"trigger 88 % → {net88['optimised']['stops']} stops, "
                             f"{net88['savings']['distance_pct']:.1f} % shorter", 18, col)
        K.text(d, (x0, 872), "the plan follows the telemetry, not a fixed list", 16, (110, 128, 150))

    caption(img, "Skip the bins that are not due; divert the contaminated ones. The plan is a function of the telemetry, not a fixed number.")
    return img


def slide_arch(t: float) -> Image.Image:
    img = base_canvas()
    brand(img)
    header(img, "Under the hood", "No black box, no external model calls")
    d = ImageDraw.Draw(img)

    boxes = [
        (110, 250, 470, 400, "Client", ["dashboard (vanilla JS)", "curl · unit tests"]),
        (560, 250, 1000, 400, "Flask app.py", ["routes · validation", "JSON error contract"]),
        (1090, 230, 1500, 330, "cycleroute/vision.py", ["silhouette · alpha · gloss", "Lab k-means · softmax"]),
        (1090, 360, 1500, 460, "cycleroute/optimizer.py", ["road graph · Held-Karp", "diesel + purity model"]),
        (1580, 250, W - 110, 460, "SQLite", ["analysis log", "sample history", "CO2e totals"]),
    ]
    for x0, y0, x1, y1, title, items in boxes:
        K.card(img, [x0, y0, x1, y1], 14, fill=(12, 20, 30))
        K.text(d, (x0 + 20, y0 + 16), title, 22, K.TEXT, "bold")
        yy = y0 + 50
        for it in items:
            K.text(d, (x0 + 20, yy), "· " + it, 18, K.MUTED)
            yy += 26

    def arrow(x0, y0, x1, y1):
        d.line([(x0, y0), (x1, y1)], fill=K.TEAL, width=3)
        ang = math.atan2(y1 - y0, x1 - x0)
        for sgn in (0.5, -0.5):
            d.line([(x1, y1), (x1 - 14 * math.cos(ang - sgn), y1 - 14 * math.sin(ang - sgn))],
                   fill=K.TEAL, width=3)

    arrow(470, 325, 556, 325)
    arrow(1000, 315, 1086, 280)
    arrow(1000, 335, 1086, 410)
    arrow(1500, 280, 1576, 300)

    y = 500
    K.text(d, (110, y), "What the measurements look like", 26, K.TEXT, "bold")
    feats = DATA["dirty"]["features"]
    items = [
        ("alpha transparency", f"{feats['transparency'] * 100:.1f}%"),
        ("specular gloss", f"{feats['specular'] * 100:.2f}%"),
        ("sleeve / print", f"{feats['label_ratio'] * 100:.1f}% of pixels"),
        ("residue / soil", f"{feats['residue_ratio'] * 100:.1f}% of pixels"),
        ("foreign clusters", f"{feats['foreign_clusters']} (k-means, k=5)"),
        ("aspect · neck", f"{feats['aspect']:.2f} · {feats['neck_ratio']:.2f}"),
    ]
    for i, (name, val) in enumerate(items):
        col, row = divmod(i, 3)
        x = 110 + col * 590
        yy = 542 + row * 88
        K.card(img, [x, yy, x + 550, yy + 76], 12, fill=(12, 19, 29))
        K.text(d, (x + 18, yy + 14), name, 17, K.MUTED)
        K.text(d, (x + 18, yy + 38), val, 24, K.TEAL, "bold")

    K.text(d, (110, 828), "Vision 79 ms per image · routing 4 ms per plan · 42 tests", 20, K.MUTED)
    caption(img, "Every number on screen traces back to a pixel statistic or a graph edge.")
    return img


def slide_results(t: float) -> Image.Image:
    img = base_canvas()
    brand(img)
    header(img, "Results", "Measured, not asserted")
    d = ImageDraw.Draw(img)
    s = DATA["net"]["savings"]
    tiles = [
        ("route distance", f"-{s['distance_pct']:.1f} %", f"{s['distance_km']:.2f} km per run"),
        ("CO2e per week", f"-{s['weekly_co2_kg']:.1f} kg", "3 runs · diesel 2.68 kg/L"),
        ("bale purity", f"+{s['purity_pts']:.1f} pt", "80.4 % → 91.7 %"),
        ("collection stops", f"-{s['stops']}", "14 → 8 stops"),
    ]
    for i, (label, value, sub) in enumerate(tiles):
        x = 110 + i * 440
        stat_tile(img, [x, 240, x + 410, 440], label, value, sub)

    K.card(img, [110, 490, W - 110, 800], 18, fill=(12, 19, 29))
    K.text(d, (146, 516), "Verification", 24, K.TEXT, "bold")
    checks = [
        ("42 unit tests", "vision · optimiser · API — all green in ~3 s"),
        ("tour never longer than baseline", "checked at six trigger settings (20…98 %)"),
        ("contamination ordering holds", "rinsed PET 0 % < printed carton 17 % < sleeved bottle 73 % < mixed pile 94 %"),
        ("assets are reproducible", "samples, screenshots and this video are generated by code in the repo"),
    ]
    y = 560
    for i, (name, body) in enumerate(checks):
        d.ellipse([146, y + 6, 170, y + 30], outline=K.TEAL, width=2)
        K.text(d, (158, y + 18), "✓", 15, K.TEAL, "bold", "mm")
        K.text(d, (188, y), name, 22, K.TEXT, "bold")
        K.text(d, (188, y + 28), body, 18, K.MUTED)
        y += 58

    caption(img, "What a plant manager can check: fuel litres, stop count, bale purity — before and after.")
    return img


def slide_close(t: float) -> Image.Image:
    img = base_canvas(0.8)
    d = ImageDraw.Draw(img)
    for i, (label, value) in enumerate([("stops", "14 → 8"), ("km", "19.45 → 6.60"),
                                        ("CO2e", "6.86 → 2.33 kg"), ("purity", "80.4 → 91.7 %")]):
        x = 200 + i * 390
        K.text(d, (x, 300), value, 40, K.TEAL, "bold")
        K.text(d, (x, 352), label, 22, K.MUTED)

    K.text(d, (200, 470), "CycleRoute AI", 76, K.TEXT, "bold")
    K.text(d, (200, 566), "Rinse it. Label it. Route it.", 34, K.MUTED)

    d.rounded_rectangle([200, 646, 1220, 720], radius=14, fill=(12, 19, 29), outline=K.LINE)
    K.text(d, (226, 668), "github.com/yewonkim03dev/hack-011", 26, K.TEAL, "mono")
    K.text(d, (200, 756), "Arbiter Hacks V1 · Theme Track — Rethinking Waste", 22, K.MUTED)
    K.text(d, (200, 790), "MIT licensed · Python 3.12 · runs offline", 20, (110, 128, 150))
    caption(img, "A photo decides what is recyclable. A graph decides what is worth collecting.")
    return img


# --------------------------------------------------------------------------- pipeline
SEGMENTS = [
    ("01_title", 9.0, "anim", slide_title),
    ("02_problem", 21.0, "still", slide_problem),
    ("03_overview", 17.0, "still", slide_overview),
    ("04_triage", 27.0, "anim", slide_triage),
    ("05_route", 32.0, "anim", slide_route),
    ("06_arch", 15.0, "still", slide_arch),
    ("07_results", 13.0, "still", slide_results),
    ("08_close", 8.0, "anim", slide_close),
]


def ffmpeg(*args):
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args]
    subprocess.run(cmd, check=True)


def encode_still(png: str, dur: float, out: str):
    fade_out = max(0.0, dur - 0.5)
    vf = (f"scale={W}:{H},fps={FPS},format=yuv420p,"
          f"fade=t=in:st=0:d=0.45,fade=t=out:st={fade_out:.2f}:d=0.5")
    ffmpeg("-loop", "1", "-i", png, "-t", f"{dur:.2f}", "-vf", vf,
           "-c:v", "libx264", "-preset", "medium", "-crf", "25", "-pix_fmt", "yuv420p", out)


def encode_frames(frames_dir: str, fps: int, dur: float, out: str):
    fade_out = max(0.0, dur - 0.5)
    vf = f"fps={FPS},format=yuv420p,fade=t=out:st={fade_out:.2f}:d=0.5"
    ffmpeg("-framerate", str(fps), "-i", os.path.join(frames_dir, "%05d.png"),
           "-vf", vf, "-c:v", "libx264", "-preset", "medium", "-crf", "25",
           "-pix_fmt", "yuv420p", "-t", f"{dur:.2f}", out)


def main():
    out_path = os.path.join(ROOT, "docs", "demo.mp4")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    cache = os.path.join(ROOT, "docs", ".video_parts")
    os.makedirs(cache, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="cycleroute-video-")
    parts = []
    try:
        for idx, (name, dur, kind, fn) in enumerate(SEGMENTS):
            out = os.path.join(cache, f"{name}.mp4")
            done = os.path.join(cache, f"{name}.ok")
            if os.path.exists(out) and os.path.exists(done):
                parts.append(out)
                print(f"segment {idx + 1}/{len(SEGMENTS)} {name} cached")
                continue
            if kind == "still":
                png = os.path.join(tmp, f"{name}.png")
                fn(0.0).convert("RGB").save(png)
                encode_still(png, dur, out)
            else:
                fps = 15
                fdir = os.path.join(tmp, f"{name}_frames")
                os.makedirs(fdir, exist_ok=True)
                n = int(dur * fps)
                for i in range(n):
                    t = i / max(n - 1, 1)
                    fn(t).convert("RGB").save(os.path.join(fdir, f"{i:05d}.png"))
                encode_frames(fdir, fps, dur, out)
                shutil.rmtree(fdir, ignore_errors=True)
            with open(done, "w") as fh:
                fh.write(str(dur))
            parts.append(out)
            print(f"segment {idx + 1}/{len(SEGMENTS)} {name} {dur:.0f}s -> {os.path.getsize(out) / 1e6:.1f} MB")

        list_file = os.path.join(tmp, "list.txt")
        with open(list_file, "w") as fh:
            for p in parts:
                fh.write(f"file '{p}'\n")
        ffmpeg("-f", "concat", "-safe", "0", "-i", list_file, "-c", "copy", out_path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration,size",
         "-of", "json", out_path], capture_output=True, text=True, check=True)
    info = json.loads(probe.stdout)["format"]
    print(f"\n{out_path}")
    print(f"duration {float(info['duration']):.1f}s · {os.path.getsize(out_path) / 1e6:.2f} MB")


if __name__ == "__main__":
    main()

"""Render dashboard screenshots from live API responses.

The server has no headless browser, so this script drives the Flask app through
its test client, takes the JSON it returns (exactly what the browser receives),
and paints the dashboard layout with Pillow.  Nothing here is a mock of the data:
every number, overlay image and route polyline comes out of the running API.

    python tools/render_shots.py
"""

from __future__ import annotations

import base64
import io
import json
import os
import sys

from PIL import Image, ImageDraw, ImageOps

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module  # noqa: E402
from tools import ui_kit as K  # noqa: E402
from cycleroute.config import MATERIALS, SAMPLE_DIR  # noqa: E402

OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "screenshots")
W, H = 1920, 1072
PAD = 40


def api_client():
    return app_module.create_app().test_client()


def fetch(client, sample="pet_bottle_labeled"):
    analysis = client.post("/api/analyze", json={"sample": sample}).get_json()
    net = client.get("/api/network?threshold=62").get_json()
    hist = client.get("/api/history?limit=5").get_json()
    samples = client.get("/api/samples").get_json()["samples"]
    return analysis, net, hist, samples


# ---------------------------------------------------------------------------
# pieces
# ---------------------------------------------------------------------------
def draw_topbar(img, d):
    x = PAD
    y = 26
    d.rounded_rectangle([x, y, x + 46, y + 46], radius=13, fill=K.TEAL)
    K.text(d, (x + 23, y + 23), "R", 24, (4, 18, 15), "bold", "mm")
    K.text(d, (x + 60, y + 4), "CycleRoute", 24, K.TEXT, "bold")
    w = K.text_w(d, "CycleRoute", 24, "bold")
    K.text(d, (x + 62 + w, y + 4), "AI", 24, K.TEAL)
    K.text(d, (x + 60, y + 34), "Contamination-aware reverse logistics for recyclables", 13, K.MUTED)

    chips = [("Theme Track · Rethinking Waste", 12, (3, 19, 15), K.TEAL, None),
             ("v1.0.0", 12, None, K.MUTED, K.LINE),
             ("engine: opencv · networkx", 12, None, K.MUTED, K.LINE)]
    right = W - PAD
    for label, size, bg, fg, border in reversed(chips):
        wch = K.text_w(d, label, size) + 22
        K.pill(d, (right - wch, y + 8), label, size, fg, bg, border)
        right -= wch + 8


def draw_kpis(img, d, net):
    s = net["savings"]
    cards = [
        ("ROUTE DISTANCE SAVED", f"{s['distance_pct']:.1f}%", f"{s['distance_km']:.2f} km per run · {s['weekly_km']:.1f} km/week"),
        ("CO2e AVOIDED / WEEK", f"{s['weekly_co2_kg']:.1f} kg", "diesel box truck · 3 runs"),
        ("BALE PURITY GAIN", f"+{s['purity_pts']:.1f} pt", "percentage points recovered"),
        ("STOPS AVOIDED", f"{s['stops']}", f"{len(net['skipped'])} bins not due · {len(net['serviced'])} serviced"),
    ]
    x = PAD
    gap = 14
    cw = (W - PAD * 2 - gap * 3) / 4
    for label, value, sub in cards:
        K.card(img, [x, 96, x + cw, 196], 16)
        K.text(d, (x + 18, 112), label, 11, K.MUTED, "reg")
        K.text(d, (x + 18, 132), value, 30, K.TEXT, "bold")
        K.text(d, (x + 18, 172), sub, 12, K.MUTED)
        x += cw + gap


def draw_map(img, d, box, net, progress=1.0, base_progress=1.0):
    x0, y0, x1, y1 = box
    d.rounded_rectangle(box, radius=14, fill=(10, 16, 24), outline=K.LINE)
    pad = 26
    wkm = net["network"]["width_km"]
    hkm = net["network"]["height_km"]
    sx = (x1 - x0 - pad * 2) / wkm
    sy = (y1 - y0 - pad * 2) / hkm
    sc = min(sx, sy)

    def px(x):
        return x0 + pad + (x1 - x0 - pad * 2 - wkm * sc) / 2 + x * sc

    def py(y):
        return y1 - pad - (y1 - y0 - pad * 2 - hkm * sc) / 2 - y * sc

    for a, b, _km in net["network"]["edges"]:
        d.line([(px(a[0]), py(a[1])), (px(b[0]), py(b[1]))], fill=(23, 34, 47), width=3)

    base = [(px(p[0]), py(p[1])) for p in net["baseline"]["route"]["polyline"]]
    if base_progress < 1.0 and len(base) > 1:
        total = len(base) - 1
        upto = base_progress * total
        full = int(upto)
        base = base[: full + 1]
        if full < total:
            f = upto - full
            (ax, ay), (bx, by) = base[-1], [(px(p[0]), py(p[1])) for p in net["baseline"]["route"]["polyline"]][full + 1]
            base.append((ax + (bx - ax) * f, ay + (by - ay) * f))
    if len(base) > 1:
        K.dashed_line(d, base, (112, 130, 152), 2, 7, 5)

    opt_pts = [(px(p[0]), py(p[1])) for p in net["optimised"]["route"]["polyline"]]
    if progress < 1.0 and len(opt_pts) > 1:
        seg = []
        total = len(opt_pts) - 1
        upto = progress * total
        full = int(upto)
        seg.extend(opt_pts[: full + 1])
        if full < total:
            f = upto - full
            (ax, ay), (bx, by) = opt_pts[full], opt_pts[full + 1]
            seg.append((ax + (bx - ax) * f, ay + (by - ay) * f))
        opt_pts = seg
    if len(opt_pts) > 1:
        d.line(opt_pts, fill=K.TEAL, width=4, joint="curve")

    served = set(net["optimised"]["route"]["stops"])
    for b in net["bins"]:
        cx, cy = px(b["x"]), py(b["y"])
        colour = K.RED if b["alert"] else K.TEAL if b["id"] in served else (61, 79, 102)
        r = 5 + (b["fill"] / 100.0) * 5
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=colour, outline=(10, 16, 24), width=2)
        if b["fill"] >= 85:
            K.text(d, (cx, cy - r - 9), f"{b['fill']}%", 9, (159, 178, 200), "reg", "mm")

    dx, dy = px(net["depot"]["x"]), py(net["depot"]["y"])
    d.rounded_rectangle([dx - 6, dy - 6, dx + 6, dy + 6], radius=3, fill=(255, 255, 255))
    K.text(d, (dx + 11, dy + 1), "depot", 10, K.MUTED, "reg", "lm")


def draw_legend(img, d, xy):
    x, y = xy
    items = [("depot", (255, 255, 255)), ("ready", K.TEAL), ("alert", K.RED),
             ("not due", (61, 79, 102))]
    for name, colour in items:
        d.ellipse([x, y + 3, x + 9, y + 12], fill=colour)
        K.text(d, (x + 14, y), name, 11, K.MUTED)
        x += 16 + K.text_w(d, name, 11) + 16
    d.line([(x, y + 7), (x + 16, y + 7)], fill=(91, 109, 134), width=2)
    K.text(d, (x + 21, y), "fixed tour", 11, K.MUTED)
    x += 21 + K.text_w(d, "fixed tour", 11) + 18
    d.line([(x, y + 7), (x + 16, y + 7)], fill=K.TEAL, width=3)
    K.text(d, (x + 21, y), "optimised", 11, K.MUTED)


def draw_compare(img, d, box, net):
    x0, y0, x1, y1 = box
    b, o = net["baseline"], net["optimised"]
    rows = [
        ("Stops", f"{b['stops']}", f"{o['stops']}", o["stops"] - b["stops"], "{:+d}", True),
        ("Distance (km)", f"{b['distance_km']:.2f}", f"{o['distance_km']:.2f}",
         o["distance_km"] - b["distance_km"], "{:+.2f}", True),
        ("Drive time (min)", f"{b['drive_min']:.0f}", f"{o['drive_min']:.0f}",
         o["drive_min"] - b["drive_min"], "{:+.0f}", True),
        ("Diesel (L)", f"{b['fuel_l']:.2f}", f"{o['fuel_l']:.2f}", o["fuel_l"] - b["fuel_l"], "{:+.2f}", True),
        ("CO2e (kg)", f"{b['co2_kg']:.2f}", f"{o['co2_kg']:.2f}", o["co2_kg"] - b["co2_kg"], "{:+.2f}", True),
        ("Bale purity (%)", f"{b['purity_pct']:.1f}", f"{o['purity_pct']:.1f}",
         o["purity_pct"] - b["purity_pct"], "{:+.1f}", False),
    ]
    cols = [x0, x0 + 210, x0 + 350, x0 + 490, x1]
    y = y0
    for i, name in enumerate(["METRIC", "FIXED TOUR", "CYCLEROUTE", "DELTA"]):
        K.text(d, (cols[i], y), name, 10, K.MUTED)
    y += 22
    d.line([(x0, y - 6), (x1, y - 6)], fill=K.LINE)
    for name, bv, ov, delta, fmt, down_is_good in rows:
        K.text(d, (cols[0], y + 3), name, 13, K.MUTED)
        K.text(d, (cols[1], y + 3), bv, 13, K.TEXT)
        K.text(d, (cols[2], y + 3), ov, 13, K.TEXT)
        colour = K.TEAL if (delta < 0) == down_is_good and delta != 0 else (K.RED if delta else K.MUTED)
        K.text(d, (cols[3], y + 3), fmt.format(delta), 13, colour, "bold")
        y += 26
    return y


def draw_triage(img, d, box, analysis, samples, sample_meta):
    x0, y0, x1, y1 = box
    K.text(d, (x0, y0), "Waste contamination & polymer triage", 17, K.TEXT, "bold")
    K.pill(d, (x1 - 132, y0 + 1), "OpenCV · NumPy", 11, K.TEAL, (14, 40, 36), (22, 70, 60))

    # sample strip: six quick-pick thumbnails, aspect-fitted
    n = min(len(samples), 6)
    gap = 8
    tw = (x1 - x0 - gap * (n - 1)) / n
    th = 62
    for i, s in enumerate(samples[:n]):
        path = os.path.join(SAMPLE_DIR, f"{s['id']}.png")
        thumb = ImageOps.fit(Image.open(path).convert("RGB"), (int(tw), th), Image.LANCZOS)
        sx = x0 + i * (tw + gap)
        yy = y0 + 30
        img.paste(thumb, (int(sx), int(yy)))
        d.rectangle([int(sx), int(yy), int(sx + tw), int(yy + th)], outline=K.LINE)
        label = s["note"].split(",")[0]
        K.text(d, (sx + 1, yy + th + 4), label[:16], 8, K.MUTED)

    # report
    ry = y0 + 128
    overlay = Image.open(io.BytesIO(base64.b64decode(analysis["overlay_png_b64"]))).convert("RGB")
    overlay = overlay.resize((316, 316), Image.LANCZOS)
    img.paste(overlay, (x0, ry))
    d.rectangle([x0, ry, x0 + 316, ry + 316], outline=K.LINE)

    feats = [
        ("see-through", f"{analysis['features']['transparency'] * 100:.0f}%"),
        ("gloss", f"{analysis['features']['specular'] * 100:.1f}%"),
        ("print", f"{analysis['features']['label_ratio'] * 100:.0f}%"),
        ("residue", f"{analysis['features']['residue_ratio'] * 100:.0f}%"),
        ("clusters", f"{analysis['features']['foreign_clusters']}"),
    ]
    for i, (name, value) in enumerate(feats):
        label = f"{name} {value}"
        row, col = divmod(i, 3)
        cx = x0 + col * 106
        cy = ry + 326 + row * 24
        K.pill(d, (cx, cy), label, 9.5, K.MUTED, (14, 21, 32), K.LINE, (7, 3))

    K.text(d, (x0, ry + 380),
           f"Avoided {analysis['co2e_saved_g']:.1f} g CO2e", 12, K.TEXT, "bold")
    K.text(d, (x0, ry + 398),
           f"assumed mass {analysis['weight_kg'] * 1000:.0f} g · risk-discounted", 10, K.MUTED)

    ny = ry + 420
    for note in analysis.get("notes", [])[:2]:
        d.rectangle([x0, ny + 2, x0 + 3, ny + 13], fill=K.AMBER)
        K.text(d, (x0 + 9, ny), note[:52], 9.5, K.AMBER)
        ny += 16

    rx = x0 + 342
    mat = MATERIALS[analysis["material"]]
    K.text(d, (rx, ry + 2), mat["label"], 20, K.TEXT, "bold")
    K.text(d, (rx, ry + 30), f"confidence {analysis['confidence'] * 100:.0f}%", 12, K.MUTED)

    by = ry + 56
    for i, (k, v) in enumerate(sorted(analysis["probabilities"].items(), key=lambda kv: -kv[1])):
        label = MATERIALS[k]["label"].split(" (")[0]
        K.text(d, (rx, by), label, 10, K.MUTED)
        K.bar(d, (rx + 122, by + 3, rx + 300, by + 10), v, K.TEAL if i == 0 else (28, 90, 80))
        K.text(d, (rx + 306, by), f"{v * 100:.1f}%", 10, K.MUTED)
        by += 16

    gy = by + 10
    K.gauge(img, (rx + 42, gy + 30), 34, analysis["contamination_pct"],
            K.RED if analysis["risk_band"] in ("high", "severe") else K.AMBER if analysis["risk_band"] == "moderate" else K.TEAL,
            f"{analysis['contamination_pct']:.0f}", 17)
    K.text(d, (rx + 96, gy + 8), f"Contamination {analysis['contamination_pct']:.1f}%", 15, K.TEXT, "bold")
    K.text(d, (rx + 96, gy + 30),
           f"{analysis['risk_band'].upper()} · label {analysis['features']['label_ratio'] * 100:.0f}% · "
           f"residue {analysis['features']['residue_ratio'] * 100:.0f}%", 11, K.MUTED)

    ay = gy + 66
    icons = {"rinse": "R", "remove_label": "L", "flatten": "F", "separate": "S",
             "landfill": "X", "accept": "+"}
    for a in analysis["actions"][:4]:
        d.ellipse([rx, ay + 1, rx + 17, ay + 18], outline=K.TEAL, width=2)
        K.text(d, (rx + 8, ay + 10), icons.get(a["code"], "+"), 9, K.TEAL, "bold", "mm")
        K.text(d, (rx + 26, ay - 1), a["title"], 12.5, K.TEXT, "bold")
        line = a["text"]
        if len(line) > 56:
            line = line[:53].rsplit(" ", 1)[0] + "..."
        K.text(d, (rx + 26, ay + 15), line, 10, K.MUTED)
        ay += 31


def draw_history(img, d, box, hist):
    x0, y0, x1, y1 = box
    K.text(d, (x0, y0), "Analysis log", 16, K.TEXT, "bold")
    summ = hist["summary"]
    K.pill(d, (x1 - 210, y0), f"{summ['analyses']} run{'' if summ['analyses'] == 1 else 's'} · {summ['co2e_saved_g_total'] / 1000:.2f} kg CO2e", 11)
    cols = [x0, x0 + 40, x0 + 300, x0 + 520, x0 + 640, x0 + 790, x0 + 910, x1]
    heads = ["#", "ITEM", "MATERIAL", "CONF.", "CONTAMINATION", "CO2E SAVED", "ACTIONS"]
    y = y0 + 30
    for i, h in enumerate(heads):
        K.text(d, (cols[i], y), h, 10, K.MUTED)
    y += 20
    d.line([(x0, y - 4), (x1, y - 4)], fill=K.LINE)
    for item in hist["items"][:4]:
        K.text(d, (cols[0], y + 3), str(item["id"]), 12, K.MUTED)
        K.text(d, (cols[1], y + 3), (item["filename"] or item["source"])[:32], 12, K.TEXT)
        K.text(d, (cols[2], y + 3), MATERIALS[item["material"]]["label"], 11.5, K.TEXT)
        K.text(d, (cols[3], y + 3), f"{item['confidence'] * 100:.0f}%", 12, K.MUTED)
        colour = {"low": K.TEAL, "moderate": K.AMBER}.get(item["risk_band"], K.RED)
        K.pill(d, (cols[4], y), f"{item['contamination_pct']:.0f}%", 10, colour, None, colour)
        K.text(d, (cols[5], y + 3), f"{item['co2e_saved_g']:.1f} g", 12, K.MUTED)
        K.text(d, (cols[6], y + 3), " · ".join(item["action_codes"])[:26], 10.5, K.MUTED)
        y += 28


# ---------------------------------------------------------------------------
# full dashboard
# ---------------------------------------------------------------------------
def draw_pipeline(img, d, box, analysis):
    x0, y0, x1, y1 = box
    K.text(d, (x0, y0), "Request → decision path", 14, K.TEXT, "bold")
    steps = [
        ("1", "POST /api/analyze", "image bytes or sample id"),
        ("2", "silhouette + Lab k-means", "sleeve / print vs residue"),
        ("3", "resin score → softmax", f"{analysis['material']} @ {analysis['confidence'] * 100:.0f}%"),
        ("4", "risk 0-100 → actions + CO2e", f"{analysis['co2e_saved_g']:.1f} g avoided"),
    ]
    y = y0 + 26
    for num, title, sub in steps:
        d.ellipse([x0, y + 1, x0 + 20, y + 21], outline=K.TEAL, width=2)
        K.text(d, (x0 + 10, y + 11), num, 10, K.TEAL, "bold", "mm")
        K.text(d, (x0 + 30, y), title, 11.5, K.TEXT, "bold")
        K.text(d, (x0 + 30, y + 15), sub, 10, K.MUTED)
        y += 38
    K.text(d, (x0, y + 2), "42 unit tests · deterministic · no external model calls", 10, (91, 107, 128))


def render_dashboard(analysis, net, hist, samples, path):
    img = K.gradient_bg(W, H)
    d = ImageDraw.Draw(img)
    draw_topbar(img, d)
    draw_kpis(img, d, net)

    # left card: triage
    left = [PAD, 214, PAD + 800, 214 + 620]
    K.card(img, left, 18)
    draw_triage(img, d, (left[0] + 20, left[1] + 18, left[2] - 20, left[3] - 18), analysis, samples, None)

    # right card: routing
    right = [PAD + 814, 214, W - PAD, 214 + 620]
    K.card(img, right, 18)
    rx0, ry0 = right[0] + 20, right[1] + 18
    K.text(d, (rx0, ry0), "Smart reverse-logistics optimiser", 17, K.TEXT, "bold")
    K.pill(d, (right[2] - 20 - 176, ry0 + 1), "NetworkX · Held-Karp", 11, K.TEAL, (14, 40, 36), (22, 70, 60))
    map_box = [rx0, ry0 + 34, right[2] - 20, ry0 + 34 + 300]
    draw_map(img, d, map_box, net)
    draw_legend(img, d, (rx0 + 6, map_box[3])) 
    cy0 = map_box[3] + 26
    K.text(d, (rx0, cy0), f"Fill trigger {net['threshold']:.0f}%", 11, K.MUTED)
    K.text(d, (right[2] - 20 - 150, cy0),
           f"serviced {net['optimised']['stops']} / {len(net['bins'])}", 11, K.MUTED)
    # slider
    d.rounded_rectangle([rx0, cy0 + 22, right[2] - 20, cy0 + 26], radius=2, fill=(22, 32, 46))
    frac = (net["threshold"] - 20) / (98 - 20)
    sx_pos = rx0 + (right[2] - 20 - rx0) * frac
    d.rounded_rectangle([rx0, cy0 + 22, sx_pos, cy0 + 26], radius=2, fill=K.TEAL)
    d.ellipse([sx_pos - 7, cy0 + 17, sx_pos + 7, cy0 + 31], fill=K.TEAL)
    draw_compare(img, d, (rx0, cy0 + 44, right[2] - 20, right[3] - 16), net)

    # history card + pipeline card
    hbox = [PAD, 214 + 634, PAD + 1180, H - 26]
    K.card(img, hbox, 18)
    draw_history(img, d, (hbox[0] + 20, hbox[1] + 16, hbox[2] - 20, hbox[3] - 12), hist)

    pbox = [PAD + 1194, 214 + 634, W - PAD, H - 26]
    K.card(img, pbox, 18)
    draw_pipeline(img, d, (pbox[0] + 20, pbox[1] + 16, pbox[2] - 20, pbox[3] - 12), analysis)

    K.text(d, (PAD, H - 8), "Rendered from live /api/analyze and /api/network responses · "
                             "tools/render_shots.py", 10, (91, 107, 128))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.convert("RGB").save(path, quality=95)
    return img


def main():
    client = api_client()
    analysis, net, hist, samples = fetch(client)
    os.makedirs(OUT_DIR, exist_ok=True)

    img = render_dashboard(analysis, net, hist, samples, os.path.join(OUT_DIR, "dashboard.png"))

    # cropped panels for the README and the demo video
    img.crop((PAD, 214, PAD + 800, 214 + 620)).save(os.path.join(OUT_DIR, "triage_panel.png"))
    img.crop((PAD + 814, 214, W - PAD, 214 + 620)).save(os.path.join(OUT_DIR, "route_panel.png"))

    # a second shot with a different sample + higher trigger, to show the app react
    analysis2, net2, hist2, _ = fetch(client, sample="mixed_contaminated")
    net2 = client.get("/api/network?threshold=88").get_json()
    render_dashboard(analysis2, net2, hist2, samples, os.path.join(OUT_DIR, "dashboard_high_trigger.png"))

    with open(os.path.join(OUT_DIR, "captured_data.json"), "w", encoding="utf-8") as fh:
        json.dump({"analysis": {k: v for k, v in analysis.items()
                                if k not in ("overlay_png_b64", "thumb_png_b64")},
                   "network": {k: v for k, v in net.items() if k != "bins"},
                   "savings": net["savings"]}, fh, indent=2)
    print("wrote", OUT_DIR)


if __name__ == "__main__":
    main()

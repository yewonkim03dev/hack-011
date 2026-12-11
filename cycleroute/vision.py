"""Waste contamination & polymer triage.

Everything here is measurable image processing on the uploaded pixels - no
network calls, no pretrained weights:

* silhouette recovery (alpha channel when present, otherwise background-statistics
  segmentation with hole filling),
* transparency measurement (mean alpha, or background-coloured holes inside the
  silhouette for opaque formats such as JPEG),
* gloss measurement: specular highlights are found as *local* brightness spikes
  over a blurred luminance surface, so a white bottle is not mistaken for glass,
* foreign-region segmentation: Lab k-means over the object, the largest cluster is
  the body and every other cluster is typed as sleeve/label print or as residue
  (food, coffee, oil, soil) from its chroma and brightness,
* a five-class resin decision (PET, HDPE, aluminium, paper/carton, mixed) from a
  feature-score model, normalised with a softmax,
* a 0-100 contamination risk score, an operator action plan and an avoided-CO2e
  estimate that is discounted by recoverability.
"""

from __future__ import annotations

import base64
import io
import math
from dataclasses import dataclass, field

import cv2
import numpy as np
from PIL import Image

from .config import ACTIONS, MATERIAL_ORDER, MATERIALS, VISION


class AnalysisError(ValueError):
    """Raised when an image cannot be interpreted at all."""


@dataclass
class Analysis:
    material: str
    confidence: float
    probabilities: dict
    contamination_pct: float
    risk_band: str
    actions: list
    co2e_saved_g: float
    weight_kg: float
    features: dict
    regions: dict
    overlay_png_b64: str
    thumb_png_b64: str
    width: int
    height: int
    notes: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return dict(self.__dict__)


# ---------------------------------------------------------------------------
# image loading and silhouette
# ---------------------------------------------------------------------------
def _load(image_bytes: bytes) -> np.ndarray:
    try:
        img = Image.open(io.BytesIO(image_bytes))
        img.load()
    except Exception as exc:
        raise AnalysisError(f"unsupported or corrupt image: {exc}") from exc
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
    arr = np.array(img)
    if arr.ndim != 3:
        raise AnalysisError("grayscale or palette image could not be normalised")
    return arr


def _silhouette(rgba: np.ndarray) -> tuple[np.ndarray, float]:
    """Return the filled object silhouette and its transparency in [0, 1]."""
    h, w = rgba.shape[:2]
    alpha = rgba[..., 3] if rgba.shape[2] == 4 else None
    rgb = rgba[..., :3].astype(np.int16)

    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    bg = np.median(border, axis=0)
    dist = np.sqrt(((rgb - bg) ** 2).sum(axis=2))
    by_colour = dist > VISION["bg_distance"]

    alpha_transparency = 0.0
    if alpha is not None and int(alpha.min()) < 245:
        semi = (alpha < 245) & (alpha > 8)
        raw = (by_colour | semi).astype(np.uint8)
        px = alpha[by_colour | semi].astype(np.float32)
        if px.size:
            alpha_transparency = float(max(0.0, 1.0 - px.mean() / 255.0))
    else:
        raw = by_colour.astype(np.uint8)

    n, labels, stats, _ = cv2.connectedComponentsWithStats(raw, 8)
    if n <= 1:
        raise AnalysisError("no object detected in the image")
    largest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    if stats[largest, cv2.CC_STAT_AREA] < 0.008 * h * w:
        raise AnalysisError("object too small to analyse")

    comp = (labels == largest).astype(np.uint8)
    flood = comp.copy()
    canvas = np.zeros((h + 2, w + 2), np.uint8)
    cv2.floodFill(flood, canvas, (0, 0), 1)
    holes = (flood == 0).astype(np.uint8)
    filled = np.clip(comp + holes, 0, 1)
    filled = cv2.morphologyEx(filled, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8), iterations=2)
    filled = cv2.morphologyEx(filled, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))

    hollow = 1.0 - (comp.sum() / max(filled.sum(), 1))
    transparency = max(alpha_transparency, min(float(hollow), 0.9) * 0.8)
    return filled, float(transparency)


# ---------------------------------------------------------------------------
# measurements
# ---------------------------------------------------------------------------
def _circular_hue(h: np.ndarray, s: np.ndarray) -> tuple[float, float]:
    """Weighted circular mean hue (OpenCV 0-180 scale) and concentration R in [0, 1]."""
    sel = s > 40
    if int(sel.sum()) < 50:
        sel = s > 20
    if int(sel.sum()) < 50:
        return 0.0, 0.0
    ang = h[sel].astype(np.float64) * (np.pi / 90.0)
    weight = s[sel].astype(np.float64)
    total = float(weight.sum())
    x = float((np.cos(ang) * weight).sum()) / total
    y = float((np.sin(ang) * weight).sum()) / total
    mean = (math.atan2(y, x) % (2 * math.pi)) * (90.0 / math.pi)
    return float(mean), float(min(1.0, math.hypot(x, y)))


def _specular(v: np.ndarray, s: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Highlights = pixels much brighter than a blurred version of themselves."""
    vf = v.astype(np.float32)
    smooth = cv2.GaussianBlur(vf, (0, 0), 11.0)
    spike = (vf - smooth) > 26.0
    return (spike & (s <= 60) & (v >= 190) & (mask > 0)).astype(np.uint8)


def _foreign_regions(rgb: np.ndarray, mask: np.ndarray,
                     spec: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict]:
    """k-means colour clustering inside the silhouette.

    The largest cluster is the body; clusters that sit within a shading tolerance
    of it, or that are blown-out glare, are folded back into the body.  Every
    remaining cluster larger than ``min_cluster_frac`` of the item is foreign
    matter, typed as sleeve/print (chromatic and bright) or as residue/soil
    (materially darker than the body).
    """
    obj = (mask > 0) & (spec == 0)
    n_px = int(obj.sum())
    label_mask = np.zeros(mask.shape, np.uint8)
    residue_mask = np.zeros(mask.shape, np.uint8)
    foreign_mask = np.zeros(mask.shape, np.uint8)
    summary = {"clusters": [], "body_lab": None, "foreign_clusters": 0}

    if n_px < 400:
        return label_mask, residue_mask, foreign_mask, summary

    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    ys, xs = np.nonzero(obj)
    keep_idx = None
    if n_px > 40000:
        keep_idx = np.linspace(0, n_px - 1, 40000).astype(np.int64)
        ys_s, xs_s = ys[keep_idx], xs[keep_idx]
    else:
        ys_s, xs_s = ys, xs
    samples = lab[ys_s, xs_s].astype(np.float32)

    k = 5 if len(samples) >= 240 else max(2, len(samples) // 40)
    cv2.setRNGSeed(11)
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 24, 1.0)
    _, _, centers = cv2.kmeans(samples, k, None, criteria, 3, cv2.KMEANS_PP_CENTERS)
    centers = centers.astype(np.float32)

    px = samples
    d = ((px[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
    assign_sample = d.argmin(axis=1)

    areas = np.bincount(assign_sample, minlength=k)
    body = int(np.argmax(areas))
    body_lab = centers[body]
    body_L = float(body_lab[0])
    body_chroma = float(np.linalg.norm(centers[body][1:] - 128.0))

    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    hh_s = hsv[ys_s, xs_s, 0].astype(np.float32)
    ss_s = hsv[ys_s, xs_s, 1].astype(np.float32)
    vv_s = hsv[ys_s, xs_s, 2].astype(np.float32)

    total = float(len(assign_sample))
    body_share = float(areas[body]) / total
    summary["body_lab"] = [round(body_L, 2),
                           round(float(body_lab[1]) - 128, 2),
                           round(float(body_lab[2]) - 128, 2)]
    foreign_ids = []
    for ci in range(k):
        if ci == body:
            continue
        sel = assign_sample == ci
        area = int(sel.sum())
        frac = area / total
        L = float(centers[ci][0])
        chroma = float(np.linalg.norm(centers[ci][1:] - 128.0))
        dist = float(np.linalg.norm(centers[ci] - body_lab))
        mean_s = float(ss_s[sel].mean())
        mean_v = float(vv_s[sel].mean())
        mean_h = float(hh_s[sel].mean())
        if frac < VISION["min_cluster_frac"]:
            continue
        glaze = mean_s < 34 and mean_v > 232
        summary["clusters"].append({
            "area_frac": round(frac, 4), "L": round(L, 1), "chroma": round(chroma, 1),
            "sat": round(mean_s, 1), "val": round(mean_v, 1), "hue": round(mean_h, 1),
            "lab_dist": round(dist, 1), "kind": "glare" if glaze else
            ("body" if dist < VISION["body_tolerance"] else "foreign"),
        })
        if glaze or dist < VISION["body_tolerance"]:
            body_share += frac
            continue
        chromatic = chroma > 28 or mean_s > 60
        dark = L < body_L - 45
        if not (chromatic or dark):
            body_share += frac
            continue
        foreign_ids.append(ci)

    if not foreign_ids:
        return label_mask, residue_mask, foreign_mask, summary

    sel_foreign = np.isin(assign_sample, foreign_ids)
    # type each foreign cluster: soil is chromatically dull and dark, print is not
    for ci in foreign_ids:
        sel = assign_sample == ci
        L = float(centers[ci][0])
        mean_s = float(ss_s[sel].mean())
        mean_v = float(vv_s[sel].mean())
        dark = (L < body_L - VISION["residue_dark_delta"]) and mean_v < 190
        # soil is dark (coffee, grease, mould); bright saturated areas are print
        soil = dark and mean_v < 105
        target = residue_mask if soil else label_mask
        region = np.zeros(mask.shape, np.uint8)
        region[ys_s[sel], xs_s[sel]] = 1
        region = cv2.morphologyEx(region, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
        region = cv2.morphologyEx(region, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        target |= region
        foreign_mask |= region

    summary["foreign_clusters"] = len(foreign_ids)
    summary["body_share"] = round(min(body_share, 1.0), 4)
    del keep_idx, body_chroma
    return label_mask, residue_mask, foreign_mask, summary


def _hue_share(h: np.ndarray, s: np.ndarray, dom_hue: float, tol: float = 20.0) -> float:
    """Share of saturated pixels that belong to the dominant hue family."""
    sel = s > 45
    if int(sel.sum()) < 50:
        return 1.0
    delta = np.abs(h[sel].astype(np.float32) - dom_hue)
    delta = np.minimum(delta, 180.0 - delta)
    return float((delta <= tol).mean())


def _shape(mask: np.ndarray) -> dict:
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        raise AnalysisError("empty silhouette")
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    bw, bh = max(x1 - x0 + 1, 1), max(y1 - y0 + 1, 1)
    fill = float(mask.sum()) / (bw * bh)
    rows = []
    for f in (0.0, 0.35, 0.72):
        band = mask[y0 + int(bh * f): max(y0 + int(bh * (f + 0.14)), y0 + int(bh * f) + 2)]
        rows.append(float(band.sum()))
    neck = rows[0] / max(max(rows), 1.0)
    return {"bbox": [x0, y0, x1, y1], "fill_ratio": round(fill, 4),
            "aspect": round(bh / bw, 3), "neck_ratio": round(neck, 3),
            "mask_area_px": int(mask.sum()), "bbox_wh": [bw, bh]}


# ---------------------------------------------------------------------------
# decision model
# ---------------------------------------------------------------------------
def _softmax(scores: dict, temp: float = 1.5) -> dict:
    vals = np.array([scores[m] / temp for m in MATERIAL_ORDER], dtype=np.float64)
    vals = np.exp(vals - vals.max())
    vals /= vals.sum()
    return {m: float(round(p, 4)) for m, p in zip(MATERIAL_ORDER, vals)}


def _classify(f: dict) -> tuple[dict, dict]:
    """Score each resin class from measured cues, then softmax.

    The cues are deliberately physical rather than statistical: how see-through
    the item is, how glossy it is, how neutral its body colour is, whether the
    print sits on one coherent body or the frame holds several unrelated resins.
    """
    trans = f["transparency"]
    spec = f["specular"]
    sat, val = f["mean_sat"], f["mean_val"]
    hue, share = f["dominant_hue"], f["dominant_hue_share"]
    foreign, clusters = f["foreign_ratio"], f["foreign_clusters"]
    edge, neck, aspect = f["edge_density"], f["neck_ratio"], f["aspect"]
    body = f["body_share"]
    warm = 1.0 if 6 <= hue <= 42 else 0.0
    blue = 1.0 if 84 <= hue <= 140 else 0.0
    red = 1.0 if (hue <= 7 or hue >= 170) else 0.0
    multi = 1.0 - share
    desat = 1.0 - min(sat / 140.0, 1.0)
    matte = 1.0 - min(spec / 0.05, 1.0)
    gloss = min(spec / 0.05, 1.8)

    scores = {}
    scores["PET"] = (
        3.6 * min(trans / 0.30, 1.5)
        + 1.0 * gloss
        + 0.8 * min(max(aspect - 1.2, 0.0) / 0.8, 1.2)
        + 0.6 * desat
        + 0.4 * min(val / 245.0, 1.02)
        + 0.4 * (1.0 - warm)
        - 0.9 * min(foreign / 0.25, 1.5)
    )
    scores["HDPE"] = (
        2.2 * (1.0 - min(trans / 0.18, 1.0))
        + 1.2 * matte
        + 1.0 * desat
        + 0.8 * min(val / 240.0, 1.02)
        + 0.4 * (1.3 - min(abs(aspect - 1.6), 1.3))
        + 0.3 * (1.0 - warm)
        - 1.0 * min(edge / 0.05, 1.0)
        - 0.5 * min(foreign / 0.25, 1.5)
    )
    scores["ALUMINUM_CAN"] = (
        3.0 * gloss * (0.35 + 0.65 * desat)
        + 1.4 * min(edge / 0.06, 1.5)
        + 0.5 * (1.0 - min(trans / 0.20, 1.0))
        + 0.7 * red * min(foreign / 0.10, 1.2)
        - 1.2 * multi
        - 0.9 * warm
        - 0.6 * min(foreign / 0.30, 1.5)
    )
    scores["PAPER_CARTON"] = (
        2.8 * warm
        + 0.9 * matte
        + 0.6 * (1.0 - min(trans / 0.12, 1.0))
        + 0.6 * (1.0 - min(abs(val - 200.0) / 95.0, 1.0))
        + 0.5 * (1.3 - min(abs(aspect - 1.4), 1.3))
        + 0.4 * min(foreign / 0.15, 1.2)
        - 0.5 * blue
        - 0.9 * multi
    )
    scores["MIXED"] = (
        2.6 * min(multi / 0.35, 1.8)
        + 1.6 * min(foreign / 0.25, 1.6)
        + 0.9 * min(clusters / 2.5, 1.6)
        + 1.4 * min((1.0 - body) / 0.55, 1.4)
        + 0.6 * (1.0 - f["neutral_ratio"])
        - 1.2 * min(trans / 0.30, 1.5)
        - 0.8 * warm * matte
    )
    if f["neutral_ratio"] > 0.85 and spec < 0.02 and trans < 0.06:
        scores["HDPE"] += 0.35
    return _softmax(scores), scores


def _risk(f: dict, material: str) -> tuple[float, str, list]:
    label = min(f["label_ratio"] / 0.22, 1.0)
    resid = min(f["residue_ratio"] / 0.10, 1.0)
    multi = min((1.0 - f["hue_strength"]) / 0.55, 1.0)
    clusters = min(max(f["cluster_count"] - 1, 0) / 3.0, 1.0)
    wet = min(f["specular"] / 0.08, 1.0)
    raw = 0.30 * label + 0.32 * resid + 0.14 * multi + 0.12 * clusters + 0.12 * wet
    score = 100.0 * raw
    if material == "MIXED":
        score += 12.0
    elif material == "PAPER_CARTON":
        # printed ink is normal on fibre packaging and repulpers accept it, so
        # print coverage weighs less for cartons than label glue/print does for resin
        score *= VISION["paper_print_tolerance"]
    if f["transparency"] > 0.20:
        score -= 6.0
    score = float(np.clip(score, 0.0, 100.0))
    band = "low" if score < 25 else "moderate" if score < 55 else "high" if score < 80 else "severe"
    return round(score, 1), band, [label, resid, multi, clusters, wet]


def _actions_for(material: str, risk: float, f: dict) -> list:
    out = []
    if risk >= 82 or material == "MIXED":
        out.append(ACTIONS["landfill"])
    if risk >= 28 or f["residue_ratio"] > 0.02:
        out.append(ACTIONS["rinse"])
    if f["label_ratio"] > 0.025:
        out.append(ACTIONS["remove_label"])
    if material in ("PET", "HDPE", "ALUMINUM_CAN") and f["fill_ratio"] < 0.62:
        out.append(ACTIONS["flatten"])
    if material == "MIXED":
        out.append(ACTIONS["separate"])
    if not out:
        out.append(ACTIONS["accept"])
    return out


def _co2e(material: str, weight_kg: float, risk: float) -> tuple[float, float]:
    factor = MATERIALS[material]["co2e_kg_per_kg"]
    recoverable = max(0.0, 1.0 - (risk / 100.0) ** 1.15)
    if material == "MIXED":
        recoverable *= 0.35
    return round(weight_kg * factor * recoverable * 1000.0, 1), round(weight_kg, 4)


# ---------------------------------------------------------------------------
# visualisations
# ---------------------------------------------------------------------------
def _hex_to_rgb(hex_colour: str) -> tuple:
    return tuple(int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))


LABEL_RGB = (255, 92, 92)
RESIDUE_RGB = (255, 170, 46)


def _overlay(rgb: np.ndarray, mask: np.ndarray, labels: np.ndarray,
             residue: np.ndarray, material: str) -> str:
    base = (rgb.astype(np.float32) * 0.72 + np.array([10, 15, 22], np.float32) * 0.28).astype(np.uint8)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    body_rgb = _hex_to_rgb(MATERIALS[material]["color"])
    cv2.drawContours(base, contours, -1, body_rgb, 3, cv2.LINE_AA)

    out = base.copy()
    for reg, colour in ((labels, LABEL_RGB), (residue, RESIDUE_RGB)):
        if not reg.any():
            continue
        lay = out.copy()
        lay[reg > 0] = colour
        blended = cv2.addWeighted(lay, 0.55, out, 0.45, 0)
        out[reg > 0] = blended[reg > 0]
        edge, _ = cv2.findContours(reg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(out, edge, -1, colour, 2, cv2.LINE_AA)

    cv2.rectangle(out, (12, 12), (250, 78), (16, 20, 28), -1)
    cv2.rectangle(out, (26, 24), (46, 38), LABEL_RGB, -1)
    cv2.putText(out, "sleeve / print", (54, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                (235, 240, 250), 1, cv2.LINE_AA)
    cv2.rectangle(out, (26, 50), (46, 64), RESIDUE_RGB, -1)
    cv2.putText(out, "residue / soil", (54, 62), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                (235, 240, 250), 1, cv2.LINE_AA)
    ok, buf = cv2.imencode(".png", cv2.cvtColor(out, cv2.COLOR_RGB2BGR),
                           [int(cv2.IMWRITE_PNG_COMPRESSION), 6])
    if not ok:  # pragma: no cover
        raise AnalysisError("failed to encode overlay")
    return base64.b64encode(buf.tobytes()).decode()


def _thumb(rgb: np.ndarray, mask: np.ndarray) -> str:
    ys, xs = np.nonzero(mask)
    pad = 14
    crop = rgb[max(0, ys.min() - pad): ys.max() + pad, max(0, xs.min() - pad): xs.max() + pad]
    img = Image.fromarray(crop)
    img.thumbnail((260, 260), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


# ---------------------------------------------------------------------------
# public entry point
# ---------------------------------------------------------------------------
def analyse(image_bytes: bytes, weight_kg: float | None = None) -> Analysis:
    rgba = _load(image_bytes)
    rgb = rgba[..., :3]
    mask, transparency = _silhouette(rgba)
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    sel = mask > 0
    if int(sel.sum()) < 400:
        raise AnalysisError("object too small to analyse")

    mean_sat = float(s[sel].mean())
    mean_val = float(v[sel].mean())
    dom_hue, hue_strength = _circular_hue(h[sel], s[sel])
    hue_spread = float(np.percentile(h[sel], 90)) - float(np.percentile(h[sel], 10))
    hist = np.histogram(h[sel], bins=12, range=(0, 180))[0].astype(np.float64)
    hist /= max(hist.sum(), 1.0)
    hue_entropy = float(-(hist[hist > 0] * np.log2(hist[hist > 0])).sum())
    neutral = float((s[sel] <= 45).mean())
    dom_share = _hue_share(h[sel], s[sel], dom_hue)

    spec_mask = _specular(v, s, mask)
    specular = float(spec_mask.sum()) / max(int(sel.sum()), 1)
    labels, residue, foreign, cluster_summary = _foreign_regions(rgb, mask, spec_mask)
    label_ratio = float(labels.sum()) / max(int(sel.sum()), 1)
    residue_ratio = float(residue.sum()) / max(int(sel.sum()), 1)
    foreign_ratio = float(foreign.sum()) / max(int(sel.sum()), 1)

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, *VISION["edge_canny"])
    edge_density = float((edges[sel] > 0).mean())
    shape = _shape(mask)

    features = {
        "transparency": round(transparency, 4),
        "specular": round(specular, 4),
        "mean_sat": round(mean_sat, 2),
        "mean_val": round(mean_val, 2),
        "dominant_hue": round(dom_hue, 1),
        "hue_strength": round(hue_strength, 4),
        "hue_spread": round(hue_spread, 1),
        "hue_entropy": round(hue_entropy, 3),
        "neutral_ratio": round(neutral, 4),
        "dominant_hue_share": round(dom_share, 4),
        "edge_density": round(edge_density, 4),
        "label_ratio": round(label_ratio, 4),
        "residue_ratio": round(residue_ratio, 4),
        "foreign_ratio": round(foreign_ratio, 4),
        "cluster_count": len(cluster_summary["clusters"]),
        "foreign_clusters": cluster_summary["foreign_clusters"],
        "body_share": cluster_summary.get("body_share", 1.0),
        **shape,
    }

    probs, raw_scores = _classify(features)
    material = max(probs, key=probs.get)
    confidence = float(probs[material])
    risk, band, parts = _risk(features, material)
    actions = _actions_for(material, risk, features)
    if weight_kg is None:
        weight_kg = MATERIALS[material]["typical_item_kg"]
    co2e_g, weight_kg = _co2e(material, float(weight_kg), risk)

    notes = []
    if confidence < 0.45:
        notes.append("Low confidence: resin signature is ambiguous - operator confirmation advised.")
    if transparency > 0.2:
        notes.append("See-through body detected: consistent with clear PET.")
    if residue_ratio > 0.03:
        notes.append("Residue covers more than 3% of the item - food soil is the main bale killer.")
    if label_ratio > 0.08:
        notes.append("Large sleeve/label area: remove before baling to protect the wash lot.")

    return Analysis(
        material=material,
        confidence=round(confidence, 4),
        probabilities=probs,
        contamination_pct=risk,
        risk_band=band,
        actions=actions,
        co2e_saved_g=co2e_g,
        weight_kg=weight_kg,
        features=features,
        regions={
            "label_px": int(labels.sum()),
            "residue_px": int(residue.sum()),
            "foreign_px": int(foreign.sum()),
            "foreign_clusters": cluster_summary["foreign_clusters"],
            "bbox": shape["bbox"],
            "risk_parts": {
                "label": round(parts[0], 3),
                "residue": round(parts[1], 3),
                "hue_mixture": round(parts[2], 3),
                "foreign_clusters": round(parts[3], 3),
                "surface_gloss": round(parts[4], 3),
            },
            "clusters": cluster_summary["clusters"],
            "body_lab": cluster_summary["body_lab"],
            "scores": {k: round(float(x), 3) for k, x in raw_scores.items()},
        },
        overlay_png_b64=_overlay(rgb, mask, labels, residue, material),
        thumb_png_b64=_thumb(rgb, mask),
        width=int(rgba.shape[1]),
        height=int(rgba.shape[0]),
        notes=notes,
    )


if __name__ == "__main__":  # pragma: no cover - manual inspection
    import json
    import sys

    for path in sys.argv[1:]:
        with open(path, "rb") as fh:
            res = analyse(fh.read())
        print(path, res.material, res.confidence, res.contamination_pct, res.risk_band)
        print(json.dumps(res.features, indent=1))

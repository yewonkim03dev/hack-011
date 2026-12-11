"""Procedural sample library.

The demo ships with six recyclable items rendered from code, so a judge can clone
the repo, run ``python app.py`` and exercise the whole pipeline without hunting
for photos.  Every sample is drawn as an RGBA image: the alpha channel carries
real transparency (a PET bottle is genuinely see-through), which is exactly the
signal the analyser measures.
"""

from __future__ import annotations

import math
import os

from PIL import Image, ImageDraw, ImageFilter

from .config import SAMPLE_DIR

SCALE = 3  # supersample factor, downsampled with LANCZOS at the end
W, H = 640, 640

# name, filename, material, note, expected risk band
SAMPLES = [
    ("pet_bottle_clean", "Bottle, rinsed, label removed", "PET", "clean", (0, 20)),
    ("pet_bottle_labeled", "Bottle, sleeve + residue", "PET", "contaminated", (45, 96)),
    ("hdpe_jug", "Milk jug, printed label", "HDPE", "clean", (0, 50)),
    ("aluminum_can", "Aluminium can, printed", "ALUMINUM_CAN", "clean", (0, 50)),
    ("paper_carton", "Beverage carton, flattened", "PAPER_CARTON", "clean", (0, 30)),
    ("mixed_contaminated", "Mixed pile, food residue", "MIXED", "contaminated", (58, 100)),
]


def _canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    """A neutral studio backdrop so that object/background separation is measurable."""
    img = Image.new("RGBA", (W * SCALE, H * SCALE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    for y in range(H * SCALE):
        t = y / (H * SCALE)
        shade = int(206 + 26 * t)
        draw.line([(0, y), (W * SCALE, y)], fill=(shade, shade + 3, shade + 7, 255))
    return img, draw


def _s(x: float) -> int:
    return int(round(x * SCALE))


def _shadow(img: Image.Image, box, blur: int = 26, alpha: int = 26) -> None:
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.ellipse(box, fill=(60, 70, 80, alpha))
    layer = layer.filter(ImageFilter.GaussianBlur(blur))
    img.alpha_composite(layer)


def _bottle(img: Image.Image, body_fill, body_alpha: int, label: bool, residue: bool,
            cap_color=(40, 120, 190, 255)) -> None:
    d = ImageDraw.Draw(img)
    # silhouette: body + shoulder + neck
    d.rounded_rectangle([_s(238), _s(214), _s(402), _s(548)], radius=_s(26),
                        fill=body_fill + (body_alpha,))
    shoulder = [(_s(238), _s(226)), (_s(268), _s(170)), (_s(372), _s(170)), (_s(402), _s(226))]
    d.polygon(shoulder, fill=body_fill + (body_alpha,))
    neck = [_s(292), _s(120), _s(348), _s(176)]
    d.rectangle(neck, fill=body_fill + (body_alpha,))
    d.rounded_rectangle([_s(286), _s(96), _s(354), _s(128)], radius=_s(8), fill=cap_color)
    # ribs: slightly stronger alpha so the bottle edges read as plastic
    for y in (300, 340, 380, 420, 460):
        d.line([(_s(240), _s(y)), (_s(400), _s(y))], fill=body_fill + (min(255, body_alpha + 55),), width=_s(3))
    # specular highlight strip
    d.rounded_rectangle([_s(256), _s(240), _s(276), _s(520)], radius=_s(10),
                        fill=(255, 255, 255, 210))
    d.line([(_s(392), _s(230)), (_s(392), _s(536))], fill=(255, 255, 255, 150), width=_s(4))
    if label:
        d.rectangle([_s(238), _s(352), _s(402), _s(452)], fill=(228, 78, 92, 255))
        d.rectangle([_s(238), _s(352), _s(402), _s(366)], fill=(250, 250, 250, 255))
        for i in range(5):
            d.rectangle([_s(252 + i * 30), _s(384), _s(252 + i * 30 + 20), _s(394)],
                        fill=(250, 250, 250, 235))
        d.text((_s(250), _s(410)), "SPARKLING", fill=(255, 255, 255, 255))
    if residue:
        d.ellipse([_s(300), _s(470), _s(372), _s(534)], fill=(88, 64, 38, 255))
        d.ellipse([_s(310), _s(478), _s(338), _s(500)], fill=(146, 108, 58, 255))
        d.ellipse([_s(262), _s(500), _s(296), _s(528)], fill=(104, 76, 44, 255))


def _jug(img: Image.Image) -> None:
    d = ImageDraw.Draw(img)
    body = [(_s(214), _s(248)), (_s(420), _s(248)), (_s(430), _s(560)), (_s(204), _s(560))]
    d.polygon(body, fill=(246, 247, 243, 255))
    d.rectangle([(_s(272), _s(150)), (_s(360), _s(252))], fill=(246, 247, 243, 255))
    d.rounded_rectangle([_s(264), _s(126), _s(368), _s(160)], radius=_s(8), fill=(228, 230, 226, 255))
    # handle
    d.arc([_s(360), _s(200), _s(470), _s(330)], start=250, end=110, fill=(238, 240, 236, 255), width=_s(22))
    d.line([(_s(228), _s(300)), (_s(228), _s(540))], fill=(255, 255, 255, 200), width=_s(8))
    d.rectangle([_s(210), _s(430), _s(430), _s(486)], fill=(70, 120, 90, 255))
    d.text((_s(232), _s(448)), "MILK 2L", fill=(255, 255, 255, 255))
    for i in range(6):
        d.ellipse([_s(230 + i * 26), _s(510), _s(244 + i * 26), _s(524)], fill=(232, 234, 230, 255))


def _can(img: Image.Image) -> None:
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([_s(246), _s(184), _s(396), _s(540)], radius=_s(30), fill=(196, 200, 206, 255))
    for i in range(10):
        y = 200 + i * 34
        shade = 150 + (i % 2) * 70
        d.line([(_s(250), _s(y)), (_s(392), _s(y))], fill=(shade, shade + 4, shade + 10, 255), width=_s(2))
    d.rectangle([_s(246), _s(300), _s(396), _s(390)], fill=(196, 40, 46, 255))
    d.text((_s(262), _s(330)), "COLA 330ml", fill=(255, 255, 255, 255))
    # strong metallic specular band
    d.rounded_rectangle([_s(262), _s(190), _s(286), _s(534)], radius=_s(12), fill=(255, 255, 255, 235))
    d.rounded_rectangle([_s(300), _s(190), _s(312), _s(534)], radius=_s(6), fill=(255, 255, 255, 150))
    d.ellipse([_s(246), _s(172), _s(396), _s(200)], fill=(214, 218, 224, 255))
    d.ellipse([_s(246), _s(524), _s(396), _s(552)], fill=(178, 182, 188, 255))
    # dent: crushed can
    d.chord([_s(300), _s(430), _s(400), _s(520)], start=200, end=340, fill=(170, 174, 180, 255))


def _carton(img: Image.Image) -> None:
    d = ImageDraw.Draw(img)
    d.polygon([(_s(196), _s(238)), (_s(404), _s(210)), (_s(430), _s(520)), (_s(214), _s(556))],
              fill=(226, 205, 168, 255))
    d.polygon([(_s(196), _s(238)), (_s(240), _s(300)), (_s(430), _s(258)), (_s(404), _s(210))],
              fill=(238, 222, 190, 255))
    d.polygon([(_s(240), _s(300)), (_s(240), _s(320)), (_s(214), _s(556)), (_s(196), _s(238))],
              fill=(208, 186, 148, 255))
    d.rectangle([_s(252), _s(330), _s(404), _s(430)], fill=(120, 84, 52, 255))
    d.text((_s(268), _s(360)), "OAT DRINK", fill=(244, 236, 220, 255))
    d.line([(_s(252), _s(430)), (_s(404), _s(404))], fill=(160, 132, 96, 255), width=_s(3))
    d.line([(_s(256), _s(470)), (_s(410), _s(444))], fill=(160, 132, 96, 255), width=_s(3))
    d.polygon([(_s(320), _s(250)), (_s(360), _s(244)), (_s(364), _s(280)), (_s(322), _s(286))],
              fill=(190, 166, 128, 255))


def _mixed(img: Image.Image) -> None:
    d = ImageDraw.Draw(img)
    # crumpled film
    d.polygon([(_s(160), _s(300)), (_s(300), _s(240)), (_s(430), _s(300)), (_s(470), _s(470)),
               (_s(320), _s(540)), (_s(180), _s(470))], fill=(226, 228, 224, 255))
    # coffee cup with sleeve
    d.polygon([(_s(250), _s(200)), (_s(360), _s(200)), (_s(342), _s(400)), (_s(268), _s(400))],
              fill=(248, 248, 246, 255))
    d.polygon([(_s(246), _s(186)), (_s(364), _s(186)), (_s(356), _s(214)), (_s(254), _s(214))],
              fill=(70, 58, 48, 255))
    d.rectangle([_s(258), _s(268), _s(352), _s(340)], fill=(150, 104, 62, 255))
    # greasy residue + food scraps
    d.ellipse([_s(300), _s(430), _s(400), _s(500)], fill=(112, 78, 42, 255))
    d.ellipse([_s(206), _s(392), _s(282), _s(462)], fill=(92, 64, 36, 255))
    d.ellipse([_s(360), _s(430), _s(440), _s(486)], fill=(196, 150, 60, 255))
    d.ellipse([_s(168), _s(320), (_s(214)), _s(370)], fill=(60, 110, 74, 255))
    # foil scrap, red label scrap, blue cap
    d.polygon([(_s(400), _s(250)), (_s(452), _s(268)), (_s(440), _s(320)), (_s(392), _s(306))],
              fill=(206, 210, 216, 255))
    d.polygon([(_s(190), _s(240)), (_s(238), _s(252)), (_s(226), _s(296)), (_s(182), _s(284))],
              fill=(198, 52, 60, 255))
    d.ellipse([_s(236), _s(132), _s(272), _s(168)], fill=(48, 104, 176, 255))


_DRAWERS = {
    "pet_bottle_clean": lambda img: _bottle(img, (228, 240, 248), 70, False, False),
    "pet_bottle_labeled": lambda img: _bottle(img, (228, 240, 248), 70, True, True),
    "hdpe_jug": _jug,
    "aluminum_can": _can,
    "paper_carton": _carton,
    "mixed_contaminated": _mixed,
}


def build_sample(name: str) -> Image.Image:
    img, _ = _canvas()
    _shadow(img, [_s(170), _s(520), _s(470), _s(600)])
    _DRAWERS[name](img)
    return img.resize((W, H), Image.LANCZOS)


def ensure_samples(force: bool = False) -> list[dict]:
    """Create the sample library on disk and return its metadata."""
    os.makedirs(SAMPLE_DIR, exist_ok=True)
    out = []
    for name, note, material, tag, band in SAMPLES:
        path = os.path.join(SAMPLE_DIR, f"{name}.png")
        if force or not os.path.exists(path):
            build_sample(name).save(path)
        out.append({
            "id": name,
            "file": path,
            "url": f"/api/samples/{name}.png",
            "note": note,
            "material": material,
            "tag": tag,
            "expected_risk": list(band),
        })
    return out


if __name__ == "__main__":  # pragma: no cover - manual regeneration
    for meta in ensure_samples(force=True):
        print(meta["id"], meta["file"])

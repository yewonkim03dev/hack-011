"""Vision pipeline tests: real PNG bytes in, material + risk out."""

import os
import unittest

from cycleroute import vision
from cycleroute.samples import SAMPLES, ensure_samples
from cycleroute.vision import AnalysisError, analyse


class VisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.samples = {s["id"]: s for s in ensure_samples()}
        cls.payloads = {}
        for sid, meta in cls.samples.items():
            with open(meta["file"], "rb") as fh:
                cls.payloads[sid] = fh.read()

    def test_every_sample_is_classified_as_designed(self):
        for sid, meta in self.samples.items():
            with self.subTest(sample=sid):
                res = analyse(self.payloads[sid])
                self.assertEqual(res.material, meta["material"],
                                 f"{sid} misread as {res.material} {res.probabilities}")
                self.assertGreater(res.confidence, 0.30)
                self.assertAlmostEqual(sum(res.probabilities.values()), 1.0, places=3)

    def test_contamination_risk_lands_in_expected_band(self):
        for sid, meta in self.samples.items():
            with self.subTest(sample=sid):
                lo, hi = meta["expected_risk"]
                risk = analyse(self.payloads[sid]).contamination_pct
                self.assertGreaterEqual(risk, lo)
                self.assertLessEqual(risk, hi)

    def test_labeled_bottle_risks_more_than_clean_bottle(self):
        clean = analyse(self.payloads["pet_bottle_clean"])
        dirty = analyse(self.payloads["pet_bottle_labeled"])
        self.assertEqual(clean.material, dirty.material)
        self.assertGreater(dirty.contamination_pct, clean.contamination_pct + 25)
        self.assertGreater(dirty.features["label_ratio"], clean.features["label_ratio"])

    def test_clean_pet_is_recognised_by_transparency(self):
        res = analyse(self.payloads["pet_bottle_clean"])
        self.assertGreater(res.features["transparency"], 0.3)
        self.assertLess(res.features["transparency"], 1.0)
        # an opaque jug must not be described as see-through
        jug = analyse(self.payloads["hdpe_jug"])
        self.assertLess(jug.features["transparency"], 0.1)

    def test_actions_follow_material_and_risk(self):
        mixed = analyse(self.payloads["mixed_contaminated"])
        codes = [a["code"] for a in mixed.actions]
        self.assertIn("landfill", codes)
        clean = analyse(self.payloads["pet_bottle_clean"])
        self.assertNotIn("landfill", [a["code"] for a in clean.actions])

    def test_co2e_scales_with_material_factor(self):
        can = analyse(self.payloads["aluminum_can"])
        pet = analyse(self.payloads["pet_bottle_clean"])
        per_kg_can = can.co2e_saved_g / can.weight_kg
        per_kg_pet = pet.co2e_saved_g / pet.weight_kg
        self.assertGreater(per_kg_can, per_kg_pet)  # aluminium avoids far more per kg
        self.assertGreater(can.co2e_saved_g, 0)

    def test_custom_weight_is_respected(self):
        light = analyse(self.payloads["hdpe_jug"], weight_kg=0.05)
        heavy = analyse(self.payloads["hdpe_jug"], weight_kg=0.20)
        self.assertAlmostEqual(heavy.co2e_saved_g / light.co2e_saved_g, 4.0, places=1)

    def test_overlay_and_thumb_are_png(self):
        res = analyse(self.payloads["aluminum_can"])
        import base64
        self.assertTrue(base64.b64decode(res.overlay_png_b64).startswith(b"\x89PNG"))
        self.assertTrue(base64.b64decode(res.thumb_png_b64).startswith(b"\x89PNG"))

    def test_jpeg_without_alpha_still_returns_an_analysis(self):
        """JPEG drops the alpha channel, so exact transparency is unavailable.

        The pipeline must still return a usable verdict from colour, gloss and
        residue cues rather than failing - and it must not claim see-through.
        """
        from PIL import Image
        import io

        img = Image.open(io.BytesIO(self.payloads["pet_bottle_labeled"])).convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=88)
        res = analyse(buf.getvalue())
        self.assertIn(res.material, {"PET", "ALUMINUM_CAN", "HDPE"})
        self.assertLess(res.features["transparency"], 0.2)
        self.assertGreater(res.contamination_pct, 20)
        self.assertTrue(res.overlay_png_b64)

    def test_garbage_bytes_are_rejected(self):
        with self.assertRaises(AnalysisError):
            analyse(b"not an image at all")

    def test_blank_image_is_rejected(self):
        from PIL import Image
        import io

        buf = io.BytesIO()
        Image.new("RGB", (300, 300), (255, 255, 255)).save(buf, format="PNG")
        with self.assertRaises(AnalysisError):
            analyse(buf.getvalue())

    def test_features_are_finite(self):
        res = analyse(self.payloads["mixed_contaminated"])
        for key, value in res.features.items():
            if isinstance(value, float):
                self.assertTrue(0 <= value < 1e6, f"{key}={value}")
        self.assertGreater(res.features["foreign_clusters"], 0)


if __name__ == "__main__":
    unittest.main()

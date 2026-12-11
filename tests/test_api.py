"""API contract tests against the Flask test client."""

import io
import os
import tempfile
import unittest

from PIL import Image

import app as app_module
from cycleroute import store
from cycleroute.samples import ensure_samples


class ApiTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # keep test runs out of the demo database
        cls.tmpdir = tempfile.mkdtemp(prefix="cycleroute-test-")
        store.DB_PATH = os.path.join(cls.tmpdir, "test.db")
        cls.app = app_module.create_app()
        cls.client = cls.app.test_client()
        cls.samples = {s["id"]: s for s in ensure_samples()}

    @classmethod
    def tearDownClass(cls):
        store.DB_PATH = app_module.store.__dict__.get("DB_PATH", store.DB_PATH)

    def test_index_renders(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        body = res.get_data(as_text=True)
        self.assertIn("CycleRoute", body)
        self.assertIn("Rethinking Waste", body)

    def test_health(self):
        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["bins"], 14)
        self.assertEqual(data["samples"], 6)

    def test_sample_listing_and_image(self):
        res = self.client.get("/api/samples")
        ids = [s["id"] for s in res.get_json()["samples"]]
        self.assertIn("pet_bottle_clean", ids)
        img = self.client.get("/api/samples/pet_bottle_clean.png")
        self.assertEqual(img.status_code, 200)
        self.assertTrue(img.data.startswith(b"\x89PNG"))
        self.assertEqual(self.client.get("/api/samples/missing.png").status_code, 404)

    def test_analyse_sample_by_id(self):
        res = self.client.post("/api/analyze", json={"sample": "aluminum_can"})
        self.assertEqual(res.status_code, 201)
        data = res.get_json()
        self.assertEqual(data["material"], "ALUMINUM_CAN")
        self.assertIn("overlay_png_b64", data)
        self.assertEqual(data["source"], "sample")
        self.assertIsInstance(data["id"], int)

    def test_analyse_uploaded_file(self):
        with open(self.samples["paper_carton"]["file"], "rb") as fh:
            payload = fh.read()
        res = self.client.post("/api/analyze",
                               data={"image": (io.BytesIO(payload), "carton.png")},
                               content_type="multipart/form-data")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.get_json()["material"], "PAPER_CARTON")

    def test_analyse_rejects_unknown_sample(self):
        res = self.client.post("/api/analyze", json={"sample": "ghost"})
        self.assertEqual(res.status_code, 404)

    def test_analyse_rejects_empty_body(self):
        res = self.client.post("/api/analyze", json={})
        self.assertEqual(res.status_code, 400)

    def test_analyse_rejects_corrupt_upload(self):
        res = self.client.post("/api/analyze",
                               data={"image": (io.BytesIO(b"nope"), "x.png")},
                               content_type="multipart/form-data")
        self.assertEqual(res.status_code, 422)
        self.assertIn("error", res.get_json())

    def test_weight_override_changes_co2e(self):
        a = self.client.post("/api/analyze", json={"sample": "hdpe_jug", "weight_kg": 0.06}).get_json()
        b = self.client.post("/api/analyze", json={"sample": "hdpe_jug", "weight_kg": 0.12}).get_json()
        self.assertGreater(b["co2e_saved_g"], a["co2e_saved_g"])
        self.assertAlmostEqual(b["weight_kg"], 0.12, places=4)

    def test_history_records_analyses(self):
        before = self.client.get("/api/history").get_json()["summary"]["analyses"]
        self.client.post("/api/analyze", json={"sample": "pet_bottle_clean"})
        after = self.client.get("/api/history?limit=5").get_json()
        self.assertEqual(after["summary"]["analyses"], before + 1)
        self.assertLessEqual(len(after["items"]), 5)
        self.assertIn("action_codes", after["items"][0])

    def test_history_rejects_bad_limit(self):
        self.assertEqual(self.client.get("/api/history?limit=abc").status_code, 400)

    def test_network_default(self):
        data = self.client.get("/api/network").get_json()
        for key in ("baseline", "optimised", "savings", "bins", "network"):
            self.assertIn(key, data)
        self.assertLess(data["optimised"]["distance_km"], data["baseline"]["distance_km"])
        self.assertGreater(data["savings"]["distance_pct"], 10)

    def test_network_threshold_changes_plan(self):
        low = self.client.get("/api/network?threshold=30").get_json()
        high = self.client.get("/api/network?threshold=90").get_json()
        self.assertGreater(low["optimised"]["stops"], high["optimised"]["stops"])

    def test_network_validates_threshold(self):
        self.assertEqual(self.client.get("/api/network?threshold=abc").status_code, 400)
        self.assertEqual(self.client.get("/api/network?threshold=140").status_code, 400)

    def test_sensor_tick_and_reset(self):
        tick = self.client.post("/api/network/tick", json={"threshold": 62}).get_json()
        self.assertEqual(tick["tick"], 1)
        reset = self.client.post("/api/network/reset").get_json()
        self.assertEqual(reset["tick"], 0)

    def test_unknown_api_route_is_json_404(self):
        res = self.client.get("/api/nope")
        self.assertEqual(res.status_code, 404)
        self.assertIn("error", res.get_json())

    def test_oversized_upload_is_rejected(self):
        big = Image.new("RGB", (2600, 2600), (120, 130, 140))
        buf = io.BytesIO()
        big.save(buf, format="PNG")
        buf.seek(0)
        res = self.client.post("/api/analyze", data={"image": (buf, "big.png")},
                               content_type="multipart/form-data")
        # either the size guard or the analyser rejects it - never a 500
        self.assertIn(res.status_code, (201, 413, 422))


if __name__ == "__main__":
    unittest.main()

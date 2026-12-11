"""Route optimiser tests: the optimised tour must beat the fixed tour, always."""

import unittest

from cycleroute.config import BINS, LOGISTICS
from cycleroute.optimizer import Scenario, build_road_graph


class OptimizerTests(unittest.TestCase):
    def setUp(self):
        self.sc = Scenario()

    def test_road_graph_is_connected_and_metric(self):
        g = build_road_graph()
        self.assertTrue(__import__("networkx").is_connected(g))
        self.assertEqual(g.number_of_nodes(), LOGISTICS["grid_rows"] * LOGISTICS["grid_cols"])
        # every edge weight matches its geometric length
        for a, b, d in g.edges(data=True):
            (x1, y1), (x2, y2) = g.nodes[a]["pos"], g.nodes[b]["pos"]
            length = ((x1 - x2) ** 2 + (y1 - y2) ** 2) ** 0.5
            self.assertAlmostEqual(length, d["km"], places=3)

    def test_optimised_route_is_not_longer_than_baseline(self):
        for threshold in (20, 40, 62, 75, 88, 98):
            with self.subTest(threshold=threshold):
                r = self.sc.optimise(fill_threshold=threshold)
                self.assertLessEqual(r["optimised"]["distance_km"],
                                     r["baseline"]["distance_km"] + 1e-6)

    def test_optimised_tour_visits_exactly_the_required_bins(self):
        r = self.sc.optimise(fill_threshold=70)
        expected = {b["id"] for b in BINS if b["fill"] >= 70 or b["alert"]}
        self.assertEqual(set(r["optimised"]["route"]["stops"]), expected)
        # no duplicate stops, depot is not counted as a stop
        self.assertEqual(len(r["optimised"]["route"]["stops"]), len(expected))
        self.assertNotIn("DEPOT", r["optimised"]["route"]["stops"])

    def test_higher_trigger_means_fewer_stops(self):
        counts = [self.sc.optimise(fill_threshold=t)["optimised"]["stops"] for t in (30, 62, 85)]
        self.assertGreaterEqual(counts[0], counts[1])
        self.assertGreaterEqual(counts[1], counts[2])
        self.assertLess(counts[2], counts[0])

    def test_never_returns_an_empty_truck(self):
        r = self.sc.optimise(fill_threshold=100)
        self.assertGreaterEqual(r["optimised"]["stops"], 1)

    def test_baseline_visits_every_bin(self):
        r = self.sc.optimise()
        self.assertEqual(r["baseline"]["stops"], len(BINS))
        self.assertEqual(r["baseline"]["route"]["stops"], [b["id"] for b in BINS])

    def test_skipped_bins_are_exactly_the_rest(self):
        r = self.sc.optimise(fill_threshold=62)
        self.assertEqual(set(r["serviced"]) | set(r["skipped"]), {b["id"] for b in BINS})
        self.assertEqual(set(r["serviced"]) & set(r["skipped"]), set())

    def test_fuel_and_co2_arithmetic(self):
        r = self.sc.optimise()
        kml = r["params"]["km_per_l"]
        co2l = r["params"]["co2_kg_per_l"]
        self.assertAlmostEqual(r["optimised"]["fuel_l"], r["optimised"]["distance_km"] / kml, places=1)
        self.assertAlmostEqual(r["optimised"]["co2_kg"], r["optimised"]["fuel_l"] * co2l, delta=0.5)
        self.assertAlmostEqual(r["savings"]["weekly_co2_kg"], r["savings"]["co2_kg"] * 3, delta=0.3)

    def test_sensor_tick_increases_fill_and_is_deterministic(self):
        before = [b["fill"] for b in self.sc.bins]
        self.sc.sensor_tick()
        after = [b["fill"] for b in self.sc.bins]
        self.assertTrue(all(a >= b for a, b in zip(after, before)))
        self.assertTrue(all(a <= 100 for a in after))
        # a fresh scenario with the same tick count reproduces the same state
        other = Scenario()
        other.sensor_tick()
        self.assertEqual([b["fill"] for b in other.bins], after)

    def test_alerts_drive_service_even_below_fill_trigger(self):
        for b in self.sc.bins:
            b["fill"] = 10
            b["alert"] = False
        self.sc.bins[5]["alert"] = True
        r = self.sc.optimise(fill_threshold=80)
        self.assertIn(self.sc.bins[5]["id"], r["optimised"]["route"]["stops"])

    def test_contaminated_bins_leave_the_bale(self):
        r = self.sc.optimise()
        self.assertGreaterEqual(r["optimised"]["purity_pct"], r["baseline"]["purity_pct"])
        self.assertLessEqual(r["optimised"]["bale_kg"], r["optimised"]["collected_kg"] + 1e-6)

    def test_polyline_is_continuous_and_matches_distance(self):
        r = self.sc.optimise()
        poly = r["optimised"]["route"]["polyline"]
        self.assertGreater(len(poly), 2)
        length = sum(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for a, b in zip(poly, poly[1:]))
        self.assertAlmostEqual(length, r["optimised"]["distance_km"], places=2)

    def test_route_starts_and_ends_at_depot(self):
        r = self.sc.optimise()
        depot = (r["depot"]["x"], r["depot"]["y"])
        poly = r["optimised"]["route"]["polyline"]
        self.assertEqual(tuple(poly[0]), depot)
        self.assertEqual(tuple(poly[-1]), depot)


if __name__ == "__main__":
    unittest.main()

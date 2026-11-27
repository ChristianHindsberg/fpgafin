import unittest

import numpy as np

from src.data.l3_book import FEATURE_NAMES, BookConfig
from src.research.itch_protection import build_protection_day, first_trigger
from src.research.race_replay import (
    dispersion_multipliers,
    draw_latencies,
    mass_before,
    minimum_sufficient_latency,
    orders_in_window,
    p_win_curves,
    pooled_p_win,
    race_cell,
    shuffled_requests,
    subset_orders,
    synthetic_recovery,
)
from tests.itch_fixtures import synthetic_day

CONFIG = BookConfig(open_exclusion_ns=0, close_exclusion_ns=0, decision_spacing_ns=20_000_000)
EDGES = [0, 10_000, 20_000, 40_000, 100_000, 2_000_000]


class PopulationTests(unittest.TestCase):
    def test_mass_and_bounds(self):
        density = [0.0, 0.2, 0.4, 0.2, -0.1]
        mass, total = mass_before(EDGES, density, [0, 10_000, 30_000, 5_000_000])
        np.testing.assert_allclose(mass, [0, 0, 0.4, 0.8])
        self.assertAlmostEqual(total, 0.8)
        curves = p_win_curves(EDGES, density, [0.0, 0.1, 0.1, 0.1, 0.0], [0, 30_000, 100_000])
        np.testing.assert_allclose(curves["upper"], [1.0, 0.6, 0.2])
        np.testing.assert_allclose(curves["upper_conditional"], [1.0, 0.5, 0.0])
        self.assertAlmostEqual(curves["background_survival"], 0.9 ** 3)
        for lo, hi in zip(curves["lower"], curves["upper"]):
            self.assertLessEqual(lo, hi)

    def test_pool_and_dispersion(self):
        entries = [{"edges_ns": EDGES, "excess_density": [0, 0.2, 0.4, 0.2, 0],
                    "baseline_hazard": [0.01] * 5, "triggers": t} for t in (10, 30)]
        pooled = pooled_p_win(entries, latencies=(0, 20_000), bootstrap=20, seed=1)
        self.assertEqual(pooled["triggers"], 40)
        z = dispersion_multipliers(EDGES, [0, 0.2, 0.4, 0.2, 0], draws=9)
        self.assertEqual(len(z), 9)
        self.assertTrue(np.all(np.diff(z) >= 0))
        self.assertEqual(draw_latencies(1000, [1.0, 2.0], 0).tolist(), [1000, 1000])
        self.assertEqual(draw_latencies(1000, [1.0, 4.0], 0.5).tolist(), [1000, 2000])

    def test_msl(self):
        lat = [0, 1, 10, 100, 1000]
        value = minimum_sufficient_latency(lat, [100, 100, 99, 80, 10], 0.05)
        self.assertGreater(value, 10)
        self.assertLess(value, 100)
        self.assertEqual(minimum_sufficient_latency(lat, [100, 90, 80, 70, 60], 0.05), 0.0)
        self.assertEqual(minimum_sufficient_latency(lat, [100] * 5, 0.05), float("inf"))


class SyntheticGateTests(unittest.TestCase):
    def test_injected_competitor_is_recovered(self):
        result = synthetic_recovery()
        self.assertLess(result["max_abs_error"]["upper"], 0.04)
        self.assertLess(result["max_abs_error"]["upper_conditional"], 0.1)
        self.assertLess(abs(result["null_mass_below_200us"]), 0.03)
        self.assertTrue(result["lower_below_upper"])


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = build_protection_day(synthetic_day(seed=17, events=6000),
                                        (0,) * len(FEATURE_NAMES), symbol="SYN", day="t",
                                        config=CONFIG)

    def test_exact_replay_recovers_known_gap_distribution(self):
        data = self.data
        oracle = first_trigger(data, np.ones(data["row_order"].size), 0.0)
        gaps = data["order_first_fill"] - data["row_ts"][np.maximum(oracle, 0)]
        gaps = gaps[(oracle >= 0) & (data["order_first_fill"] >= 0)]
        self.assertGreater(gaps.size, 20)
        # Reference orders post with latency 1 us, so the cell at 1 us must reproduce them:
        # a race is won exactly when the observed first fill is later than trigger + L.
        cell = race_cell(data, {"o": oracle}, latency_ns=1_000, bound=1)["o"]
        self.assertEqual(cell["race"], int((gaps > 0).sum()))
        self.assertEqual(cell["won"], int((gaps > 1_000).sum()))
        optimistic = race_cell(data, {"o": oracle}, latency_ns=1_000, bound=0)["o"]
        self.assertGreaterEqual(optimistic["won"], cell["won"])
        self.assertEqual(cell["triggered"], int((oracle >= 0).sum()))

    def test_win_rate_falls_with_latency(self):
        oracle = first_trigger(self.data, np.ones(self.data["row_order"].size), 0.0)
        wins = [race_cell(self.data, {"o": oracle}, latency_ns=lat, bound=1)["o"]["won"]
                for lat in (1_000, 1_000_000, 100_000_000)]
        self.assertGreaterEqual(wins[0], wins[1])
        self.assertGreaterEqual(wins[1], wins[2])

    def test_shuffled_requests_are_independent_of_fills_and_keep_orders(self):
        trig = first_trigger(self.data, np.ones(self.data["row_order"].size), 0.0)
        kind, times = shuffled_requests(self.data, trig, seed=3)
        self.assertEqual(kind, "times")
        self.assertEqual(int((times >= 0).sum()), int((trig >= 0).sum()))
        fired = times >= 0
        self.assertTrue(np.all(times[fired] >= self.data["order_arrival"][fired]))
        cell = race_cell(self.data, {"p": (kind, times)}, latency_ns=1_000, bound=1)["p"]
        self.assertEqual(cell["triggered"], int(fired.sum()))

    def test_order_subsets_partition_the_day(self):
        data = self.data
        trig = first_trigger(data, np.ones(data["row_order"].size), 0.0)
        ts = data["_replay"].timestamp_ns[data["order_decision"]]
        window = (int(np.quantile(ts, 0.25)), int(np.quantile(ts, 0.75)))
        inside = orders_in_window(data, window)
        self.assertTrue(0 < inside.sum() < inside.size)
        whole = race_cell(data, {"t": trig}, latency_ns=1_000, bound=1)
        parts = [race_cell(subset_orders(data, m), {"t": trig[m]}, latency_ns=1_000, bound=1)
                 for m in (inside, ~inside)]
        for key in ("race", "won", "triggered", "toxic_race", "value"):
            self.assertEqual(sum(p["t"][key] for p in parts), whole["t"][key], key)
        self.assertEqual(sum(p["_keep"]["value"] for p in parts), whole["_keep"]["value"])
        self.assertEqual(sum(p["_keep"]["orders"] for p in parts), whole["_keep"]["orders"])
        sub = subset_orders(data, inside)
        self.assertEqual(sub["order_side"].size, int(inside.sum()))
        self.assertIs(sub["row_ts"], data["row_ts"])
        with self.assertRaises(ValueError):
            subset_orders(data, inside[:-1])


if __name__ == "__main__":
    unittest.main()

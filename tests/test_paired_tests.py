import unittest

import numpy as np

from src.commands import itch_protection
from src.research import paired_tests as pt
from src.research.contract_itch import MAKER_REBATE
from src.research.itch_dataset import POLICY_MARKOUT_INDEX
from src.research.itch_models import (
    per_symbol_day_prediction,
    per_symbol_day_ranking,
    prediction_metrics,
)


def _dataset(symbol, covered, adverse):
    """Two-latency, two-bound dataset whose per-candidate value is known."""
    n = len(covered)
    shape = (n, 2, 2, POLICY_MARKOUT_INDEX + 1)
    cov = np.zeros(shape, dtype=np.int64)
    adv = np.zeros(shape, dtype=np.int64)
    cov[:, :, :, POLICY_MARKOUT_INDEX] = np.asarray(covered)[:, None, None]
    adv[:, :, :, POLICY_MARKOUT_INDEX] = np.asarray(adverse)[:, None, None]
    return {"symbol": symbol, "day": "2025-12-12", "raw_features": np.zeros((n, 1)),
            "latencies_ns": np.array([100, 1000]), "covered": cov, "adverse_half": adv}


class PairedTestsTest(unittest.TestCase):
    def test_known_difference_recovered(self):
        rng = np.random.default_rng(1)
        b = rng.normal(0.0, 1.0, 40)
        a = b + 0.5 + rng.normal(0.0, 0.05, 40)
        r = pt.paired_test(a, b)
        self.assertAlmostEqual(r["mean_diff"], 0.5, delta=0.05)
        self.assertLess(r["ci95_low"], 0.5)
        self.assertGreater(r["ci95_high"], 0.5)
        self.assertGreater(r["ci95_low"], 0.0)
        self.assertLess(r["p_bootstrap"], 0.01)
        self.assertLess(r["p_sign_flip"], 0.01)

    def test_zero_difference_null(self):
        r = pt.paired_test([1.0, 2.0, 3.0, 4.0], [1.0, 2.0, 3.0, 4.0])
        self.assertEqual(r["mean_diff"], 0.0)
        self.assertEqual(r["p_sign_flip"], 1.0)
        self.assertEqual(r["p_bootstrap"], 1.0)
        rng = np.random.default_rng(2)
        noise = rng.normal(0.0, 1.0, 30)
        r = pt.paired_bootstrap(noise - noise.mean())
        self.assertGreater(r["p_bootstrap"], 0.5)

    def test_sign_flip_n4(self):
        r = pt.sign_flip_test([0.3, 0.1, 0.2, 0.5])
        self.assertEqual(r["method"], "exact")
        self.assertEqual(r["p_sign_flip"], 0.125)
        self.assertEqual(r["min_attainable_p"], 0.125)
        self.assertEqual(pt.sign_flip_test([-1, -2, -3, -4])["p_sign_flip"], 0.125)
        self.assertEqual(pt.sign_flip_test([1, 2, 3, -1])["p_sign_flip"], 0.375)

    def test_n4_cannot_reach_005(self):
        r = pt.paired_test([5.0, 6.0, 7.0, 8.0], [0.0, 0.0, 0.0, 0.0])
        self.assertFalse(r["can_reach_p_below_0.05"])
        self.assertGreaterEqual(r["p_sign_flip"], 0.125)

    def test_deterministic(self):
        d = [0.1, -0.2, 0.4, 0.3, 0.05]
        self.assertEqual(pt.paired_bootstrap(d), pt.paired_bootstrap(d))

    def test_length_mismatch(self):
        with self.assertRaises(ValueError):
            pt.paired_test([1, 2], [1])


class PerSymbolDayStorageTest(unittest.TestCase):
    def test_prediction_matches_aggregate_function_on_each_day(self):
        rng = np.random.default_rng(3)
        n = 30
        split = {"filled": rng.random(n) < 0.5, "fill_observed": rng.random(n) < 0.9,
                 "markout": rng.normal(size=n), "markout_observed": rng.random(n) < 0.4,
                 "group": np.repeat([0, 1, 2], 10)}
        fill, markout = rng.random(n), rng.normal(size=n)
        datasets = [{"symbol": s, "day": "d"} for s in ("AAA", "BBB", "CCC")]
        out = per_symbol_day_prediction(datasets, fill, markout, split)
        self.assertEqual(out["keys"], [["AAA", "d"], ["BBB", "d"], ["CCC", "d"]])
        for index in range(3):
            mask = split["group"] == index
            part = {k: v[mask] for k, v in split.items()}
            expected = prediction_metrics(fill[mask], markout[mask], part)
            self.assertEqual(out["brier"][index], expected["brier"])
            self.assertEqual(out["brier_climatology"][index], expected["brier_climatology"])

    def test_ranking_value_and_random_baseline(self):
        a = _dataset("AAA", [2, 0, 2, 0], [1, 0, 3, 0])
        b = _dataset("BBB", [1, 1], [0, 2])
        mask = np.array([True, False, True, False, True, False])
        out = per_symbol_day_ranking([a, b], mask, 1, 1)
        self.assertEqual(out["keys"], [["AAA", "2025-12-12"], ["BBB", "2025-12-12"]])
        self.assertEqual((out["latency_ns"], out["bound"]), (1000, "pessimistic"))
        r = MAKER_REBATE
        # value = 2*rebate*covered - adverse
        day_a = [4 * r - 1, 0, 4 * r - 3, 0]
        day_b = [2 * r - 0, 2 * r - 2]
        self.assertAlmostEqual(out["value"][0], (day_a[0] + day_a[2]) / 4)
        self.assertAlmostEqual(out["value"][1], day_b[0] / 2)
        rate = 3 / 6
        self.assertAlmostEqual(out["random_same_rate"][0], rate * sum(day_a) / 4)
        self.assertAlmostEqual(out["random_same_rate"][1], rate * sum(day_b) / 2)

    def test_protection_aggregate_stores_values_that_average_to_the_mean(self):
        per_day = [{("100", "pessimistic"): {"value": v, "orders": o, "triggered": 1,
                                             "fills": 1}} for v, o in ((10, 5), (6, 2), (9, 3))]
        keys = [["A", "d"], ["B", "d"], ["C", "d"]]
        cell = itch_protection.aggregate_cells(per_day, keys)["100"]["pessimistic"]
        stored = cell["per_symbol_day"]
        self.assertEqual(stored["keys"], keys)
        self.assertEqual(stored["value_per_order"], [2.0, 3.0, 3.0])
        self.assertAlmostEqual(float(np.mean(stored["value_per_order"])),
                               cell["value_per_order_mean"])


class EvaluateOnlyGuardTest(unittest.TestCase):
    def test_accepts_added_lists_and_rejects_any_changed_number(self):
        stored = {"a": {"mean": 0.1, "n": 2}}
        fresh = {"a": {"mean": 0.1, "n": 2, "per_symbol_day": {"keys": [["A", "d"]]}}}
        pt.require_unchanged(fresh, stored, "x")
        fresh["a"]["mean"] = 0.1 + 1e-16 * 2
        with self.assertRaises(RuntimeError):
            pt.require_unchanged(fresh, stored, "x")


if __name__ == "__main__":
    unittest.main()

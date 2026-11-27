import unittest

import numpy as np

from src.commands.itch_curve import interpolate_log_latency
from src.hardware.itch_book_model import capacity_report, hash_a, hash_b
from tests.itch_fixtures import synthetic_day


class CapacityModelTests(unittest.TestCase):
    def test_synthetic_session_fits_and_counts_orders(self):
        events = synthetic_day(seed=2, events=2000)
        report = capacity_report(events, ladder_base=100_000 - 500 * 100)
        self.assertTrue(report["exact_on_chip"])
        self.assertEqual(report["overflows"], 0)
        self.assertGreater(report["orders"], 100)

    def test_tiny_table_overflows_and_window_is_classified(self):
        events = synthetic_day(seed=2, events=2000)
        report = capacity_report(events, ladder_base=100_000 - 500 * 100, sets_bits=1, ways=1)
        self.assertGreater(report["overflows"], 0)
        self.assertFalse(report["exact_on_chip"])
        outside = capacity_report(events, ladder_base=99_800, ladder_bits=1)
        self.assertGreater(outside["outside_window_adds"], 0)
        self.assertGreater(outside["harmful_outside_adds"], 0)

    def test_outside_order_removed_at_a_possible_touch_is_not_exact(self):
        def day(rows):
            names = ("kind", "timestamp_ns", "ref", "new_ref", "side", "shares", "price", "aux")
            return {name: np.array([row[k] for row in rows], dtype=np.int64)
                    for k, name in enumerate(names)}
        base = 100_000
        session = [(ord("S"), 1, 0, 0, 0, 0, 0, ord("Q")), (ord("H"), 2, 0, 0, 0, 0, 0, ord("T"))]
        inside_bid = (ord("A"), 3, 1, 0, 1, 100, base + 500, 0)
        above_bid = (ord("A"), 4, 2, 0, 1, 100, base + 300_000, 0)   # harmful: above the window
        low_ask = (ord("A"), 5, 3, 0, -1, 100, base + 400_000, 0)    # above the window, not harmful
        # Executing the harmful bid during trading: it may be the touch.
        report = capacity_report(day(session + [inside_bid, above_bid,
                                                (ord("E"), 6, 2, 0, 0, 40, 0, 0)]),
                                 ladder_base=base)
        self.assertEqual(report["outside_touch_removals"], 1)
        self.assertFalse(report["exact_on_chip"])
        # An outside ask while its side has nothing inside the window may also be the touch.
        report = capacity_report(day(session + [inside_bid, low_ask,
                                                (ord("X"), 6, 3, 0, 0, 10, 0, 0)]),
                                 ladder_base=base)
        self.assertEqual(report["outside_touch_removals"], 1)
        # Before trading, or a non-harmful outside order behind inside orders, is fine.
        report = capacity_report(day([inside_bid, above_bid, (ord("D"), 6, 2, 0, 0, 0, 0, 0)]),
                                 ladder_base=base)
        self.assertEqual(report["outside_touch_removals"], 0)
        inside_ask = (ord("A"), 5, 4, 0, -1, 100, base + 900, 0)
        report = capacity_report(day(session + [inside_ask, low_ask,
                                                (ord("D"), 6, 3, 0, 0, 0, 0, 0)]),
                                 ladder_base=base)
        self.assertEqual(report["outside_touch_removals"], 0)
        self.assertTrue(report["exact_on_chip"])

    def test_hashes_match_rtl_definitions(self):
        refs = np.random.default_rng(3).integers(0, 1 << 31, 1000).tolist()
        for ref in refs:
            self.assertEqual(hash_a(ref, 12), (ref ^ (ref >> 12) ^ (ref >> 24)) & 0xFFF)
            self.assertEqual(hash_b(ref, 12), ((ref * 2654435761) % (1 << 32)) >> 20)


class CurveTests(unittest.TestCase):
    def test_log_interpolation_and_clamping(self):
        curve = {"100": 10.0, "10000": 30.0}
        self.assertEqual(interpolate_log_latency(curve, 50), 10.0)
        self.assertAlmostEqual(interpolate_log_latency(curve, 1000), 20.0)
        self.assertEqual(interpolate_log_latency(curve, 10**9), 30.0)


if __name__ == "__main__":
    unittest.main()

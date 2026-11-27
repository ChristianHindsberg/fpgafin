"""Execution haircuts and shortfall pricing of the saving model's takes (``short_k0.5``)."""

import unittest

import numpy as np

from src.replay.book_depth import walk_far_side
from src.research import saving_haircut as sb
from src.research.contract_itch import ORDER_SHARES, TICK
from tests.test_itch_pipeline import SYM, message
from tests.test_sim_fidelity import BASE, directed_replay, event_at


class HaircutTests(unittest.TestCase):
    def test_haircut_is_the_take_now_extra_minus_the_deadline_extra(self):
        saving = np.array([1_000, -500, 0, 0])
        filled = np.array([40, 100, 0, 30])
        covered = np.array([True, True, True, False])
        rejected = np.array([False, False, True, False])
        k = 0.5
        per_share = int(2 * TICK * k)
        take_now_extra = per_share * ORDER_SHARES
        deadline_extra = per_share * (ORDER_SHARES - filled)
        expected = saving + take_now_extra - deadline_extra
        expected[2:] = saving[2:]            # rejected and uncovered keep their saving
        np.testing.assert_array_equal(sb.haircut_saving(saving, filled, covered, rejected, k),
                                      expected)
        np.testing.assert_array_equal(sb.haircut_saving(saving, filled, covered, rejected, 0),
                                      saving)
        with self.assertRaises(ValueError):
            sb.haircut_half_per_share(0.001)


class ShortfallTests(unittest.TestCase):
    def setUp(self):
        self.book = directed_replay([
            message("X", BASE + 1_000, ref=3, shares=140),     # ask 10.02 x 60
            message("A", BASE + 2_000, ref=9, side="S", shares=100, symbol=SYM,
                    price=100_300),
        ])
        self.k = event_at(self.book, BASE + 2_000)

    def test_shortfall_lots_cost_one_more_tick_each(self):
        default = walk_far_side(self.book, event=[self.k], side=[1], shares=[500], tick=TICK)
        self.assertEqual(default.notional[0], 60 * 100_200 + 440 * 100_300)
        pessimistic = walk_far_side(self.book, event=[self.k], side=[1], shares=[500],
                                    tick=TICK, shortfall_ticks=1)
        # 160 shares over 2 levels: lots of 80, each one tick further out.
        lots = 80 * (100_400 + 100_500 + 100_600 + 100_700) + 20 * 100_800
        self.assertEqual(pessimistic.notional[0], 60 * 100_200 + 100 * 100_300 + lots)
        self.assertTrue(pessimistic.short[0])
        self.assertEqual(pessimistic.walked[0], 500)

    def test_a_short_walk_does_not_skip_the_queries_after_it(self):
        # Regression (2026-10-28): the shortfall lot counter reused the event index,
        # so every query after the first short walk in one call cost nothing.
        events = [self.k, self.k, self.k, self.k]
        sides, shares = [1, 1, -1, 1], [500, 100, 350, 60]
        default = walk_far_side(self.book, event=events, side=sides, shares=shares, tick=TICK)
        pessimistic = walk_far_side(self.book, event=events, side=sides, shares=shares,
                                    tick=TICK, shortfall_ticks=1)
        self.assertTrue(pessimistic.short[0])
        for q in (1, 2, 3):                      # full walks after the short one
            self.assertFalse(pessimistic.short[q])
            self.assertEqual(int(pessimistic.walked[q]), shares[q])
            self.assertEqual(int(pessimistic.notional[q]), int(default.notional[q]))
            self.assertEqual(int(pessimistic.levels[q]), int(default.levels[q]))

    def test_shortfall_option_leaves_full_walks_alone(self):
        for side, shares in ((1, 100), (-1, 350)):
            a = walk_far_side(self.book, event=[self.k], side=[side], shares=[shares],
                              tick=TICK)
            b = walk_far_side(self.book, event=[self.k], side=[side], shares=[shares],
                              tick=TICK, shortfall_ticks=1)
            self.assertEqual(int(a.notional[0]), int(b.notional[0]))


if __name__ == "__main__":
    unittest.main()

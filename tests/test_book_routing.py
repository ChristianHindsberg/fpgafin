"""Consolidated (multi-venue) far-side walks against the single-venue walk."""

import unittest

import numpy as np

from src.commands import itch_saving_fidelity as fid
from src.commands import itch_saving_fresh as fresh
from src.replay.book_depth import Route, far_side_levels, walk_consolidated, walk_far_side
from src.research.contract_itch import TICK
from tests.test_itch_pipeline import SYM, message
from tests.test_sim_fidelity import BASE, directed_replay, event_at


class ConsolidatedWalkTest(unittest.TestCase):
    def setUp(self):
        # The directed book of tests/test_sim_fidelity.py, plus a thinned ask and a new level.
        self.book = directed_replay([
            message("X", BASE + 1_000, ref=3, shares=140),     # ask 10.02 x 60
            message("A", BASE + 2_000, ref=9, side="S", shares=100, symbol=SYM,
                    price=100_300),
        ])
        self.k = event_at(self.book, BASE + 2_000)

    def test_without_routes_it_equals_the_single_venue_walk(self):
        events = [self.k, self.k, self.k, self.k, -1]
        sides, shares = [1, 1, -1, 1, 1], [100, 500, 350, 60, 100]
        for shortfall in (0, 1):
            one = walk_far_side(self.book, event=events, side=sides, shares=shares, tick=TICK,
                                shortfall_ticks=shortfall)
            merged = walk_consolidated(self.book, (), event=events, side=sides, shares=shares,
                                       tick=TICK, shortfall_ticks=shortfall)
            for field in ("notional", "walked", "levels", "short"):
                np.testing.assert_array_equal(getattr(merged, field), getattr(one, field),
                                              err_msg=f"{field}, shortfall {shortfall}")

    def test_levels_list_the_far_side_from_the_touch(self):
        prices, sizes = far_side_levels(self.book, event=[self.k], side=[1], tick=TICK, k=4)
        self.assertEqual(int(prices[0, 0]), int(self.book.best_ask[self.k]))
        self.assertTrue((sizes[0] >= 0).all())
        self.assertTrue((np.diff(prices[0][sizes[0] > 0]) > 0).all())   # asks rise

    def test_a_better_price_on_another_venue_is_taken_first(self):
        # A second venue with a lower ask than the primary's best: a buy takes it first.
        other = directed_replay([
            message("A", BASE + 500, ref=50, side="S", shares=100, symbol=SYM, price=99_000),
        ])
        alone = walk_far_side(self.book, event=[self.k], side=[1], shares=[100], tick=TICK)
        routed = walk_consolidated(self.book, (other,), event=[self.k], side=[1],
                                   shares=[100], tick=TICK)
        self.assertLess(int(routed.notional[0]), int(alone.notional[0]))
        self.assertEqual(int(routed.walked[0]), 100)

    def test_a_delayed_route_meets_its_book_after_the_delay(self):
        # The better ask (9.90) on the other venue is cancelled 300 ns after our take is
        # sent: without delay it is taken; behind a 1 us speed bump it is gone on arrival
        # and the take fills at that venue's resting 10.02 ask.
        t = int(self.book.timestamp_ns[self.k])
        other = directed_replay([
            message("A", BASE + 500, ref=50, side="S", shares=100, symbol=SYM, price=99_000),
            message("D", t + 300, ref=50),
        ])
        now = walk_consolidated(self.book, (Route(other),), event=[self.k], side=[1],
                                shares=[100], tick=TICK)
        later = walk_consolidated(self.book, (Route(other, 1_000),), event=[self.k], side=[1],
                                  shares=[100], tick=TICK)
        self.assertEqual(int(now.notional[0]), 100 * 99_000)
        self.assertEqual(int(later.notional[0]), 100 * 100_200)


class RouteOptionsTest(unittest.TestCase):
    def test_route_delays_must_match_the_routes(self):
        with self.assertRaises(SystemExit) as stop:
            fid.route_books(["a", "b"], "d", "AAA", (350_000,))
        self.assertIn("route_delays_do_not_match_routes", str(stop.exception))

    def test_extras_without_recorded_delays_read_as_zero(self):
        self.assertEqual(fresh.route_delays({"routes": ["a", "b"]}), (0, 0))
        self.assertEqual(fresh.route_delays({"routes": ["a"], "route_delays_ns": [350_000]}),
                         (350_000,))
        self.assertEqual(fresh.route_delays({}), ())

    def test_a_routed_card_needs_its_days_pin_and_delays(self):
        def records(days, delays, routed=True):
            return [{"day": d, "routed": routed, "route_delays_ns": delays} for d in days]
        iex = ["2025-12-12"]
        self.assertEqual(fresh.registration(iex, records(iex, (350_000,)), "frozen-t65")[0],
                         "T77")
        self.assertIsNone(fresh.registration(iex, records(iex, (0,)), "frozen-t65")[0])
        self.assertIsNone(fresh.registration(iex, records(iex, (350_000,)), "recorded")[0])
        pool = list(fresh.T77_DAYS + fresh.T78_DAYS)
        self.assertEqual(fresh.registration(pool, records(pool, (350_000,)), "frozen-t65")[0],
                         "T78 pooled")
        five = list(fresh.T79_DAYS + fresh.T77_DAYS + fresh.T78_DAYS)
        self.assertEqual(fresh.registration(five, records(five, (350_000,)), "frozen-t65")[0],
                         "T79 pooled")
        t76 = list(fresh.T73_DAYS)
        self.assertEqual(fresh.registration(t76, records(t76, (0, 0)), "frozen-t65")[0], "T76")
        self.assertEqual(fresh.registration(t76, records(t76, (), False), "frozen-t65")[0],
                         "T73")
        with self.assertRaises(SystemExit):
            fresh.registration(t76, records(t76[:1], (0, 0)) + records(t76[1:], (), False),
                               "frozen-t65")


if __name__ == "__main__":
    unittest.main()

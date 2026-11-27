"""Hand-made pins of the CURRENT pricing and fill rules.

Every case uses a tiny book built from ITCH messages and states its
arithmetic in a comment, so a reviewer can check the expected value by hand.
These tests characterize today's behaviour; they do not endorse it. A test
that pins a questioned rule says so in its docstring.

The directed session (``tests.test_itch_pipeline.session``) rests, after
event ``BASE = OPEN + 40``:

* bids 10.00 x 300 (ref 1: 100 at OPEN+10, ref 2: 200 at OPEN+20) and
  9.99 x 500 (ref 4);
* ask 10.02 x 200 (ref 3).

Prices are ITCH price(4) units (10.00 = 100_000, one tick = 100). Unless a
test says otherwise, orders arrive ``latency`` = 1 us after the decision at
``BASE``, before every body event of that test.
"""

import unittest

import numpy as np

from src.commands.itch_extract import choose_universe
from src.commands.itch_saving_fidelity import FITS, available_fits, scenario_fees
from src.replay.book_depth import walk_consolidated, walk_far_side
from src.replay.itch_queue_sim import STATUS_OK, simulate_orders
from src.research.itch_protection import protection_value
from src.research.sim_fidelity import FEE_REGIMES, LATENCIES_NS, protection_sums, regime_fees
from tests.test_itch_pipeline import SYM, message
from tests.test_sim_fidelity import BASE, directed_replay, event_at

LIFE = (1_000_000_000,)
MARK = (1_000,)
BUY_PRICE = 100_000        # join the 10.00 bid


def order(book, *, side=1, price=BUY_PRICE, ahead=0, size=100, latency=1_000, bound=0,
          cancel_ns=-1, sweep_cap=False):
    """One hypothetical order decided at ``BASE``."""
    return simulate_orders(book, decision=[event_at(book, BASE)], side=[side], price=[price],
                           size=[size], ahead=[ahead], latency_ns=[latency], bound=[bound],
                           horizons_ns=LIFE, markouts_ns=MARK, cancel_ns=[cancel_ns],
                           sweep_cap=sweep_cap)


class WorsePriceExecutionTests(unittest.TestCase):
    """An execution on our side at a price worse than ours."""

    def test_sweep_through_frozen_fills_remaining_sweep_cap_fills_executed(self):
        # Our buy 100 @ 10.00, ahead 0. At BASE+5_000 ref 4 (9.99, worse for a buy)
        # executes 50 shares.
        # frozen (sweep_cap=False): fill = remaining = 100.
        # sweep_cap=True: fill = executed shares = 50 (<= remaining 100).
        book = directed_replay([message("E", BASE + 5_000, ref=4, shares=50)])
        frozen = order(book)
        capped = order(book, sweep_cap=True)
        self.assertEqual(frozen.status[0], STATUS_OK)
        self.assertEqual(int(frozen.filled[0, 0]), 100)
        self.assertEqual(int(capped.filled[0, 0]), 50)
        self.assertEqual(int(frozen.first_fill_ns[0]), BASE + 5_000)
        self.assertEqual(int(capped.first_fill_ns[0]), BASE + 5_000)

    def test_frozen_rule_worse_price_fill_ignores_queue_ahead(self):
        """Characterization of today's rule, not an endorsement.

        Whether a worse-price execution should first consume the queue ahead of
        us is an open decision; changing the rule changes reported
        numbers. This test pins the current behaviour so such a change is seen.
        """
        # Our buy 100 @ 10.00 with 300 shares ahead (refs 1 and 2, untouched).
        # One execution of 40 shares at 9.99 (ref 4) at BASE+5_000.
        # frozen: fill = remaining = 100, although 300 shares are still ahead.
        # sweep_cap: fill = 40, also without touching the 300 ahead.
        book = directed_replay([message("E", BASE + 5_000, ref=4, shares=40)])
        frozen = order(book, ahead=300)
        capped = order(book, ahead=300, sweep_cap=True)
        self.assertEqual(int(frozen.ahead_at_arrival[0]), 300)
        self.assertEqual(int(frozen.filled[0, 0]), 100)
        self.assertEqual(int(capped.filled[0, 0]), 40)


class CrossingAddTests(unittest.TestCase):
    def test_crossing_opposite_add_fills_us_capped_by_remaining(self):
        # Our buy 100 @ 10.00, 300 ahead. After arrival:
        #   BASE+4_000 sell add 70 @ 10.01: 100_100 > 100_000, does not cross -> 0
        #   BASE+5_000 sell add 60 @ 10.00: crosses (<= our price)      -> fill 60
        #   BASE+6_000 sell add 80 @ 9.99:  crosses, 80 > remaining 40  -> fill 40
        # filled = 60 + 40 = 100; the queue ahead (300) is not consumed.
        book = directed_replay([
            message("A", BASE + 4_000, ref=10, side="S", shares=70, symbol=SYM, price=100_100),
            message("A", BASE + 5_000, ref=11, side="S", shares=60, symbol=SYM, price=100_000),
            message("A", BASE + 6_000, ref=12, side="S", shares=80, symbol=SYM, price=99_900),
        ])
        out = order(book, ahead=300)
        self.assertEqual(out.status[0], STATUS_OK)
        self.assertEqual(int(out.first_fill_ns[0]), BASE + 5_000)
        self.assertEqual(int(out.filled[0, 0]), 100)
        # Only the first crossing add, with 50 shares of size left after it:
        # order size 110 -> 60 + min(80, 50) = 110.
        self.assertEqual(int(order(book, ahead=300, size=110).filled[0, 0]), 110)
        # Order size 200 -> 60 + 80 = 140 (both adds fully used).
        self.assertEqual(int(order(book, ahead=300, size=200).filled[0, 0]), 140)


class CancelTimestampTests(unittest.TestCase):
    def setUp(self):
        # Our buy 100 @ 10.00, ahead 0; at BASE+5_000 a 9.99 execution (ref 4, 50
        # shares) sweeps through: fills 100 without a cancel (frozen rule).
        self.t = BASE + 5_000
        self.book = directed_replay([message("E", self.t, ref=4, shares=50)])

    def test_cancel_equal_to_execution_timestamp(self):
        # cancel_ns == execution timestamp: optimistic (bound 0) puts the cancel
        # ahead of the same-timestamp event -> 0 filled; pessimistic (bound 1)
        # behind it -> the execution fills 100.
        self.assertEqual(int(order(self.book, cancel_ns=self.t, bound=0).filled[0, 0]), 0)
        self.assertEqual(int(order(self.book, cancel_ns=self.t, bound=1).filled[0, 0]), 100)

    def test_cancel_one_ns_either_side(self):
        for bound in (0, 1):
            # cancel 1 ns before the execution: no fill under either bound.
            self.assertEqual(int(order(self.book, cancel_ns=self.t - 1,
                                       bound=bound).filled[0, 0]), 0)
            # cancel 1 ns after: the execution fills 100 under either bound.
            self.assertEqual(int(order(self.book, cancel_ns=self.t + 1,
                                       bound=bound).filled[0, 0]), 100)

    def test_mixed_batch_equals_single_queries(self):
        # Four different orders in one call give the single-call results:
        # (bound 0, cancel at t) 0; (bound 1, cancel at t) 100; (no cancel) 100;
        # sell 100 @ 10.02 (ask side, nothing trades there) 0.
        d = event_at(self.book, BASE)
        batch = simulate_orders(self.book, decision=[d] * 4, side=[1, 1, 1, -1],
                                price=[BUY_PRICE] * 3 + [100_200], size=100, ahead=0,
                                latency_ns=1_000, bound=[0, 1, 0, 0],
                                cancel_ns=[self.t, self.t, -1, -1], horizons_ns=LIFE,
                                markouts_ns=MARK)
        self.assertEqual(batch.filled[:, 0].tolist(), [0, 100, 100, 0])
        singles = [order(self.book, cancel_ns=self.t, bound=0),
                   order(self.book, cancel_ns=self.t, bound=1), order(self.book),
                   order(self.book, side=-1, price=100_200)]
        for q, single in enumerate(singles):
            self.assertEqual(int(batch.filled[q, 0]), int(single.filled[0, 0]))
            self.assertEqual(int(batch.first_fill_ns[q]), int(single.first_fill_ns[0]))


class ExecutedWithPriceTests(unittest.TestCase):
    def test_c_execution_is_matched_at_the_resting_price(self):
        # "C" (executed with price) messages are executions of the resting order
        # at its own price; the printed price is not used by the simulator.
        # Our buy 100 @ 10.00, 300 ahead:
        #   C ref 1 x100 (print 9.995), C ref 2 x200: entered before us -> ahead 0
        #   A ref 6 buy 50 @ 10.00 (behind us), C ref 6 x50 -> fill 50 - min(50, 0) = 50
        book = directed_replay([
            message("C", BASE + 5_000, ref=1, shares=100, price=99_950),
            message("C", BASE + 6_000, ref=2, shares=200, price=100_000),
            message("A", BASE + 7_000, ref=6, side="B", shares=50, symbol=SYM,
                    price=BUY_PRICE),
            message("C", BASE + 8_000, ref=6, shares=50, price=100_000),
        ])
        out = order(book, ahead=300)
        self.assertEqual(int(out.filled[0, 0]), 50)
        self.assertEqual(int(out.first_fill_ns[0]), BASE + 8_000)


class DepthWalkPinTests(unittest.TestCase):
    def setUp(self):
        # Asks after event k: 10.02 x 60 (ref 3 cut by 140) and 10.03 x 100 (ref 9).
        # Bids unchanged: 10.00 x 300, 9.99 x 500.
        self.book = directed_replay([
            message("X", BASE + 1_000, ref=3, shares=140),
            message("A", BASE + 2_000, ref=9, side="S", shares=100, symbol=SYM,
                    price=100_300),
        ])
        self.k = event_at(self.book, BASE + 2_000)

    def test_batch_queries_equal_single_queries(self):
        # T74 regression shape: a short walk followed by another query at the same event.
        # buy 100: 60 x 100_200 + 40 x 100_300 = 6_012_000 + 4_012_000 = 10_024_000.
        # buy 500, shortfall_ticks 0: 160 walked (6_012_000 + 10_030_000 = 16_042_000),
        #   340 short priced at the last level 100_300: 34_102_000 -> 50_144_000.
        # buy 500, shortfall_ticks 1: lot = 160 // 2 levels = 80; lots of 80 at
        #   100_400, 100_500, 100_600, 100_700 (= 80 x 402_200 = 32_176_000) and 20 at
        #   100_800 (2_016_000): 16_042_000 + 34_192_000 = 50_234_000.
        expected = {0: 50_144_000, 1: 50_234_000}
        for shortfall in (0, 1):
            with self.subTest(shortfall_ticks=shortfall):
                batch = walk_far_side(self.book, event=[self.k, self.k], side=[1, 1],
                                      shares=[500, 100], tick=100, shortfall_ticks=shortfall)
                self.assertEqual(batch.notional.tolist(), [expected[shortfall], 10_024_000])
                self.assertEqual(batch.walked.tolist(), [500, 100])
                self.assertEqual(batch.levels.tolist(), [2, 2])
                self.assertEqual(batch.short.tolist(), [True, False])
                for q, shares in enumerate((500, 100)):
                    single = walk_far_side(self.book, event=[self.k], side=[1],
                                           shares=[shares], tick=100,
                                           shortfall_ticks=shortfall)
                    for field in ("notional", "walked", "levels", "short", "touch_empty"):
                        self.assertEqual(getattr(batch, field)[q], getattr(single, field)[0])
                reverse = walk_far_side(self.book, event=[self.k, self.k], side=[1, 1],
                                        shares=[100, 500], tick=100,
                                        shortfall_ticks=shortfall)
                self.assertEqual(reverse.notional.tolist(), [10_024_000, expected[shortfall]])

    def test_sell_shortfall_price_is_floored_at_zero(self):
        # sell 900 walks the bids: 300 x 100_000 + 500 x 99_900 = 30_000_000 +
        # 49_950_000 = 79_950_000 for 800 walked over 2 levels; 100 short, lot 400.
        # shortfall_ticks 0:    + 100 x 99_900                     = 89_940_000
        # shortfall_ticks 998:  99_900 - 100 x 998  = 100 -> + 100 x 100 = 79_960_000
        # shortfall_ticks 1000: 99_900 - 100 x 1000 = -100 -> floored 0  = 79_950_000
        expected = {0: 89_940_000, 998: 79_960_000, 1_000: 79_950_000}
        for shortfall, notional in expected.items():
            with self.subTest(shortfall_ticks=shortfall):
                walk = walk_far_side(self.book, event=[self.k], side=[-1], shares=[900],
                                     tick=100, shortfall_ticks=shortfall)
                self.assertEqual(int(walk.notional[0]), notional)
                self.assertEqual(int(walk.walked[0]), 900)
                self.assertTrue(walk.short[0])
                # The consolidated walk with no other venue prices it the same way.
                merged = walk_consolidated(self.book, (), event=[self.k], side=[-1],
                                           shares=[900], tick=100, shortfall_ticks=shortfall)
                self.assertEqual(int(merged.notional[0]), notional)


class FeeRegimePinTests(unittest.TestCase):
    """Fees are half price(4) units per share: taker 60 = $0.0030, rebate 40 = $0.0020."""

    def test_regime_fees_per_tape(self):
        regimes = dict((r[0], r) for r in FEE_REGIMES)
        tape_default = regimes["tape_default"]
        # Nasdaq displayed-add credit: $0.0018 Tapes A and B (36), $0.0013 Tape C (26).
        self.assertEqual(regime_fees(tape_default, "A"), (60, 36))
        self.assertEqual(regime_fees(tape_default, "B"), (60, 36))
        self.assertEqual(regime_fees(tape_default, "C"), (60, 26))
        for missing in (None, "Q"):
            with self.assertRaises(ValueError):
                regime_fees(tape_default, missing)
        # Fixed regimes ignore the tape.
        fixed = {"contract": (60, 40), "top_tier": (60, 61), "cap10_rebate8": (20, 16),
                 "cap10_rebate5": (20, 10), "cap10_rebate0": (20, 0)}
        for name, fees in fixed.items():
            self.assertEqual(regime_fees(regimes[name]), fees)
            self.assertEqual(regime_fees(regimes[name], "A"), fees)

    def test_scenario_fees_and_available_fits(self):
        tapes = {"AAA": "A", "CCC": "C"}
        self.assertEqual(scenario_fees("tape_default", "AAA", tapes), (60, 36))
        self.assertEqual(scenario_fees("tape_default", "CCC", tapes), (60, 26))
        self.assertIsNone(scenario_fees("tape_default", "ZZZ", tapes))   # unknown tape
        self.assertEqual(scenario_fees("cap10_rebate5", "ZZZ", {}), (20, 10))
        # 7 fits: baseline/contract plus f2f4 under each of the 6 regimes; the
        # tape-default fit drops out when any symbol's tape is unknown.
        self.assertEqual(len(FITS), 7)
        self.assertEqual(available_fits(tapes, ["AAA", "CCC"]), list(FITS))
        self.assertEqual(available_fits(tapes, ["AAA", "ZZZ"]),
                         [fit for fit in FITS if fit != ("f2f4", "tape_default")])


class ProtectionSumsTests(unittest.TestCase):
    def setUp(self):
        # One buy order 100 @ 10.00 decided at BASE, ahead 0 (the T64 move-fix book).
        trigger_t = BASE + 60_000
        sweep_t = BASE + 100_000
        book = directed_replay([
            message("A", BASE + 1, ref=8, side="B", shares=1_000, symbol=SYM, price=99_800),
            message("A", BASE + 40_000, ref=6, side="B", shares=100, symbol=SYM,
                    price=100_000),
            message("E", BASE + 50_000, ref=6, shares=40),
            message("A", trigger_t, ref=7, side="B", shares=100, symbol=SYM, price=100_100),
            message("E", sweep_t, ref=7, shares=100),
            message("E", sweep_t, ref=1, shares=100),
            message("E", sweep_t, ref=2, shares=200),
            message("E", sweep_t, ref=6, shares=60),
            message("E", sweep_t, ref=4, shares=500),
        ])
        self.data = {"_replay": book, "order_decision": np.array([event_at(book, BASE)]),
                     "order_side": np.array([1]), "order_price": np.array([100_000]),
                     "order_ahead": np.array([0]), "row_order": np.array([0]),
                     "row_ts": np.array([trigger_t]),
                     "row_event": np.array([event_at(book, trigger_t)]),
                     "row_move_price": np.array([100_000]), "row_move_ahead": np.array([360])}

    def test_keys_and_untriggered_cells(self):
        # Score 0.0 does not exceed threshold 0.0: no order triggers, so every
        # policy and variant equals keep_all:base.
        # keep_all, per latency L and bound (post latency max(L -/+ 30_000, 0)):
        # * L = 100, 1_000, 30_000, both bounds: the order arrives by BASE+60_000 and
        #   fills 100 (40 + 60 behind-us executions of ref 6, or, at BASE+60_000
        #   pessimistic, the 9.99 sweep-through). Every fill is marked at +100 ms,
        #   where bid 9.98 / ask 10.02 gives mid2 200_000 = 2 x 100_000: adverse 0.
        # * L = 10 ms: arrival after every body event, nothing fills.
        # cells[L, bound] = (covered, adverse_half, orders).
        out = protection_sums(self.data, np.array([0.0]), 0.0)
        self.assertEqual(sorted(out), sorted([
            "keep_all:base", "keep_all:sweep", "tree_int8_cancel:base",
            "tree_int8_cancel:sweep", "tree_int8_move:base", "tree_int8_move:sweep",
            "tree_int8_move:move_fix", "tree_int8_move:sweep_move_fix"]))
        self.assertEqual(LATENCIES_NS, (100, 1_000, 30_000, 10_000_000))
        expected = [[[100, 0, 1]] * 2] * 3 + [[[0, 0, 1]] * 2]
        for key, cells in out.items():
            self.assertEqual(cells.shape, (4, 2, 3))
            self.assertEqual(cells.tolist(), expected, key)

    def test_triggered_cells_equal_protection_value(self):
        # Score 1.0 > 0.0 triggers row 0; each cell is the protection_value sum.
        out = protection_sums(self.data, np.array([1.0]), 0.0)
        trigger = np.array([0])
        cases = {"tree_int8_cancel:base": ("cancel", False, False),
                 "tree_int8_cancel:sweep": ("cancel", False, True),
                 "tree_int8_move:base": ("move", False, False),
                 "tree_int8_move:sweep_move_fix": ("move", True, True)}
        for key, (action, fix, sweep) in cases.items():
            for li, latency in enumerate(LATENCIES_NS):
                for bound in (0, 1):
                    r = protection_value(self.data, trigger, latency_ns=latency, bound=bound,
                                         action=action, move_fix=fix, sweep_cap=sweep)
                    self.assertEqual(out[key][li, bound].tolist(),
                                     [r["covered"], r["adverse_half"], r["orders"]], key)


class ChooseUniverseTests(unittest.TestCase):
    def test_filters_and_tie_break(self):
        def row(symbol, executions, price=100_000, round_lot=100):
            return {"symbol": symbol, "executions": executions, "last_add_price": price,
                    "round_lot": round_lot}

        activity = {"symbols": [
            row("BBB", 9_000),
            row("AAA", 9_000),                    # ties BBB on executions: AAA first
            row("CCC", 12_000, price=200_000),
            row("DDD", 50_000, round_lot=10),     # round lot not 100: out
            row("AB.C", 50_000),                  # not alphabetic: out
            row("FFF", 50_000, price=49_999),     # below $5: out
            row("GGG", 50_000, price=600_001),    # above $60: out
            row("HHH", 5_000, price=50_000),      # both bounds inclusive: in
            row("III", 4_999),                    # too few executions: out
            row("JJJ", 6_000, price=600_000),
        ]}
        # Ranking: executions descending, then symbol ascending.
        self.assertEqual(choose_universe(activity), ["CCC", "AAA", "BBB", "JJJ", "HHH"])
        self.assertEqual(choose_universe(activity, count=3), ["CCC", "AAA", "BBB"])


# model_scores (src/commands/itch_must_complete.py) is not pinned here: comparing it
# with the train-time scorer needs a fitted INT8 MLP and tree artifact, which is not
# a cheap hand-made input.


if __name__ == "__main__":
    unittest.main()

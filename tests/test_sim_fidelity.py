"""T64: simulator fidelity options (F2-F4), fee regimes (F5) and small-n intervals (F1).

Every option defaults off; the frozen behaviour is covered by the existing
pipeline, protection and must-complete tests, which are unchanged.
"""

import dataclasses
import functools
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from src.commands import itch_fidelity
from src.data.itch import frame
from src.data.l3_book import BookConfig, replay_book
from src.replay.book_depth import walk_far_side
from src.replay.itch_queue_sim import simulate_orders
from src.research.contract_itch import MAKER_REBATE, ORDER_SHARES, TAKER_FEE, TICK
from src.research.itch_protection import build_protection_day, protection_value
from src.research.must_complete import build_must_complete_day, saving_half, take_cost_half
from src.research.paired_tests import student_t_quantile, t_interval
from src.research.sim_fidelity import (
    FEE_REGIMES,
    arrival_event,
    build_fidelity_day,
    fee_adjusted,
    listing_tapes,
    regime_fees,
    value_at_rebate,
)
from tests.itch_fixtures import synthetic_day
from tests.test_itch_pipeline import OPEN, SYM, decode, message, session

DIRECTED = BookConfig(open_exclusion_ns=0, close_exclusion_ns=0, decision_spacing_ns=1)
SYNTHETIC = BookConfig(open_exclusion_ns=0, close_exclusion_ns=0,
                       decision_spacing_ns=5_000_000)
BASE = OPEN + 40          # last resting add of the directed session: bid 10.00 x 300
LIFE = (1_000_000_000,)
MARK = (1_000,)


def directed_replay(body):
    return replay_book(decode(session(body)), DIRECTED)


def event_at(book, t, nth=0):
    return int(np.flatnonzero(book.timestamp_ns == t)[nth])


def one_order(book, d, side, price, ahead, *, size=100, latency=1_000, bound=0,
              sweep_cap=False):
    return simulate_orders(book, decision=[d], side=[side], price=[price], size=[size],
                           ahead=[ahead], latency_ns=[latency], bound=[bound],
                           horizons_ns=LIFE, markouts_ns=MARK, sweep_cap=sweep_cap)


class SweepCapTests(unittest.TestCase):
    """F2: a worse-price execution fills us only for the shares it executed."""

    def test_101_share_sell_fills_one_share_not_the_order(self):
        # Our buy rests at 9.995 with nothing ahead, below the 10.00 bid (100 + 200).
        # A 301-share sell takes the whole 10.00 level, then 1 share at 9.99.
        t = BASE + 5_000
        book = directed_replay([
            message("E", t, ref=1, shares=100),
            message("E", t, ref=2, shares=200),
            message("E", t, ref=4, shares=1),
        ])
        frozen = one_order(book, event_at(book, BASE), 1, 99_950, 0)
        capped = one_order(book, event_at(book, BASE), 1, 99_950, 0, sweep_cap=True)
        self.assertEqual(frozen.filled[0, 0], 100)       # itch-v1: the rest fills
        self.assertEqual(capped.filled[0, 0], 1)         # only the worse-price share
        self.assertEqual(capped.first_fill_ns[0], frozen.first_fill_ns[0])

    def test_worse_executions_accumulate_and_are_capped_by_the_order(self):
        t = BASE + 5_000
        book = directed_replay([
            message("E", t, ref=1, shares=100),
            message("E", t, ref=2, shares=200),
            message("E", t, ref=4, shares=30),
            message("E", t, ref=4, shares=50),
            message("E", t + 1_000, ref=4, shares=400),
        ])
        d = event_at(book, BASE)
        capped = one_order(book, d, 1, 99_950, 0, size=100, sweep_cap=True)
        self.assertEqual(capped.filled[0, 0], 100)       # 30 + 50, then 20 of the 400
        capped = one_order(book, d, 1, 99_950, 0, size=500, sweep_cap=True)
        self.assertEqual(capped.filled[0, 0], 480)

    def test_default_is_bit_identical_on_a_synthetic_day(self):
        replay = replay_book(synthetic_day(), SYNTHETIC)
        d = np.repeat(replay.decision_index[:200], 2)
        side = np.tile([1, -1], 200)
        price = np.where(side > 0, replay.best_bid[d], replay.best_ask[d])
        kwargs = dict(decision=d, side=side, price=price, size=100, ahead=0, latency_ns=1_000,
                      bound=1, horizons_ns=(1_000_000, 1_000_000_000), markouts_ns=(0, 1_000))
        a = simulate_orders(replay, **kwargs)
        b = simulate_orders(replay, **kwargs, sweep_cap=False)
        for field in dataclasses.fields(a):
            np.testing.assert_array_equal(getattr(a, field.name), getattr(b, field.name))
        c = simulate_orders(replay, **kwargs, sweep_cap=True)
        self.assertTrue(np.all(c.filled <= a.filled))


class MoveFixTests(unittest.TestCase):
    """F3: the move reposts the unfilled shares one tick behind the touch at the trigger."""

    def setUp(self):
        self.trigger_t = BASE + 60_000
        self.sweep_t = BASE + 100_000
        body = [
            message("A", BASE + 1, ref=8, side="B", shares=1_000, symbol=SYM, price=99_800),
            message("A", BASE + 40_000, ref=6, side="B", shares=100, symbol=SYM,
                    price=100_000),
            message("E", BASE + 50_000, ref=6, shares=40),     # fills 40 of ours first
            message("A", self.trigger_t, ref=7, side="B", shares=100, symbol=SYM,
                    price=100_100),                             # touch moves to 10.01
            message("E", self.sweep_t, ref=7, shares=100),
            message("E", self.sweep_t, ref=1, shares=100),
            message("E", self.sweep_t, ref=2, shares=200),
            message("E", self.sweep_t, ref=6, shares=60),
            message("E", self.sweep_t, ref=4, shares=500),      # 9.99: worse than 10.00
        ]
        book = directed_replay(body)
        row_event = event_at(book, self.trigger_t)
        # One order: our buy joins 10.00 with nothing ahead; triggered at the 10.01 add.
        self.data = {"_replay": book, "order_decision": np.array([event_at(book, BASE)]),
                     "order_side": np.array([1]), "order_price": np.array([100_000]),
                     "order_ahead": np.array([0]), "row_ts": np.array([self.trigger_t]),
                     "row_event": np.array([row_event]),
                     # one tick behind the 10.01 touch: 10.00 with 300 + 60 displayed
                     "row_move_price": np.array([100_000]),
                     "row_move_ahead": np.array([360])}
        self.trigger = np.array([0])

    def value(self, action, **options):
        return protection_value(self.data, self.trigger, latency_ns=1_000, bound=1,
                                action=action, **options)

    def test_partly_filled_move_reposts_the_rest_at_the_touch_minus_one_tick(self):
        cancel = self.value("cancel")
        self.assertEqual(cancel["covered"], 40)            # filled before the cancel lands
        frozen = self.value("move")
        fixed = self.value("move", move_fix=True)
        # Frozen: 100 shares at 9.99 behind 360 shares, ahead of nothing it can reach.
        self.assertEqual(frozen["covered"] - cancel["covered"], 0)
        # Fixed: the 60 unfilled shares at 10.00 behind 360; the sweep clears the
        # queue and its 9.99 execution fills them.
        self.assertEqual(fixed["covered"] - cancel["covered"], 60)
        self.assertLessEqual(fixed["covered"], ORDER_SHARES)
        self.assertEqual(self.value("move", move_fix=False), frozen)

    def test_built_move_price_is_one_tick_behind_the_touch_at_the_row(self):
        data = build_protection_day(synthetic_day(seed=17, events=6000), (0,) * 20,
                                    symbol="SYN", day="t",
                                    config=BookConfig(open_exclusion_ns=0, close_exclusion_ns=0,
                                                      decision_spacing_ns=20_000_000))
        replay = data["_replay"]
        side = data["order_side"][data["row_order"]]
        touch = np.where(side > 0, replay.best_bid[data["row_event"]],
                         replay.best_ask[data["row_event"]])
        np.testing.assert_array_equal(data["row_move_price"], touch - side * TICK)
        self.assertGreater(data["row_move_price"].size, 100)


class DepthWalkTests(unittest.TestCase):
    """F4: takes walk the displayed far side; take-now arrives at decision + L."""

    def setUp(self):
        self.book = directed_replay([
            message("X", BASE + 1_000, ref=3, shares=140),     # ask 10.02 x 60
            message("A", BASE + 2_000, ref=9, side="S", shares=100, symbol=SYM,
                    price=100_300),
        ])
        self.k = event_at(self.book, BASE + 2_000)

    def test_a_take_walks_two_levels(self):
        walk = walk_far_side(self.book, event=[self.k], side=[1], shares=[100], tick=TICK)
        self.assertEqual(walk.notional[0], 60 * 100_200 + 40 * 100_300)
        self.assertEqual(walk.levels[0], 2)
        self.assertFalse(walk.short[0] or walk.touch_empty[0])
        sell = walk_far_side(self.book, event=[self.k, self.k], side=[-1, -1],
                             shares=[100, 350], tick=TICK)
        self.assertEqual(sell.notional.tolist(), [100 * 100_000, 300 * 100_000 + 50 * 99_900])
        short = walk_far_side(self.book, event=[self.k], side=[1], shares=[500], tick=TICK)
        self.assertTrue(short.short[0])
        self.assertEqual(short.notional[0], 60 * 100_200 + 440 * 100_300)

    def test_take_now_sees_the_book_at_arrival(self):
        d = event_at(self.book, BASE)
        ts = self.book.timestamp_ns
        # 1.5 us later the 10.02 level has been cut to 60: the take walks two levels.
        k, arrived = arrival_event(ts, np.array([d]), np.array([2_500]), np.array([1]))
        self.assertTrue(arrived[0])
        self.assertEqual(int(k[0]), self.k)
        k0, _ = arrival_event(ts, np.array([d]), np.array([0]), np.array([0]))
        self.assertEqual(int(k0[0]), d)                    # never before the decision event
        cost = walk_far_side(self.book, event=[d, int(k[0])], side=[1, 1], shares=[100, 100],
                             tick=TICK).notional
        mid2 = 100_000 + 100_200
        touch = take_cost_half(1, mid2, 100_200) * 100
        self.assertEqual(int(1 * (2 * cost[0] - 100 * mid2) + 100 * 2 * TAKER_FEE), touch)
        self.assertGreater(int(2 * cost[1] - 100 * mid2), int(2 * cost[0] - 100 * mid2))

    def test_saving_overrides_default_to_the_touch_formula(self):
        side, price, mid2, far0, far_d, filled = 1, 100_000, 200_200, 100_200, 100_300, 40
        default = saving_half(side, price, mid2, far0, far_d, filled)
        take_now = ORDER_SHARES * take_cost_half(side, mid2, far0)
        deadline = (ORDER_SHARES - filled) * (side * (2 * far_d - mid2) + 2 * TAKER_FEE)
        self.assertEqual(int(saving_half(side, price, mid2, far0, far_d, filled,
                                         take_now_half=take_now, deadline_take_half=deadline)),
                         int(default))

    def test_fidelity_day_reproduces_the_frozen_must_complete_day(self):
        events = synthetic_day()
        latencies = (100, 1_000, 1_000_000)
        frozen = build_must_complete_day(events, symbol="S", day="t", config=SYNTHETIC,
                                         latencies=latencies)
        data = build_fidelity_day(events, symbol="S", day="t", config=SYNTHETIC,
                                  latencies=latencies)
        np.testing.assert_array_equal(data["saving_base"], frozen["saving_half"])
        np.testing.assert_array_equal(data["filled_base"], frozen["filled"])
        np.testing.assert_array_equal(
            value_at_rebate(data["covered_base"], data["adverse_base"], 2 * MAKER_REBATE),
            frozen["gate_a_value_half"])
        self.assertEqual(data["walk"]["base"]["take_now_touch_empty"], 0)
        self.assertGreater(data["walk"]["base"]["cells"], 0)


class FeeRegimeTests(unittest.TestCase):
    """F5: every value is linear in the fees, so regimes are applied after simulation."""

    def test_fee_adjustment_equals_the_saving_recomputed_at_other_fees(self):
        rng = np.random.default_rng(1)
        side = rng.choice([-1, 1], 50)
        price, far0 = 100_000 + 100 * rng.integers(0, 3, 50), 100_200 + 100 * rng.integers(0, 3, 50)
        mid2, far_d = price + far0, far0 + 100 * rng.integers(-2, 3, 50)
        filled = rng.integers(0, 101, 50)
        base = saving_half(side, price, mid2, far0, far_d, filled)
        for _, taker2, rebate2 in FEE_REGIMES:
            rebate2 = 26 if rebate2 is None else rebate2
            take = 100 * (side * (2 * far0 - mid2) + taker2)
            post = filled * (side * (2 * price - mid2) - rebate2) \
                + (100 - filled) * (side * (2 * far_d - mid2) + taker2)
            np.testing.assert_array_equal(fee_adjusted(base, filled, taker2, rebate2),
                                          take - post)

    def test_regimes_and_tapes(self):
        self.assertEqual(regime_fees(FEE_REGIMES[0]), (2 * TAKER_FEE, 2 * MAKER_REBATE))
        self.assertEqual(regime_fees(FEE_REGIMES[1], "C"), (60, 26))
        self.assertEqual(regime_fees(FEE_REGIMES[1], "A"), (60, 36))
        with self.assertRaises(ValueError):
            regime_fees(FEE_REGIMES[1], None)
        rows = [("AAA", ord("Q")), ("BBB", ord("P")), ("CCC", ord("N")), ("AAA", ord("N"))]
        tapes = listing_tapes(rows, {"AAA", "BBB", "CCC"})
        self.assertEqual({s: v["tape"] for s, v in tapes.items()},
                         {"AAA": "C", "BBB": "B", "CCC": "A"})

    def test_directory_is_read_from_a_truncated_gzip_prefix(self):
        from src.data.itch import encode_message
        messages = [encode_message("S", timestamp_ns=1, event="O"),
                    encode_message("R", locate=1, timestamp_ns=2, symbol="AAA", category="Q"),
                    encode_message("R", locate=2, timestamp_ns=3, symbol="SOXL", category="P")]
        filler = [encode_message("S", timestamp_ns=4 + i, event="Q") for i in range(20_000)]
        blob = gzip.compress(frame(messages + filler))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "day.gz"
            path.write_bytes(blob[: len(blob) // 2])
            rows, read = itch_fidelity.read_directory(path, ["AAA", "SOXL"], chunk=256)
        self.assertEqual(sorted(rows), [("AAA", ord("Q")), ("SOXL", ord("P"))])
        self.assertLess(read, len(blob) // 2)


class SmallSampleIntervalTests(unittest.TestCase):
    """F1: t interval next to the bootstrap and the sign flip."""

    def test_t_quantiles_and_interval(self):
        self.assertAlmostEqual(student_t_quantile(0.975, 3), 3.182446305, places=6)
        self.assertAlmostEqual(student_t_quantile(0.975, 11), 2.200985160, places=6)
        out = t_interval([1.0, 2.0, 3.0, 4.0])
        half = 3.182446305 * np.std([1, 2, 3, 4], ddof=1) / 2
        self.assertAlmostEqual(out["t_ci95_low"], 2.5 - half, places=6)
        self.assertAlmostEqual(out["t_ci95_high"], 2.5 + half, places=6)
        self.assertTrue(np.isnan(t_interval([5.0])["t_ci95_low"]))


class CommandTests(unittest.TestCase):
    SPLIT = {"universe": ["AAA", "BBB", "CCC"], "held_out_symbols": ["CCC"],
             "days": {"train": ["d0"], "validation": ["d1"], "test": ["d2"]}}

    def test_day_then_report(self):
        seeds = {"AAA": 3, "BBB": 5, "CCC": 7}
        rng = np.random.default_rng(0)
        protection_config = BookConfig(open_exclusion_ns=0, close_exclusion_ns=0,
                                       decision_spacing_ns=20_000_000)

        def scores(models, raw):
            return {"tree_int8": rng.normal(size=len(raw))}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            split = root / "split.json"
            split.write_text(json.dumps(self.SPLIT))
            models = root / "models"
            models.mkdir()
            (models / "policy.json").write_text(json.dumps(
                {"thresholds": {"tree_int8": 0.0}, "feature_shifts": [0] * 20}))
            tapes = root / "tapes.json"
            tapes.write_text(json.dumps({"symbols": {s: {"tape": t} for s, t in
                                                     (("AAA", "C"), ("BBB", "B"),
                                                      ("CCC", "C"))}}))
            out = root / "out"
            patches = [
                mock.patch.object(itch_fidelity, "load_events",
                                  lambda path: synthetic_day(seed=seeds[Path(path).stem],
                                                             events=6000)),
                mock.patch.object(itch_fidelity, "load_models", lambda path: {}),
                mock.patch.object(itch_fidelity, "model_scores", scores),
                mock.patch.object(itch_fidelity, "load_frozen_protection",
                                  lambda policy, frozen: ((0,) * 20, {}, 0.0)),
                mock.patch.object(itch_fidelity, "tree_student_batch",
                                  lambda artifact, x: rng.normal(size=(len(x), 1))),
                mock.patch.object(itch_fidelity, "build_fidelity_day",
                                  functools.partial(build_fidelity_day, config=SYNTHETIC)),
                mock.patch.object(itch_fidelity, "build_protection_day",
                                  functools.partial(build_protection_day,
                                                    config=protection_config)),
            ]
            for patch in patches:
                patch.start()
            try:
                derived = root / "derived" / "d2"
                derived.mkdir(parents=True)
                for symbol in seeds:
                    (derived / f"{symbol}.npz").write_bytes(b"")
                itch_fidelity.main(["day", str(root / "derived"), "--split", str(split),
                                    "--models", str(models), "--output-dir", str(out)])
                with self.assertRaises(SystemExit):
                    itch_fidelity.main(["day", str(root / "derived"), "--split", str(split),
                                        "--models", str(models), "--day", "d0",
                                        "--output-dir", str(out)])
            finally:
                for patch in patches:
                    patch.stop()
            itch_fidelity.main(["report", "--split", str(split), "--models", str(models),
                                "--tapes", str(tapes), "--output-dir", str(out),
                                "--bootstrap", "200"])
            report = json.loads((out / "report.json").read_text())
            self.assertTrue((out / "headline.csv").exists() and (out / "cells.csv").exists())
            self.assertTrue((out / "run_info.json").exists())
        seen = report["test_seen"]
        self.assertEqual(seen["symbol_days"], 2)
        self.assertEqual(seen["fee_regimes"], [r[0] for r in FEE_REGIMES])
        scenarios = seen["scenarios"]
        base = scenarios["baseline"]["contract"]
        for framework in ("gate_a", "must_complete", "protection"):
            for cells in base[framework].values():
                for bounds in cells.values():
                    for cell in bounds.values():
                        self.assertEqual(cell["vs_baseline"]["mean_diff"], 0.0)
        # F3 changes only the move; F4 only the must-complete saving.
        f3 = scenarios["f3_move_fix"]["contract"]
        self.assertEqual(f3["gate_a"], base["gate_a"])
        self.assertEqual(f3["must_complete"], base["must_complete"])
        self.assertEqual(f3["protection"]["tree_int8_cancel"], base["protection"][
            "tree_int8_cancel"])
        f4 = scenarios["f4_take_latency"]["contract"]
        self.assertEqual(f4["gate_a"], base["gate_a"])
        self.assertEqual(f4["protection"], base["protection"])


if __name__ == "__main__":
    unittest.main()

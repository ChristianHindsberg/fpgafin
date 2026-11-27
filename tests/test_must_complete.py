import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from src.commands import itch_must_complete
from src.data.l3_book import BookConfig
from src.replay.itch_queue_sim import STATUS_REJECTED
from src.research.contract_itch import MAKER_REBATE, ORDER_SHARES, TAKER_FEE
from src.research.itch_dataset import build_symbol_day, realized_value_half
from src.research.must_complete import (
    build_must_complete_day,
    saving_half,
    symbol_day_cell,
    take_cost_half,
)
from tests.itch_fixtures import synthetic_day
from tests.test_itch_pipeline import OPEN, SYM, decode, message, session

DIRECTED = BookConfig(open_exclusion_ns=0, close_exclusion_ns=0, decision_spacing_ns=1)
SYNTHETIC = BookConfig(open_exclusion_ns=0, close_exclusion_ns=0,
                       decision_spacing_ns=5_000_000)
LATENCIES = (100, 1_000)
BID, ASK = 100_000, 100_200          # the directed session's touch: 10.00 / 10.02
DECISION = OPEN + 30                 # the ask add makes the book two-sided: first decision


def directed(body, *, close=True):
    data = build_must_complete_day(decode(session(body, close=close)), symbol=SYM, day="t",
                                   config=DIRECTED, latencies=LATENCIES)
    first = np.flatnonzero(data["decision_ns"] == DECISION)
    # Candidate order per decision: buy join, buy behind, sell join, sell behind.
    return data, int(first[0])


class FormulaTests(unittest.TestCase):
    def test_take_cost_is_half_spread_plus_fee(self):
        # Buy at a 2-tick spread: half-spread 100 price(4) = 200 half units, fee 30 -> 60.
        self.assertEqual(int(take_cost_half(1, BID + ASK, ASK)), 200 + 2 * TAKER_FEE)
        self.assertEqual(int(take_cost_half(-1, BID + ASK, BID)), 200 + 2 * TAKER_FEE)

    def test_partial_fill_mixes_both_legs(self):
        # 40 shares filled at the bid, 60 taken at an ask one tick higher.
        got = int(saving_half(1, BID, BID + ASK, ASK, ASK + 100, 40))
        take = ORDER_SHARES * (200 + 2 * TAKER_FEE)
        post = 40 * (-200 - 2 * MAKER_REBATE) + 60 * (400 + 2 * TAKER_FEE)
        self.assertEqual(got, take - post)

    def test_symbol_day_cell_excludes_uncovered_from_the_mean(self):
        saving = np.array([300, -100, 0, 50])
        uncovered = np.array([False, False, True, False])
        mask = np.array([True, True, True, False])
        self.assertEqual(symbol_day_cell(saving, uncovered, mask), 200 / 3)
        self.assertEqual(symbol_day_cell(saving, uncovered, np.zeros(4, bool)), 0.0)


class DirectedSessionTests(unittest.TestCase):
    def test_full_fill_saves_the_spread_plus_rebate_plus_fee(self):
        # A trade at 9.99 sweeps through our 10.00 bid 200 us after the decision.
        data, i = directed([message("E", DECISION + 200_000, ref=4, shares=100)])
        self.assertEqual((data["side"][i], data["offset"][i], data["price"][i]), (1, 0, BID))
        self.assertEqual(int(data["mid2_0"][i]), BID + ASK)
        self.assertEqual(int(data["far0"][i]), ASK)
        np.testing.assert_array_equal(data["filled"][i], ORDER_SHARES)
        # Per share: take pays half-spread + fee (200 + 60), post earns half-spread +
        # rebate (-200 - 40): the saving is the full spread plus rebate plus fee.
        per_share = 2 * (ASK - BID) + 2 * MAKER_REBATE + 2 * TAKER_FEE
        self.assertEqual(per_share, 500)
        np.testing.assert_array_equal(data["saving_half"][i], ORDER_SHARES * per_share)
        self.assertFalse(data["uncovered"][i].any())

    def test_unfilled_with_unchanged_far_touch_saves_nothing(self):
        # No trade: the whole order is taken at the deadline at the same ask, paying
        # the same half-spread and fee as taking now, and earns no rebate.
        data, i = directed([message("A", DECISION + 500_000_000, ref=9, side="B", shares=100,
                                    symbol=SYM, price=99_800)])
        np.testing.assert_array_equal(data["filled"][i], 0)
        np.testing.assert_array_equal(data["far_deadline"][i], ASK)
        np.testing.assert_array_equal(data["saving_half"][i], 0)

    def test_unfilled_with_far_touch_moving_away_loses_the_drift(self):
        # The ask lifts one tick to 10.03 before the deadline: each share costs
        # 2 * 100 half units more than taking now.
        data, i = directed([
            message("A", DECISION + 400_000_000, ref=9, side="S", shares=100, symbol=SYM,
                    price=100_300),
            message("D", DECISION + 500_000_000, ref=3)])
        np.testing.assert_array_equal(data["far_deadline"][i], ASK + 100)
        np.testing.assert_array_equal(data["saving_half"][i], -ORDER_SHARES * 2 * 100)
        # The sell joining the 10.02 ask rests unfilled and its far touch (the bid) is
        # unchanged, so it saves nothing.
        np.testing.assert_array_equal(data["saving_half"][i + 2], 0)

    def test_untradable_deadline_is_uncovered_and_counted(self):
        # The only ask is deleted: no two-sided book at the deadline.
        data, i = directed([message("D", DECISION + 500_000_000, ref=3)])
        self.assertTrue(data["uncovered"][i].all())
        np.testing.assert_array_equal(data["saving_half"][i], 0)
        mask = np.zeros(data["side"].size, dtype=bool)
        mask[i] = True
        cell = symbol_day_cell(data["saving_half"][:, 0, 1], data["uncovered"][:, 0, 1], mask)
        self.assertEqual(cell, 0.0)
        self.assertEqual(int(data["uncovered"][:, 0, 1].sum()),
                         int((~data["rejected"][:, 0, 1]).sum()))

    def test_deadline_past_the_close_is_uncovered(self):
        data, i = directed([message("S", DECISION + 500_000_000, event="M")], close=False)
        self.assertTrue(data["uncovered"][i].all())
        np.testing.assert_array_equal(data["saving_half"][i], 0)


class SyntheticDayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        events = synthetic_day()
        cls.data = build_must_complete_day(events, symbol="SYN", day="test", config=SYNTHETIC,
                                           latencies=(100, 1_000, 1_000_000))
        cls.reference = build_symbol_day(events, symbol="SYN", day="test", config=SYNTHETIC,
                                         latencies=(100, 1_000, 1_000_000))

    def test_candidates_and_fills_match_the_dataset(self):
        data, ref = self.data, self.reference
        for key in ("raw_features", "side", "offset", "price", "decision_ns", "latencies_ns"):
            np.testing.assert_array_equal(data[key], ref[key])
        np.testing.assert_array_equal(data["filled"], ref["filled"][..., -1])
        np.testing.assert_array_equal(data["status"], ref["status"])
        for li in range(3):
            for bound in range(2):
                np.testing.assert_array_equal(data["gate_a_value_half"][:, li, bound],
                                              realized_value_half(ref, li, bound))

    def test_rejected_save_zero_and_full_fills_save_spread_rebate_fee(self):
        data = self.data
        self.assertEqual(data["saving_half"].shape, data["filled"].shape)
        rejected = data["status"] == STATUS_REJECTED
        np.testing.assert_array_equal(data["rejected"], rejected)
        self.assertTrue(np.all(data["saving_half"][rejected] == 0))
        self.assertFalse(np.any(data["uncovered"] & data["rejected"]))
        full = (data["filled"] == ORDER_SHARES) & ~data["uncovered"]
        self.assertGreater(int(full.sum()), 0)
        side = np.broadcast_to(data["side"][:, None, None], full.shape)
        far0 = np.broadcast_to(data["far0"][:, None, None], full.shape)
        price = np.broadcast_to(data["price"][:, None, None], full.shape)
        expected = ORDER_SHARES * (2 * side * (far0 - price) + 2 * MAKER_REBATE
                                   + 2 * TAKER_FEE)
        np.testing.assert_array_equal(data["saving_half"][full], expected[full])
        unfilled = (data["filled"] == 0) & ~data["uncovered"] & ~data["rejected"]
        drift = 2 * side * (data["far_deadline"] - far0)
        np.testing.assert_array_equal(data["saving_half"][unfilled],
                                      -ORDER_SHARES * drift[unfilled])


class CommandTests(unittest.TestCase):
    SPLIT = {"universe": ["AAA", "BBB", "CCC"], "held_out_symbols": ["CCC"],
             "days": {"train": ["d0"], "validation": ["d1"], "test": ["d2"]}}

    def test_day_then_report(self):
        events = {"AAA": synthetic_day(seed=3), "BBB": synthetic_day(seed=5),
                  "CCC": synthetic_day(seed=7)}

        def build(source, *, symbol, day):
            return build_must_complete_day(source, symbol=symbol, day=day, config=SYNTHETIC)

        def scores(models, raw):
            return {"tree_int8": raw[:, 7].astype(np.int64)}

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "split.json").write_text(json.dumps(self.SPLIT), encoding="utf-8")
            models = tmp / "models"
            models.mkdir()
            (models / "policy.json").write_text(json.dumps(
                {"feature_shifts": [0] * 20, "thresholds": {"tree_int8": 0.0}}),
                encoding="utf-8")
            for symbol in events:
                (tmp / "derived" / "d2").mkdir(parents=True, exist_ok=True)
                (tmp / "derived" / "d2" / f"{symbol}.npz").write_bytes(b"")
            out = tmp / "out"
            common = ["--split", str(tmp / "split.json"), "--models", str(models),
                      "--output-dir", str(out)]
            with mock.patch.object(itch_must_complete, "load_events",
                                   lambda path: events[Path(path).stem]), \
                    mock.patch.object(itch_must_complete, "build_must_complete_day", build), \
                    mock.patch.object(itch_must_complete, "load_models", lambda path: None), \
                    mock.patch.object(itch_must_complete, "model_scores", scores):
                for symbol in events:   # one process per symbol-day
                    itch_must_complete.main(["day", str(tmp / "derived"), "--symbol", symbol,
                                             *common])
                with self.assertRaises(SystemExit):   # only days of the split
                    itch_must_complete.main(["day", str(tmp / "derived"), "--day", "d9",
                                             *common])
                with self.assertRaises(SystemExit):   # held-out symbols are test-only
                    itch_must_complete.main(["day", str(tmp / "derived"), "--day", "d1",
                                             "--symbol", "CCC", *common])
            self.assertEqual(sorted(p.name for p in (out / "components" / "d2").iterdir()),
                             ["AAA.npz", "BBB.npz", "CCC.npz"])
            itch_must_complete.main(["report", "--bootstrap", "200", *common])
            report = json.loads((out / "report.json").read_text(encoding="utf-8"))
            seen, held = report["test_seen"], report["test_held_out"]
            self.assertEqual(seen["keys"], [["AAA", "d2"], ["BBB", "d2"]])
            self.assertEqual(held["symbol_days"], 1)
            policies = set(seen["saving"])
            self.assertTrue({"always_post", "never_post", "oracle", "tree_int8_top5",
                             "tree_int8_top10", "tree_int8_top25",
                             "tree_int8_threshold"} <= policies)
            ref = seen["saving"]["oracle"]["1000"]["pessimistic"]
            always = seen["saving"]["always_post"]["1000"]["pessimistic"]
            never = seen["saving"]["never_post"]["1000"]["pessimistic"]
            self.assertEqual(never["saving_per_candidate_mean"], 0.0)
            self.assertGreaterEqual(ref["saving_per_candidate_mean"],
                                    always["saving_per_candidate_mean"])
            self.assertGreater(ref["saving_per_candidate_mean"], 0)
            self.assertLessEqual(always["ci95_low"], always["saving_per_candidate_mean"])
            self.assertIn("fast_minus_slow", seen["latency_effect"]["always_post"])
            with (out / "saving.csv").open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(list(rows[0]), itch_must_complete.CSV_HEADER)
            # 2 groups x 7 policies x 7 latencies x 2 bounds.
            self.assertEqual(len(rows), 2 * len(policies) * 7 * 2)
            self.assertTrue((out / "curve.png").exists())
            info = json.loads((out / "run_info.json").read_text(encoding="utf-8"))
            self.assertEqual(info["name"], "itch-must-complete")


if __name__ == "__main__":
    unittest.main()

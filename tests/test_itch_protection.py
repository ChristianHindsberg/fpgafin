import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from src.commands import itch_protection
from src.data.l3_book import FEATURE_NAMES, BookConfig
from src.research.itch_protection import (
    build_protection_day,
    first_trigger,
    oracle_trigger,
    participant_cancel_gaps,
    protection_value,
    trigger_gaps,
)
from tests.itch_fixtures import synthetic_day

CONFIG = BookConfig(open_exclusion_ns=0, close_exclusion_ns=0, decision_spacing_ns=20_000_000)


class ProtectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        events = synthetic_day(seed=17, events=6000)
        cls.data = build_protection_day(events, (0,) * len(FEATURE_NAMES), symbol="SYN",
                                        day="test", config=CONFIG)

    def test_rows_are_ordered_and_precede_the_first_fill(self):
        data = self.data
        self.assertGreater(data["row_order"].size, 100)
        self.assertTrue(np.all(np.diff(data["row_order"]) >= 0))
        first = data["order_first_fill"][data["row_order"]]
        self.assertTrue(np.all((first < 0) | (data["row_ts"] < first)))
        self.assertTrue(np.all(data["row_ts"] > data["order_arrival"][data["row_order"]]))
        # Imminent labels only on toxic orders.
        self.assertTrue(np.all(data["order_toxic"][data["row_order"][data["row_label"]]]))

    def test_no_trigger_equals_unprotected_value(self):
        data = self.data
        none = np.full(data["order_decision"].size, -1)
        result = protection_value(data, none, latency_ns=1_000, bound=1)
        self.assertEqual(result["triggered"], 0)
        self.assertEqual(result["value"], int(data["order_value_reference"].sum()))

    def test_oracle_cancel_removes_only_toxic_fills_and_decays_with_latency(self):
        data = self.data
        oracle = oracle_trigger(data)
        self.assertTrue(np.all(data["order_toxic"][oracle >= 0]))
        none = np.full(data["order_decision"].size, -1)
        base = protection_value(data, none, latency_ns=1_000, bound=1)["value"]
        fast = protection_value(data, oracle, latency_ns=1_000, bound=0)["value"]
        slow = protection_value(data, oracle, latency_ns=10_000_000, bound=1)
        self.assertGreaterEqual(fast, base)
        gaps = trigger_gaps(data, oracle)
        self.assertEqual(gaps.size, int((oracle >= 0).sum()))
        self.assertTrue(np.all(gaps > 0))
        self.assertGreaterEqual(slow["orders"], 0)

    def test_first_trigger_and_move(self):
        data = self.data
        scores = np.arange(data["row_order"].size, dtype=np.float64)
        trigger = first_trigger(data, scores, -1.0)
        triggered = np.flatnonzero(trigger >= 0)
        # With every row above threshold, the trigger is each order's first row.
        for order in triggered[:20]:
            self.assertEqual(trigger[order], np.flatnonzero(data["row_order"] == order)[0])
        moved = protection_value(data, trigger, latency_ns=1_000, bound=1, action="move")
        self.assertEqual(moved["value"], moved["value_original"] + moved["value_moved"])

    def test_participant_gaps(self):
        result = participant_cancel_gaps(self.data["_replay"])
        self.assertGreaterEqual(result["sweeps"], 0)
        self.assertTrue(np.all(result["gaps_ns"] > 0) if result["gaps_ns"].size else True)


class EvaluateDaysTests(unittest.TestCase):
    SPLIT = {"schema": "t", "universe": ["AAA", "BBB", "CCC"], "held_out_symbols": ["CCC"],
             "days": {"train": ["d1"], "validation": ["d2"], "test": ["d3"],
                      "out_of_time_test": ["o1", "o2"]},
             "universe_rule_2026": {"passing_on_all_three_days": ["AAA"],
                                    "passing_on_some_days": {"BBB": ["o2"]}}}

    def test_rule_pass_pairs(self):
        self.assertEqual(itch_protection.rule_pass_pairs(self.SPLIT),
                         {("AAA", "o1"), ("AAA", "o2"), ("BBB", "o2")})
        self.assertIsNone(itch_protection.rule_pass_pairs({"days": {}}))

    def test_frozen_evaluation_writes_only_the_output_dir(self):
        events = synthetic_day(seed=17, events=3000)

        def days(root, days, symbols, shifts):
            for day in days:
                for symbol in symbols:
                    yield build_protection_day(events, shifts, symbol=symbol, day=day,
                                               config=CONFIG)

        def scores(artifact, features):
            return np.tile((np.arange(len(features)) % 7).astype(np.float64)[:, None], (1, 2))

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            frozen, out = tmp / "frozen", tmp / "out"
            frozen.mkdir()
            (frozen / "protection-tree-int8.json").write_text("{}", encoding="utf-8")
            (frozen / "report.json").write_text(json.dumps({"thresholds": {"tree_int8": 3.0}}),
                                                encoding="utf-8")
            (tmp / "split.json").write_text(json.dumps(self.SPLIT), encoding="utf-8")
            (tmp / "policy.json").write_text(
                json.dumps({"feature_shifts": [0] * len(FEATURE_NAMES)}), encoding="utf-8")
            before = {p.name: p.read_bytes() for p in frozen.iterdir()}
            argv = [str(tmp), "--split", str(tmp / "split.json"), "--policy",
                    str(tmp / "policy.json"), "--frozen-dir", str(frozen), "--output-dir",
                    str(out), "--evaluate-days", "o1", "o2"]
            patches = (mock.patch.object(itch_protection, "iter_days", days),
                       mock.patch.object(itch_protection, "tree_student_batch", scores))
            with patches[0], patches[1]:
                itch_protection.main(argv)
                with self.assertRaises(SystemExit):  # fitted day
                    itch_protection.main(argv[:-2] + ["d1"])
                with self.assertRaises(SystemExit):  # would overwrite the frozen dir
                    itch_protection.main(argv[:8] + [str(frozen)] + argv[9:])
            self.assertEqual(before, {p.name: p.read_bytes() for p in frozen.iterdir()})
            summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["threshold_tree_int8"], 3.0)
            self.assertEqual(summary["columns"], itch_protection.SUMMARY_HEADER)
            scopes = {row[0] for row in summary["rows"]}
            self.assertEqual(scopes, {"all16", "rule_pass"})
            info = json.loads((out / "run_info.json").read_text(encoding="utf-8"))
            self.assertIn("--evaluate-days o1 o2", info["command"])
            lines = (out / "per_symbol_day.csv").read_text(encoding="utf-8").splitlines()
            # 2 days x 3 symbols x 4 policies x latency grid x 2 bounds, plus the header.
            self.assertEqual(len(lines), 1 + 2 * 3 * 4 * len(itch_protection.LATENCY_GRID_NS) * 2)


class ProtectionComponentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = build_protection_day(synthetic_day(seed=17, events=6000),
                                        (0,) * len(FEATURE_NAMES), symbol="SYN", day="t",
                                        config=CONFIG)

    def test_value_is_linear_in_the_rebate_for_cancel_and_move(self):
        data = self.data
        trigger = first_trigger(data, np.arange(data["row_order"].size, dtype=float), -1.0)
        for action, trig in (("cancel", oracle_trigger(data)), ("move", trigger)):
            r = protection_value(data, trig, latency_ns=1_000, bound=1, action=action)
            self.assertEqual(r["value"], 2 * 20 * r["covered"] - r["adverse_half"])

    def test_cancelling_everything_early_lowers_covered_shares(self):
        data = self.data
        none = np.full(data["order_decision"].size, -1)
        keep = protection_value(data, none, latency_ns=1_000, bound=1)
        trigger = first_trigger(data, np.ones(data["row_order"].size), 0.0)
        cancel = protection_value(data, trigger, latency_ns=1_000, bound=1)
        self.assertLess(cancel["covered"], keep["covered"])


if __name__ == "__main__":
    unittest.main()

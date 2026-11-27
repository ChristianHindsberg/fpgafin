"""T70: the frozen saving model on fresh days (guard, day-level verdict, command)."""

import csv
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

from src.commands import itch_saving_fidelity as fid
from src.commands import itch_saving_fresh as cmd
from src.commands import itch_saving_oot as oot
from src.research import day_stats as ds
from src.research import saving_fresh as sf
from src.research.contract_itch import TICK
from tests.test_itch_pipeline import SYM, message
from tests.test_saving_fidelity import SPLIT, component
from tests.test_sim_fidelity import BASE, directed_replay, event_at


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.book = directed_replay([
            message("X", BASE + 1_000, ref=3, shares=140),     # ask 10.02 x 60
            message("A", BASE + 2_000, ref=9, side="S", shares=100, symbol=SYM,
                    price=100_300),
        ])
        self.k = event_at(self.book, BASE + 2_000)

    def test_guard_fails_only_when_the_far_side_cannot_fill(self):
        # Asks: 60 at 10.02 and 100 at 10.03, so 100 shares fit and 500 do not.
        np.testing.assert_array_equal(
            sf.guard_fails(self.book, [self.k, self.k], [1, -1], tick=TICK), [False, False])
        self.assertTrue(sf.guard_fails(self.book, [self.k], [1], shares=500, tick=TICK)[0])
        # A one-level probe sees only the 60 shares at the touch.
        self.assertTrue(sf.guard_fails(self.book, [self.k], [1], tick=TICK, max_levels=1)[0])

    def test_guarded_posts_where_the_guard_fails(self):
        post = np.array([True, False, False, True])
        fails = np.array([False, True, False, True])
        np.testing.assert_array_equal(sf.guarded(post, fails), [True, True, False, True])


class VerdictTests(unittest.TestCase):
    def summary(self, means):
        values = {f"d{i}": np.array([m, m]) for i, m in enumerate(means)}
        weights = {d: np.array([1, 3]) for d in values}
        return ds.day_summary(values, weights, resamples=100)

    def test_day_summary_counts_positive_days(self):
        out = self.summary([10.0, -2.0, 4.0, 8.0])
        self.assertAlmostEqual(out["mean_of_day_means"], 5.0)
        self.assertEqual((out["positive_days"], out["days"]), (3, 4))
        self.assertAlmostEqual(out["positive_day_share"], 0.75)
        for key in ("median", "weighted_mean", "day_mean_t_ci95_low", "p_sign_flip"):
            self.assertIn(key, out)

    def test_verdicts(self):
        self.assertEqual(sf.verdict(self.summary([10.0, -2.0, 4.0, 8.0]),
                                    expected_days=4)["status"], "confirmed")
        two = sf.verdict(self.summary([10.0, -2.0, -4.0, 8.0]), expected_days=4)
        self.assertEqual(two["status"], "not confirmed")
        self.assertEqual(two["failing"], ["positive on fewer than 75% of the fresh days"])
        self.assertEqual(sf.verdict(self.summary([1.0, -5.0, 1.0, 1.0]),
                                    expected_days=4)["status"], "refuted")
        self.assertEqual(sf.verdict({"n": 0}, expected_days=4)["status"], "no data")

    def test_a_missing_day_counts_against_the_verdict(self):
        # 3 of 3 scored days are positive, but the test was fixed on 4 days.
        out = sf.verdict(self.summary([10.0, 4.0, 8.0]), expected_days=4)
        self.assertEqual(out["status"], "not confirmed")
        self.assertEqual(out["failing"], ["1 of 4 days missing"])

    def test_pooled_verdict_needs_the_interval_above_zero(self):
        tight = self.summary([10.0, 11.0, 9.0, 10.0, 12.0, 10.0, 9.0])
        self.assertEqual(sf.pooled_verdict(tight, expected_days=7)["status"], "confirmed")
        wide = sf.pooled_verdict(self.summary([30.0, 1.0, 1.0, 1.0, -20.0, 1.0, 1.0]),
                                 expected_days=7)
        self.assertEqual(wide["status"], "not confirmed")
        self.assertIn("t interval over the day means reaches 0", wide["failing"])

    def test_symbol_interval_verdict_reads_the_symbol_days_of_one_day(self):
        one = {"d0": np.array([10.0, 11.0, 9.0, 12.0])}
        tight = ds.day_summary(one, {"d0": np.ones(4)}, resamples=100)
        out = sf.symbol_interval_verdict(tight, expected_days=1)
        self.assertEqual((out["status"], out["symbol_days"]), ("confirmed", 4))
        wide = ds.day_summary({"d0": np.array([40.0, -30.0, 1.0, 2.0])}, {"d0": np.ones(4)},
                              resamples=100)
        self.assertEqual(sf.symbol_interval_verdict(wide, expected_days=1)["failing"],
                         ["t interval over the symbol-days reaches 0"])
        self.assertEqual(sf.symbol_interval_verdict({"n": 0}, expected_days=1)["status"],
                         "no data")



class CommandTests(unittest.TestCase):
    def test_models_day_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "split.json").write_text(json.dumps(SPLIT), encoding="utf-8")
            report_split = {**SPLIT, "universe": SPLIT["universe"] + ["CETX"]}
            (tmp / "report-split.json").write_text(json.dumps(report_split), encoding="utf-8")
            base = tmp / "base"
            base.mkdir()
            (base / "policy.json").write_text(json.dumps({"feature_shifts": [0] * 20}),
                                              encoding="utf-8")
            t65, out = tmp / "t65", tmp / "out"
            days = {"d0": ["AAA", "BBB", "CCC"], "d1": ["AAA", "BBB", "CCC"],
                    "2021-07-13": ["AAA", "DDD", "ZZZ"], "2019-12-30": ["BBB", "CETX"]}
            seed = 0
            for day, symbols in days.items():
                for symbol in symbols:
                    seed += 1
                    folder = (t65 if day.startswith("d") else out) / "components" / day
                    folder.mkdir(parents=True, exist_ok=True)
                    np.savez_compressed(folder / f"{symbol}.npz",
                                        **component(symbol, day, seed=seed))
            fid.main(["train", "--models", str(base), "--teacher-iterations", "10",
                      "--split", str(tmp / "split.json"), "--output-dir", str(t65),
                      "--fit", "f2f4__contract", "--fit", "f2f4__cap10_rebate8"])
            oot.main(["models", "--source", str(t65 / "models"), "--output-dir", str(out)])

            def build(events, *, symbol, day, shortfall_ticks, routes=()):
                self.assertEqual(shortfall_ticks, 1)
                self.assertEqual(list(routes), [])          # no --route: single venue
                with np.load(out / "components" / day / f"{symbol}.npz") as data:
                    built = {k: data[k] for k in data.files}
                built["walk"] = json.loads(str(built["walk"]))  # a dict, as the real build
                built["decision_rows"] = np.arange(built["raw_features"].shape[0])
                built["_replay"] = SimpleNamespace(symbol=symbol)
                return built

            def guard(replay, rows, side):
                return (rows % 2 == 0) if replay.symbol == "CETX" else np.zeros(rows.size, bool)

            with mock.patch.object(fid, "load_events", lambda path: None), \
                    mock.patch.object(fid, "build_fidelity_day", build), \
                    mock.patch.object(sf, "guard_fails", guard):
                for day in ("2021-07-13", "2019-12-30"):
                    cmd.main(["day", str(tmp / "derived"), "--day", day,
                              "--output-dir", str(out)])
            with np.load(out / "extras" / "2019-12-30" / "CETX.npz") as data:
                self.assertEqual(int(data["guard_fails"].sum()), 200)
            common = ["--split", str(tmp / "report-split.json"), "--output-dir", str(out),
                      "--bootstrap", "100", "--day", "2021-07-13", "--day", "2019-12-30"]
            with self.assertRaises(SystemExit):        # not the frozen T65 fit
                cmd.main(["report", *common])
            with mock.patch.object(oot, "FROZEN_T65_SHA256", {}):
                cmd.main(["report", *common])
            report = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(set(report["verdicts"]), {"primary", "secondary_guard"})
            # Two of T70's four days: not a pre-registered day set.
            self.assertIsNone(report["preregistration"])
            self.assertFalse(report["routed_takes"])            # no --route in the day stage
            self.assertEqual(report["verdicts"]["primary"]["status"], "exploratory")
            self.assertIn("criteria_status", report["verdicts"]["primary"])
            groups = report["groups"]
            self.assertEqual(groups["all"]["symbol_days"], 5)
            self.assertEqual(groups["primary"]["symbol_days"], 4)     # ZZZ is new
            self.assertEqual(groups["primary_no_cetx"]["symbol_days"], 3)
            primary = groups["primary"]["gain"]["short_k0.5"]
            self.assertEqual(primary[cmd.MODEL]["days"], 2)
            self.assertIn("mean_of_day_means", primary[cmd.MODEL])
            # The guard changes only CETX, where it fails on half the candidates.
            no_cetx = groups["primary_no_cetx"]["gain"]["short_k0.5"]
            self.assertAlmostEqual(no_cetx[cmd.MODEL]["mean"],
                                   no_cetx[f"{cmd.MODEL}_guard"]["mean"])
            self.assertGreaterEqual(groups["primary"]["post_rate"][f"{cmd.MODEL}_guard"],
                                    groups["primary"]["post_rate"][cmd.MODEL])
            # The shortfall saving equals the walk here; the haircut moves the gain.
            self.assertAlmostEqual(groups["primary"]["gain"]["short"][cmd.MODEL]["mean"],
                                   groups["primary"]["gain"]["walk"][cmd.MODEL]["mean"])
            self.assertNotAlmostEqual(primary[cmd.MODEL]["mean"],
                                      groups["primary"]["gain"]["short"][cmd.MODEL]["mean"])
            self.assertEqual(report["checks"]["changed_by_shortfall"], [])
            with (out / "gains.csv").open(encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 5 * len(sf.SCENARIOS) * len(cmd.POLICIES))
            info = json.loads((out / "run_info.json").read_text(encoding="utf-8"))
            self.assertIn("confirms_if", json.dumps(info))


if __name__ == "__main__":
    unittest.main()

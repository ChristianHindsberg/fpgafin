"""T66: the frozen saving model out of time (synthetic, seconds)."""

import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from src.commands import itch_saving_fidelity as fid
from src.commands import itch_saving_oot as oot
from src.research import day_stats, saving_oot
from tests.test_saving_fidelity import SPLIT, component


class CalculationTests(unittest.TestCase):
    def test_period_and_status(self):
        self.assertEqual(saving_oot.period_of("2026-05-15"), "2026")
        self.assertEqual(saving_oot.period_of("2019-03-27"), "2019-2021")
        self.assertEqual(saving_oot.period_of("2021-08-13"), "2019-2021")
        self.assertEqual(saving_oot.period_of("2025-12-12"), "other")
        self.assertEqual(saving_oot.symbol_status("AAA", SPLIT), "trained")
        self.assertEqual(saving_oot.symbol_status("DDD", SPLIT), "held_out_v1")
        self.assertEqual(saving_oot.symbol_status("ZZZ", SPLIT), "new")

    def test_pooled_gain_weights_symbol_days_and_clusters_days(self):
        gains = {"a": [1.0, 2.0, 3.0], "b": [5.0], "c": []}
        out = day_stats.pooled_gain(gains, resamples=200)
        self.assertEqual(out["n"], 4)
        self.assertEqual(out["days"], 2)
        self.assertAlmostEqual(out["mean"], 11.0 / 4)
        self.assertEqual(out["day_means"], {"a": 2.0, "b": 5.0})
        self.assertAlmostEqual(out["positive_share"], 1.0)
        # Resampling two days: every draw pools day a, day b or both.
        self.assertGreaterEqual(out["day_ci95_low"], 2.0)
        self.assertLessEqual(out["day_ci95_high"], 5.0)
        self.assertLess(out["day_mean_t_ci95_low"], 2.0)

    def test_verdict(self):
        base = {"n": 10, "mean": 1.0, "day_ci95_low": 0.1, "positive_share": 0.8}
        self.assertEqual(saving_oot.verdict(base)["status"], "confirmed")
        self.assertEqual(saving_oot.verdict({**base, "positive_share": 0.6})["status"],
                         "not confirmed")
        got = saving_oot.verdict({**base, "day_ci95_low": -0.1})
        self.assertEqual(got["failing"], ["day-clustered 95% interval includes zero"])
        self.assertEqual(saving_oot.verdict({**base, "mean": 0.0})["status"], "refuted")
        self.assertEqual(saving_oot.verdict({"n": 0})["status"], "no data")

    def test_retention(self):
        self.assertAlmostEqual(saving_oot.retention(9.0, 10.0), 0.9)
        self.assertIsNone(saving_oot.retention(1.0, 0.0))


def save_component(folder, symbol, day, seed, *, uncovered=False):
    data = component(symbol, day, seed=seed)
    if uncovered:
        data["uncovered"][:] = True
    folder.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(folder / f"{symbol}.npz", **data)


class CommandTests(unittest.TestCase):
    @mock.patch.object(oot, "FROZEN_T65_SHA256", {})  # synthetic models
    def test_models_and_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "split.json").write_text(json.dumps(SPLIT), encoding="utf-8")
            base = tmp / "base"
            base.mkdir()
            (base / "policy.json").write_text(json.dumps({"feature_shifts": [0] * 20}),
                                              encoding="utf-8")
            t65 = tmp / "t65"
            seed = 0
            for day in ("d0", "d1"):
                for symbol in fid.symbols_for(SPLIT, day):
                    seed += 1
                    save_component(t65 / "components" / day, symbol, day, seed)
            fid.main(["train", "--models", str(base), "--teacher-iterations", "10",
                      "--split", str(tmp / "split.json"), "--output-dir", str(t65),
                      "--fit", "f2f4__contract", "--fit", "f2f4__cap10_rebate8"])
            out = tmp / "out"
            oot.main(["models", "--source", str(t65 / "models"), "--output-dir", str(out)])
            hashes = json.loads((out / "models" / "hashes.json").read_text(encoding="utf-8"))
            self.assertEqual(len(hashes["sha256"]), 6)
            days = {"2026-05-15": ["AAA", "DDD"], "2019-03-27": ["AAA", "ZZZ", "YYY"]}
            for day, symbols in days.items():
                for symbol in symbols:
                    seed += 1
                    save_component(out / "components" / day, symbol, day, seed)
            save_component(out / "components" / "2019-03-27", "EMPTY", "2019-03-27", 99,
                           uncovered=True)
            oot.main(["report", "--split", str(tmp / "split.json"), "--output-dir", str(out),
                      "--bootstrap", "100", *[a for d in days for a in ("--day", d)]])
            report = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["excluded_symbol_days"], [["2019-03-27", "EMPTY"]])
            self.assertEqual(report["symbols"]["2019-03-27"]["ZZZ"], "new")
            self.assertEqual(report["symbols"]["2026-05-15"]["DDD"], "held_out_v1")
            primary = report["fits"]["f2f4__contract"]["all"]["saving_teacher_zero"]
            self.assertEqual(primary["gain"]["n"], 5)
            self.assertEqual(primary["gain"]["days"], 2)
            self.assertGreater(primary["gain"]["mean"], 0)
            self.assertAlmostEqual(primary["breakdown"]["gain"], primary["gain"]["mean"])
            # Two of T66's six days: computed as usual, labelled exploratory.
            self.assertIsNone(report["preregistration"])
            self.assertEqual(report["verdict"]["status"], "exploratory")
            self.assertIn(report["verdict"]["criteria_status"], ("confirmed", "not confirmed"))
            self.assertEqual(report["fits"]["f2f4__contract"]["2026"]["saving_teacher_zero"]
                             ["gain"]["n"], 2)
            with (out / "gains.csv").open(encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 5 * len(oot.FITS) * len(fid.POLICIES))
            with (out / "curve.csv").open(encoding="utf-8") as handle:
                curve = list(csv.DictReader(handle))
            self.assertEqual({r["latency_ns"] for r in curve},
                             {"100", "1000", "30000", "10000000"})
            info = json.loads((out / "run_info.json").read_text(encoding="utf-8"))
            self.assertEqual(info["models"]["sha256"], hashes["sha256"])
            # A changed model file is refused.
            (out / "models" / "f2f4__contract" / "saving-policy.json").write_text(
                "{}", encoding="utf-8")
            with self.assertRaises(SystemExit):
                oot.main(["report", "--split", str(tmp / "split.json"), "--output-dir",
                          str(out), "--day", "2026-05-15"])


if __name__ == "__main__":
    unittest.main()

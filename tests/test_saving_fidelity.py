"""T65: the saving model under simulator fidelity and fee regimes (synthetic, seconds)."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from src.commands import itch_saving_fidelity as fid
from src.research.must_complete import symbol_day_cell
from src.research.must_complete_saving import gain_check, gain_decomposition, regime_saving
from src.research.sim_fidelity import LATENCIES_NS

SPLIT = {"universe": ["AAA", "BBB", "CCC", "DDD"], "held_out_symbols": ["DDD"],
         "days": {"train": ["d0"], "validation": ["d1"], "test": ["d2"]}}
TAPES = {"schema": "itch-listing-tapes-v1",
         "symbols": {s: {"market_category": "Q", "tape": "C"} for s in SPLIT["universe"]}}


def component(symbol, day, *, rows=400, seed=0):
    rng = np.random.default_rng(seed)
    raw = rng.integers(-100, 101, size=(rows, 20)).astype(np.int64)
    cells = (rows, len(LATENCIES_NS), 2)
    base = np.where(raw[:, 0] > 0, 20_000, -20_000) + rng.integers(-3_000, 3_001, rows)
    saving = np.broadcast_to(base[:, None, None], cells).astype(np.int64).copy()
    filled = np.broadcast_to(np.where(raw[:, 1] > 0, 100, 0)[:, None, None], cells).copy()
    uncovered = np.zeros(cells, dtype=bool)
    uncovered[:3] = True
    saving[uncovered] = 0
    walk = {label: {"take_now_short": 0, "cells": int((~uncovered).sum()),
                    "take_now_levels_mean": 1.2} for label in ("base", "sweep")}
    return {"symbol": np.asarray(symbol), "day": np.asarray(day),
            "walk": np.asarray(json.dumps(walk)),
            "latencies_ns": np.asarray(LATENCIES_NS, dtype=np.int64),
            "side": np.where(rng.random(rows) > 0.5, 1, -1),
            "raw_features": raw, "uncovered": uncovered,
            "rejected": np.zeros(cells, dtype=bool),
            "saving_base": saving, "saving_walk_base": saving - 1_000,
            "saving_sweep": saving, "saving_walk_sweep": saving - 2_000,
            "filled_base": filled, "filled_sweep": filled // 2}


class CalculationTests(unittest.TestCase):
    def test_regime_saving_is_linear_in_the_fees(self):
        saving = np.array([1_000, -500, 0])
        filled = np.array([100, 0, 40])
        covered = np.array([True, True, False])
        got = regime_saving(saving, filled, covered, 20, 16)
        np.testing.assert_array_equal(got, [1_000 + 100 * (36 - 100), -500, 0])
        np.testing.assert_array_equal(regime_saving(saving, filled, covered, 60, 40),
                                      [1_000, -500, 0])

    def test_breakdown_adds_up_to_the_gain(self):
        rng = np.random.default_rng(1)
        saving = rng.integers(-1_000, 1_001, 200)
        covered = rng.random(200) > 0.1
        mask = rng.random(200) > 0.4
        parts = gain_decomposition(saving, covered, mask)
        gain = (symbol_day_cell(saving, ~covered, mask)
                - symbol_day_cell(saving, ~covered, np.ones(200, bool)))
        self.assertAlmostEqual(parts["gain"], gain)
        self.assertAlmostEqual(parts["avoided_loss"] - parts["forgone_saving"], gain)
        self.assertAlmostEqual(parts["posted_saving"], symbol_day_cell(saving, ~covered, mask))

    def test_gain_check(self):
        good = gain_check([100, 120, 90, 110], [5, 6, -1, 4], resamples=200)
        self.assertTrue(good["passes"])
        self.assertFalse(good["refutes"])
        self.assertEqual(good["held_out_positive"], 3)
        self.assertGreater(good["seen"]["t_ci95_low"], 0)
        few = gain_check([100, 120, 90, 110], [5, -6, -1, 4], resamples=200)
        self.assertFalse(few["passes"])
        bad = gain_check([-100, 20, -90, 10], [5, 6, 1, 4], resamples=200)
        self.assertTrue(bad["refutes"])
        self.assertFalse(bad["passes"])


class CommandTests(unittest.TestCase):
    def test_symbols_for(self):
        self.assertEqual(fid.symbols_for(SPLIT, "d0"), ["AAA", "BBB", "CCC"])
        self.assertEqual(fid.symbols_for(SPLIT, "d2"), SPLIT["universe"])
        self.assertEqual(fid.symbols_for(SPLIT, "2025-11-28"), SPLIT["universe"])
        with self.assertRaises(SystemExit):
            fid.symbols_for(SPLIT, "d1", ["DDD"])

    def test_fits_need_every_tape_for_the_default(self):
        names = [fid.fit_name(v, r) for v, r in fid.available_fits({}, SPLIT["universe"])]
        self.assertNotIn("f2f4__tape_default", names)
        self.assertIn("baseline__contract", names)
        tapes = {s: "C" for s in SPLIT["universe"]}
        self.assertEqual(len(fid.available_fits(tapes, SPLIT["universe"])), len(fid.FITS))

    def test_day_train_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "split.json").write_text(json.dumps(SPLIT), encoding="utf-8")
            (tmp / "tapes.json").write_text(json.dumps(TAPES), encoding="utf-8")
            models = tmp / "models"
            models.mkdir()
            (models / "policy.json").write_text(json.dumps({"feature_shifts": [0] * 20}),
                                                encoding="utf-8")
            out = tmp / "out"
            seed = [0]

            def build(events, *, symbol, day):
                seed[0] += 1
                data = component(symbol, day, seed=seed[0])
                data["walk"] = json.loads(str(data["walk"]))
                return data

            for day in ("d0", "d1", "d2", "x9"):
                for symbol in fid.symbols_for(SPLIT, day):
                    (tmp / "derived" / day).mkdir(parents=True, exist_ok=True)
                    (tmp / "derived" / day / f"{symbol}.npz").write_bytes(b"")
            with mock.patch.object(fid, "load_events", lambda path: None), \
                    mock.patch.object(fid, "build_fidelity_day", build):
                for day in ("d0", "d1", "d2", "x9"):
                    fid.main(["day", str(tmp / "derived"), "--day", day, "--split",
                              str(tmp / "split.json"), "--output-dir", str(out)])
            self.assertEqual(len(list((out / "components" / "d0").iterdir())), 3)
            self.assertEqual(len(list((out / "components" / "x9").iterdir())), 4)
            common = ["--split", str(tmp / "split.json"), "--output-dir", str(out),
                      "--tapes", str(tmp / "tapes.json")]
            fid.main(["train", "--models", str(models), "--teacher-iterations", "10",
                      *common])
            fits = json.loads((out / "models" / "fits.json").read_text(encoding="utf-8"))
            self.assertEqual(len(fits["fits"]), len(fid.FITS))
            self.assertEqual(fits["skipped"], [])
            fid.main(["report", "--day", "d2", "--day", "x9", "--bootstrap", "100",
                      "--frozen", str(out / "models" / "baseline__contract"), *common])
            report = json.loads((out / "report.json").read_text(encoding="utf-8"))
            seen = report["results"]["d2"]["seen"]
            self.assertEqual(seen["keys"], [["AAA", "d2"], ["BBB", "d2"], ["CCC", "d2"]])
            self.assertEqual(seen["walk"]["base"]["take_now_short"], 0)
            scenario = seen["scenarios"]["f2f4__contract"]
            primary = scenario["retrained"]["saving_teacher_zero"]
            self.assertGreater(primary["gain"]["mean"], 0)
            self.assertAlmostEqual(primary["breakdown"]["gain"], primary["gain"]["mean"])
            self.assertIn(fid.FROZEN, scenario)
            # The frozen baseline model under the baseline scenario is the retrained one.
            base = seen["scenarios"]["baseline__contract"]
            self.assertEqual(base["retrained"]["saving_teacher_zero"]["gain"],
                             base[fid.FROZEN]["saving_teacher_zero"]["gain"])
            # F2+F4 lowers always-post by 2,000 per covered candidate here.
            always_base = np.mean(base["retrained"]["always_post"]["per_symbol_day_ref"])
            always_f = np.mean(scenario["retrained"]["always_post"]["per_symbol_day_ref"])
            self.assertAlmostEqual(always_base - always_f, 2_000)
            checks = report["predictions"]["checks"]
            self.assertEqual(set(checks), {"d2", "x9"})
            self.assertEqual(set(checks["d2"]), {"f2f4__contract", "f2f4__cap10_rebate8"})
            # Synthetic days d2 and x9 are not T65's sealed days: the checks are computed,
            # but the summary must not claim a verdict on days it did not see.
            summary = report["predictions"]["summary"]
            self.assertIn(summary["status"], ("incomplete", "refuted"))
            self.assertIn(["2025-12-12", "f2f4__contract"], summary["missing"])
            rows = (out / "gains.csv").read_text(encoding="utf-8").splitlines()
            # 2 days x 2 groups x 7 fits x 2 models x 4 policies, plus the header.
            self.assertEqual(len(rows), 1 + 2 * 2 * len(fid.FITS) * 2 * 4)
            info = json.loads((out / "run_info.json").read_text(encoding="utf-8"))
            self.assertEqual(info["name"], "t65-saving-fidelity")


if __name__ == "__main__":
    unittest.main()

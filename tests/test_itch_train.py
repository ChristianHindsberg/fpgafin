"""End-to-end ``itch_train.run`` on synthetic symbol-days, with the value teachers."""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from src.commands import itch_train
from src.commands.itch_dataset import save_dataset
from src.data.l3_book import BookConfig
from src.research.contract_itch import REFERENCE_BOUND
from src.research.itch_dataset import build_symbol_day, realized_value_half
from src.research.itch_models import (
    RANKING_FRACTIONS,
    fit_value_teacher,
    ranking_differences,
    value_teacher_score,
)
from tests.itch_fixtures import synthetic_day

CONFIG = BookConfig(open_exclusion_ns=0, close_exclusion_ns=0, decision_spacing_ns=2_000_000)
LATENCIES = (100, 1_000, 30_000)
DAYS = {"train": ["d1", "d2"], "validation": ["d3"], "test": ["d4"]}
SEEN = ["AAA", "BBB"]
HELD_OUT = ["CCC"]
VALUE_MODELS = ("value_classifier", "value_regressor")


def write_datasets(root):
    seed = 100
    for split, days in DAYS.items():
        symbols = SEEN + HELD_OUT if split == "test" else SEEN
        for day in days:
            (root / day).mkdir(parents=True)
            for symbol in symbols:
                seed += 1
                data = build_symbol_day(synthetic_day(seed=seed, events=3_000), symbol=symbol,
                                        day=day, config=CONFIG, latencies=LATENCIES)
                save_dataset(data, root / day / f"{symbol}.npz")
    split = {"universe": SEEN + HELD_OUT, "held_out_symbols": HELD_OUT, "days": DAYS}
    (root / "split.json").write_text(json.dumps(split))


class ValueTeacherTests(unittest.TestCase):
    def test_fit_on_observed_rows_and_score(self):
        rng = np.random.default_rng(3)
        x = rng.integers(-128, 128, (600, 20)).astype(np.int8)
        value = np.where(x[:, 0] > 20, 50.0, np.where(x[:, 0] < -20, -30.0, 0.0))
        observed = rng.random(600) < 0.8
        train = {"x": x, "fill_observed": observed, "value": value}
        classifier = fit_value_teacher(train, kind="classifier", max_iter=20)
        regressor = fit_value_teacher(train, kind="regressor", max_iter=20)
        self.assertEqual(classifier["model"].n_features_in_, 20)
        good, bad = x[:, 0] > 40, x[:, 0] < -40
        for model in (classifier, regressor):
            score = value_teacher_score(model, x)
            self.assertEqual(score.shape, (600,))
            self.assertGreater(score[good].mean(), score[bad].mean())
        probability = value_teacher_score(classifier, x)
        self.assertTrue(np.all((probability >= 0) & (probability <= 1)))
        with self.assertRaises(ValueError):
            fit_value_teacher(train, kind="ranker")

    def test_ranking_differences_are_paired_per_symbol_day(self):
        keys = [["A", "d"], ["B", "d"], ["C", "d"]]

        def cell(values):
            return {"posted_fraction": 0.1, "per_symbol_day": {
                "keys": keys, "latency_ns": 1000, "bound": "pessimistic", "value": values,
                "random_same_rate": [0.0] * 3}}
        ranking = {"teacher": {"0.1": cell([1.0, 2.0, 3.0])},
                   "value_regressor": {"0.1": cell([2.0, 4.0, 3.0])}}
        out = ranking_differences(ranking, ["value_regressor"])["value_regressor"]["0.1"]
        self.assertEqual(out["n"], 3)
        self.assertAlmostEqual(out["mean_diff"], 1.0)
        self.assertEqual(out["baseline"], "teacher")
        self.assertLessEqual(out["ci95_low"], out["mean_diff"])
        self.assertGreaterEqual(out["ci95_high"], out["mean_diff"])
        ranking["teacher"]["0.1"]["per_symbol_day"] = {
            **ranking["teacher"]["0.1"]["per_symbol_day"], "keys": keys[::-1]}
        with self.assertRaises(ValueError):
            ranking_differences(ranking, ["value_regressor"])


class TrainRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        root = Path(cls.directory.name)
        write_datasets(root / "datasets")
        cls.root = root
        cls.report = itch_train.run(root / "datasets", root / "datasets" / "split.json",
                                    root / "models", teacher_iterations=15,
                                    value_teachers=True)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_value_teachers_are_policies_with_thresholds_and_rankings(self):
        report = self.report
        for name in VALUE_MODELS:
            self.assertIn(name, report["thresholds"])
            for label in ("test_seen", "test_held_out"):
                section = report[label]
                self.assertIn(name, section["curve"])
                self.assertIn(name, section["posted_fraction"])
                self.assertEqual(set(section["ranking"][name]),
                                 {str(f) for f in RANKING_FRACTIONS})
                # No fill or markout head, so no prediction metrics.
                self.assertNotIn(name, section["prediction_metrics"])

    def test_ranking_differences_match_per_symbol_day_values(self):
        for label, days in (("test_seen", len(SEEN)), ("test_held_out", len(HELD_OUT))):
            section = self.report[label]
            differences = section["ranking_differences"]
            self.assertEqual(set(differences), set(VALUE_MODELS))
            for name in VALUE_MODELS:
                for fraction, row in differences[name].items():
                    a = section["ranking"][name][fraction]["per_symbol_day"]["value"]
                    b = section["ranking"]["teacher"][fraction]["per_symbol_day"]["value"]
                    self.assertEqual(row["n"], days)
                    self.assertAlmostEqual(row["mean_diff"], float(np.mean(np.subtract(a, b))))
                    self.assertEqual(row["latency_ns"], 1_000)
                    self.assertEqual(row["bound"], "pessimistic")
                    self.assertLessEqual(row["ci95_low"], row["ci95_high"])

    def test_report_and_saved_models(self):
        stored = json.loads((self.root / "models" / "report.json").read_text())
        self.assertIn("ranking_differences", stored["test_seen"])
        policy = json.loads((self.root / "models" / "policy.json").read_text())
        self.assertIn("value_regressor", policy["thresholds"])
        # Re-evaluating the saved models reproduces every stored number.
        itch_train.evaluate_saved(self.root / "datasets", self.root / "datasets" / "split.json",
                                  self.root / "models")

    def test_evaluate_days_uses_the_frozen_models_only(self):
        models = self.root / "models"
        before = (models / "report.json").read_bytes()
        out = self.root / "sealed" / "gate_a.json"
        itch_train.main([str(self.root / "datasets"), "--split",
                         str(self.root / "datasets" / "split.json"), "--output-dir",
                         str(models), "--evaluate-only", "--days", "d4",
                         "--evaluation-output", str(out)])
        result = json.loads(out.read_text())
        self.assertEqual((models / "report.json").read_bytes(), before)
        self.assertTrue((out.parent / "run_info.json").exists())
        # On the sealed day itself the frozen evaluation reproduces the stored sections.
        stored = json.loads(before)
        for label in ("test_seen", "test_held_out"):
            self.assertEqual(result["pooled"][label]["prediction_metrics"],
                             json.loads(json.dumps(stored[label]["prediction_metrics"])))
        with self.assertRaises(SystemExit):
            itch_train.evaluate_days(self.root / "datasets",
                                     self.root / "datasets" / "split.json", models, ["d1"],
                                     self.root / "sealed" / "bad.json")
        with self.assertRaises(SystemExit):
            itch_train.evaluate_days(self.root / "datasets",
                                     self.root / "datasets" / "split.json", models, ["d4"],
                                     models / "report.json")

    def test_value_labels_come_from_the_reference_cell(self):
        data = itch_train.load_sets(self.root / "datasets", ["d1"], ["AAA"])[0]
        index = list(data["latencies_ns"]).index(1_000)
        np.testing.assert_array_equal(itch_train._reference_value([data], index),
                                      realized_value_half(data, index, REFERENCE_BOUND))


if __name__ == "__main__":
    unittest.main()

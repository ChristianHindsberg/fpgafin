"""T62: a model trained on the must-complete saving label (synthetic data, seconds)."""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from src.commands import itch_must_complete
from src.deployment.tree import tree_head_reference
from src.research.contract_itch import LATENCY_GRID_NS, quantize_features
from src.research.must_complete_saving import (
    STUDENT,
    TEACHER,
    distill_saving_tree,
    fit_saving_teacher,
    h1_verdict,
    reference_cell,
    saving_policy_masks,
    saving_teacher_score,
    saving_tree_score,
    training_arrays,
)

SPLIT = {"universe": ["AAA", "BBB", "CCC", "DDD"], "held_out_symbols": ["DDD"],
         "days": {"train": ["d0", "d1"], "validation": ["d2"], "test": ["d3"]}}
REFERENCE = LATENCY_GRID_NS.index(1_000)


def synthetic_parts(rows=600, seed=0):
    """Saving is +300 per share when feature 0 is positive and -300 otherwise."""
    rng = np.random.default_rng(seed)
    x = rng.integers(-100, 101, size=(rows, 20)).astype(np.int8)
    saving = np.where(x[:, 0] > 0, 30_000, -30_000) + rng.integers(-500, 501, rows)
    covered = rng.random(rows) > 0.05
    return {"x": x, "saving": np.where(covered, saving, 0), "covered": covered}


def synthetic_component(symbol, day, *, rows=500, seed=0):
    """A component file's arrays: the saving depends on raw feature 0 at every cell."""
    rng = np.random.default_rng(seed)
    raw = rng.integers(-100, 101, size=(rows, 20)).astype(np.int64)
    cells = (rows, len(LATENCY_GRID_NS), 2)
    base = np.where(raw[:, 0] > 0, 20_000, -20_000) + rng.integers(-3_000, 3_001, rows)
    saving = np.broadcast_to(base[:, None, None], cells).astype(np.int64).copy()
    uncovered = np.zeros(cells, dtype=bool)
    uncovered[:5] = True
    saving[uncovered] = 0
    side = np.where(rng.random(rows) > 0.5, 1, -1)
    return {"symbol": np.asarray(symbol), "day": np.asarray(day),
            "latencies_ns": np.asarray(LATENCY_GRID_NS, dtype=np.int64),
            "raw_features": raw, "side": side, "offset": np.zeros(rows, dtype=np.int64),
            "price": np.full(rows, 100_000), "decision_ns": np.arange(rows, dtype=np.int64),
            "mid2_0": np.full(rows, 200_200), "far0": np.where(side > 0, 100_200, 100_000),
            "status": np.zeros(cells, dtype=np.int8), "filled": np.zeros(cells, dtype=np.int64),
            "rejected": np.zeros(cells, dtype=bool), "uncovered": uncovered,
            "far_deadline": np.zeros(cells, dtype=np.int64), "saving_half": saving,
            "gate_a_value_half": np.zeros(cells, dtype=np.int64),
            "score_tree_int8": raw[:, 1]}


class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.train = training_arrays([synthetic_parts(seed=1), synthetic_parts(seed=2)])
        cls.teacher = fit_saving_teacher(cls.train, max_iter=30)
        cls.tree, cls.artifact = distill_saving_tree(cls.teacher, cls.train, max_iter=8)

    def test_reference_cell_picks_one_cell(self):
        saving = np.arange(2 * 7 * 2).reshape(2, 7, 2)
        uncovered = np.zeros((2, 7, 2), dtype=bool)
        uncovered[1, 1, 1] = True
        label, covered = reference_cell(saving, uncovered, 1, 1)
        np.testing.assert_array_equal(label, saving[:, 1, 1])
        np.testing.assert_array_equal(covered, [True, False])

    def test_training_arrays_concatenate_with_groups(self):
        self.assertEqual(self.train["x"].shape, (1200, 20))
        np.testing.assert_array_equal(np.bincount(self.train["group"]), [600, 600])

    def test_teacher_learns_the_sign_of_the_saving(self):
        test = synthetic_parts(seed=3)
        predicted = saving_teacher_score(self.teacher, test["x"])
        agree = np.mean((predicted > 0) == (test["x"][:, 0] > 0))
        self.assertGreater(agree, 0.95)

    def test_uncovered_rows_are_not_fitted(self):
        poisoned = dict(self.train)
        poisoned["saving"] = np.where(self.train["covered"], self.train["saving"], 10**7)
        a = fit_saving_teacher(self.train, max_iter=5).predict(self.train["x"].astype(float))
        b = fit_saving_teacher(poisoned, max_iter=5).predict(self.train["x"].astype(float))
        np.testing.assert_array_equal(a, b)

    def test_student_is_exact_integer_and_keeps_the_sign(self):
        x = synthetic_parts(seed=4)["x"]
        score = saving_tree_score(self.artifact, x)
        self.assertEqual(score.dtype, np.int64)
        self.assertTrue(np.all((score >= -128) & (score <= 127)))
        for row in range(0, len(x), 37):
            expected, _ = tree_head_reference(self.artifact["head"], [int(v) for v in x[row]])
            self.assertEqual(int(score[row]), expected)
        self.assertGreater(np.mean((score > 0) == (x[:, 0] > 0)), 0.9)
        self.assertLessEqual(len(self.artifact["head"]["trees"]), 8)


class PolicyTests(unittest.TestCase):
    def test_masks_add_zero_rule_and_never_post(self):
        scores = {"m": np.array([-2.0, -1.0, 0.0, 1.0, 2.0, 3.0, 4.0, 5.0])}
        reference = np.array([-1, -1, 0, 1, 1, 1, 1, 1])
        masks = saving_policy_masks(scores, {"m": 2.5}, reference, fractions=(0.25, 0.5))
        np.testing.assert_array_equal(masks["m_zero"], scores["m"] > 0)
        np.testing.assert_array_equal(masks["m_threshold"], scores["m"] > 2.5)
        self.assertEqual(int(masks["m_top50"].sum()), 4)
        self.assertEqual(int(masks["m_top25"].sum()), 2)
        self.assertFalse(masks["never_post"].any())
        self.assertTrue(masks["always_post"].all())
        np.testing.assert_array_equal(masks["oracle"], reference > 0)

    def lists(self, teacher_gain, student_gain, *, n=12, noise=10.0):
        rng = np.random.default_rng(0)
        always = rng.normal(800, 300, n)
        return {"always_post": always.tolist(),
                f"{TEACHER}_zero": (always + teacher_gain + rng.normal(0, noise, n)).tolist(),
                f"{STUDENT}_zero": (always + student_gain + rng.normal(0, noise, n)).tolist()}

    def test_h1_confirmed(self):
        verdict = h1_verdict(self.lists(200, 180), self.lists(200, 180, n=4), resamples=500)
        self.assertEqual(verdict["status"], "confirmed")
        self.assertEqual(verdict["criteria"]["held_out_positive_symbol_days"], 4)
        self.assertGreater(verdict["criteria"]["student_retention"], 0.7)

    def test_h1_refuted_when_seen_gain_is_not_positive(self):
        verdict = h1_verdict(self.lists(-50, 10), self.lists(200, 180, n=4), resamples=500)
        self.assertEqual(verdict["status"], "refuted")
        self.assertIsNone(verdict["criteria"]["student_retention"])

    def test_h1_inconclusive_when_the_student_loses_the_gain(self):
        verdict = h1_verdict(self.lists(200, 50), self.lists(200, 180, n=4), resamples=500)
        self.assertEqual(verdict["status"], "inconclusive")
        self.assertFalse(verdict["criteria"]["student_ok"])

    def test_h1_inconclusive_without_held_out(self):
        verdict = h1_verdict(self.lists(200, 180), {}, resamples=500)
        self.assertEqual(verdict["status"], "inconclusive")
        self.assertFalse(verdict["criteria"]["held_out_ok"])


class CommandTests(unittest.TestCase):
    def test_day_symbols(self):
        day_symbols = itch_must_complete.day_symbols
        self.assertEqual(day_symbols(SPLIT, "d3"), SPLIT["universe"])
        self.assertEqual(day_symbols(SPLIT, "d0"), ["AAA", "BBB", "CCC"])
        self.assertEqual(day_symbols(SPLIT, "d2", ["BBB"]), ["BBB"])
        with self.assertRaises(SystemExit):
            day_symbols(SPLIT, "d0", ["DDD"])
        with self.assertRaises(SystemExit):
            day_symbols(SPLIT, "d9")

    def test_train_saving_then_report_saving(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "split.json").write_text(json.dumps(SPLIT), encoding="utf-8")
            models = tmp / "models"
            models.mkdir()
            (models / "policy.json").write_text(json.dumps({"feature_shifts": [0] * 20}),
                                                encoding="utf-8")
            out, saving_dir = tmp / "out", tmp / "saving"
            seed = 10
            for day in ("d0", "d1", "d2", "d3"):
                folder = out / "components" / day
                folder.mkdir(parents=True)
                for symbol in itch_must_complete.day_symbols(SPLIT, day):
                    seed += 1
                    np.savez_compressed(folder / f"{symbol}.npz",
                                        **synthetic_component(symbol, day, seed=seed))
            common = ["--split", str(tmp / "split.json"), "--models", str(models),
                      "--output-dir", str(out), "--saving-dir", str(saving_dir)]
            itch_must_complete.main(["train-saving", "--teacher-iterations", "20", *common])
            policy = json.loads((saving_dir / "saving-policy.json").read_text(encoding="utf-8"))
            self.assertEqual(policy["train_symbol_days"],
                             [[s, d] for d in ("d0", "d1") for s in ("AAA", "BBB", "CCC")])
            self.assertEqual(policy["training_rows"], 6 * 495)
            self.assertEqual(policy["training_uncovered"], 6 * 5)
            self.assertEqual(set(policy["thresholds"]), {TEACHER, STUDENT})
            validation = policy["validation"]
            self.assertGreater(validation[f"{TEACHER}_zero"]["saving_per_covered_candidate"],
                               validation["always_post"]["saving_per_covered_candidate"])
            self.assertTrue((saving_dir / "saving-model.joblib").exists())
            artifact = json.loads((saving_dir / "saving-tree-int8.json").read_text(
                encoding="utf-8"))
            self.assertEqual(artifact["schema"], "itch-must-complete-saving-v1")

            itch_must_complete.main(["report-saving", "--bootstrap", "200", *common])
            report = json.loads((saving_dir / "report.json").read_text(encoding="utf-8"))
            seen, held = report["test_seen"], report["test_held_out"]
            self.assertEqual(seen["keys"], [["AAA", "d3"], ["BBB", "d3"], ["CCC", "d3"]])
            self.assertEqual(held["keys"], [["DDD", "d3"]])
            for name in (f"{TEACHER}_zero", f"{STUDENT}_zero", f"{TEACHER}_threshold",
                         f"{STUDENT}_top75", "always_post", "never_post", "oracle"):
                self.assertIn(name, seen["saving"])
            gain = seen["gain_vs_always_post"][f"{TEACHER}_zero"]
            self.assertGreater(gain["mean_diff"], 0)
            self.assertEqual(gain["n"], 3)
            h1 = report["h1"]
            self.assertIn(h1["status"], ("confirmed", "inconclusive"))
            self.assertTrue(h1["criteria"]["seen_mean_positive"])
            self.assertEqual(h1["criteria"]["held_out_symbol_days"], 1)
            self.assertFalse(h1["criteria"]["held_out_ok"])   # 1 held-out day < 3
            self.assertEqual(h1["status"], "inconclusive")
            self.assertTrue((saving_dir / "saving.csv").exists())
            self.assertTrue((saving_dir / "curve.png").exists())
            info = json.loads((saving_dir / "run_info.json").read_text(encoding="utf-8"))
            self.assertEqual(info["name"], "itch-must-complete-saving")
            self.assertIn("H1", info["hypothesis"])
            self.assertIn("refuted", info["how_to_analyse"]["refutes_if"])
            # The must-complete report directory is untouched.
            self.assertFalse((out / "report.json").exists())

    def test_train_saving_requires_every_fitting_component(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "split.json").write_text(json.dumps(SPLIT), encoding="utf-8")
            (tmp / "policy.json").write_text(json.dumps({"feature_shifts": [0] * 20}),
                                             encoding="utf-8")
            with self.assertRaises(SystemExit):
                itch_must_complete.main(["train-saving", "--split", str(tmp / "split.json"),
                                         "--models", str(tmp), "--output-dir", str(tmp),
                                         "--saving-dir", str(tmp / "s")])

    def test_quantized_features_match_the_component_raw_features(self):
        raw = synthetic_component("AAA", "d0")["raw_features"]
        np.testing.assert_array_equal(quantize_features(raw, [0] * 20), raw.astype(np.int8))


if __name__ == "__main__":
    unittest.main()

import tempfile
import unittest
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor

from src.deployment.mlp import (
    _requantize_batch,
    _round_divide,
    integer_layer_batch,
    integer_layer_reference,
)
from src.deployment.tree import (
    export_tree_bundle,
    export_tree_student,
    load_tree_bundle,
    tree_student_batch,
    tree_student_reference,
)
from src.research.itch_models import choose_threshold, posting_masks

PROVENANCE = {"model_version": "test", "candidate_id": "tree", "feature_schema_version":
              "itch-v1", "dataset_version": "synthetic", "git_commit": "0" * 40,
              "git_dirty": True}


class BatchArithmeticTests(unittest.TestCase):
    def test_requantization_matches_python_integers(self):
        rng = np.random.default_rng(5)
        accumulators = np.concatenate([
            rng.integers(-(1 << 40), 1 << 40, 2000),
            np.asarray([0, 1, -1, 2, -2, 3, -3, (1 << 62), -(1 << 62), (1 << 63) - 1,
                        -(1 << 63)])])
        for multiplier, shift in ((1, 0), (1, 1), (3, 2), ((1 << 31) - 1, 62),
                                  (12345, 20), (1 << 30, 31)):
            got = _requantize_batch(accumulators, multiplier, shift)
            for acc, value in zip(accumulators.tolist(), got.tolist()):
                expected = _round_divide(acc * multiplier, 1 << shift)
                if abs(expected) < (1 << 62):
                    self.assertEqual(value, expected, (acc, multiplier, shift))
                else:
                    self.assertGreaterEqual(abs(value), 1 << 62)
                    self.assertEqual(value < 0, expected < 0)

    def test_layer_batch_matches_reference(self):
        rng = np.random.default_rng(6)
        for activation in ("relu", "identity"):
            layer = {"input_width": 20, "output_width": 7,
                     "weights": rng.integers(-128, 128, (20, 7)).tolist(),
                     "bias": rng.integers(-(1 << 30), 1 << 30, 7).tolist(),
                     "requant_multiplier": 1_234_567, "requant_shift": 33,
                     "activation": activation}
            x = rng.integers(-128, 128, (300, 20))
            expected = [integer_layer_reference(layer, row) for row in x.tolist()]
            np.testing.assert_array_equal(integer_layer_batch(layer, x), expected)


class TreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(7)
        x = rng.integers(-128, 128, (3000, 6)).astype(float)
        fill = 1 / (1 + np.exp(-x[:, 0] / 40 + x[:, 1] / 60))
        markout = x[:, 2] * 0.3 - x[:, 3] * 0.1
        options = {"max_iter": 12, "max_depth": 3, "max_leaf_nodes": 8,
                   "random_state": 0}
        cls.artifact = export_tree_student(
            HistGradientBoostingRegressor(**options).fit(x, fill),
            HistGradientBoostingRegressor(**options).fit(x, markout),
            [f"f{i}" for i in range(6)], fill_scale=1 / 127, markout_scale=0.5)
        cls.x = rng.integers(-128, 128, (500, 6))
        cls.float_models = (x,)

    def test_batch_matches_scalar_reference(self):
        batch = tree_student_batch(self.artifact, self.x)
        for row, got in zip(self.x.tolist(), batch.tolist()):
            ref = tree_student_reference(self.artifact, row)
            self.assertEqual(got, [ref["fill_probability"], ref["conditional_markout_bps"]])

    def test_bundle_round_trip_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "bundle"
            export_tree_bundle(self.artifact, target, provenance=PROVENANCE)
            self.assertEqual(load_tree_bundle(target)["cases"], 5 + 2 * 6)
            data = bytearray((target / "golden_outputs.bin").read_bytes())
            data[-1] ^= 1
            (target / "golden_outputs.bin").write_bytes(bytes(data))
            with self.assertRaises(ValueError):
                load_tree_bundle(target)


class ThresholdTests(unittest.TestCase):
    def test_threshold_keeps_only_profitable_prefix(self):
        score = np.asarray([5, 4, 4, 1, -2])
        value = np.asarray([3, 1, 1, -5, 2])
        threshold = choose_threshold(score, value)
        self.assertEqual(threshold, 1)        # post scores > 1: 5, 4, 4
        self.assertEqual(choose_threshold(score, -np.abs(value)), 5)   # post nothing
        self.assertEqual(choose_threshold(score, np.abs(value)), -3)   # post everything


class PostingMaskTests(unittest.TestCase):
    def test_masks_follow_the_ranking_rule(self):
        score = np.arange(100)
        masks = posting_masks({"m": score}, {"m": 89}, np.arange(100) - 50)
        self.assertEqual(int(masks["m_top10"].sum()), 10)
        self.assertEqual(int(masks["m_top25"].sum()), 25)
        self.assertEqual(int(masks["m_top5"].sum()), 5)
        self.assertEqual(int(masks["m_threshold"].sum()), 10)
        self.assertEqual(int(masks["always_post"].sum()), 100)
        self.assertEqual(int(masks["oracle"].sum()), 49)

    def test_ties_at_the_cut_are_all_posted(self):
        masks = posting_masks({"m": np.array([1, 1, 1, 1, 0, 0, 0, 0, 0, 0])}, {"m": 0},
                              np.zeros(10))
        self.assertEqual(int(masks["m_top25"].sum()), 4)


if __name__ == "__main__":
    unittest.main()

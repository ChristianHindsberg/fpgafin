import random
import unittest

import numpy as np

from src.data.l3_book import FEATURE_NAMES, BookConfig
from src.research.contract_itch import (
    contract,
    fit_shifts,
    quantize_features,
    quantize_scalar,
)
from src.research.itch_dataset import build_symbol_day, realized_value_half, training_labels
from tests.itch_fixtures import synthetic_day


class ContractTests(unittest.TestCase):
    def test_contract_hash_is_stable(self):
        self.assertEqual(contract()["sha256"], contract()["sha256"])
        self.assertEqual(contract()["feature_names"], list(FEATURE_NAMES))

    def test_vector_quantizer_matches_scalar_reference(self):
        rng = random.Random(9)
        values = [0, 1, -1, 2, -2, 3, -3, 127, -128, 128, -129, 255, -256, 1 << 40,
                  -(1 << 40)] + [rng.randint(-(1 << 20), 1 << 20) for _ in range(500)]
        for shift in (0, 1, 2, 5, 13):
            vector = quantize_features(np.asarray(values).reshape(-1, 1), (shift,))
            self.assertEqual(vector[:, 0].tolist(),
                             [quantize_scalar(value, shift) for value in values])

    def test_ties_round_away_from_zero(self):
        self.assertEqual(quantize_scalar(3, 1), 2)       # 1.5 -> 2
        self.assertEqual(quantize_scalar(-3, 1), -2)
        self.assertEqual(quantize_scalar(5, 2), 1)       # 1.25 -> 1
        self.assertEqual(quantize_scalar(6, 2), 2)       # 1.5 -> 2

    def test_fit_shifts_keeps_typical_values_inside_int8(self):
        rng = np.random.default_rng(1)
        raw = np.column_stack([rng.integers(-5000, 5000, 1000)] * len(FEATURE_NAMES))
        shifts = fit_shifts(raw)
        self.assertTrue(all(shift == shifts[0] for shift in shifts))
        quantized = quantize_features(raw, shifts).astype(int)
        self.assertLess(np.mean(np.abs(quantized) == 127), 0.01)
        self.assertEqual(fit_shifts(np.ones((5, len(FEATURE_NAMES)), dtype=int)),
                         (0,) * len(FEATURE_NAMES))


class DatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        config = BookConfig(open_exclusion_ns=0, close_exclusion_ns=0,
                            decision_spacing_ns=5_000_000)
        cls.data = build_symbol_day(synthetic_day(), symbol="SYN", day="test",
                                    config=config, latencies=(100, 1_000, 1_000_000))

    def test_shapes_and_candidates(self):
        data = self.data
        n = data["raw_features"].shape[0]
        self.assertGreater(n, 40)
        self.assertEqual(n % 4, 0)
        self.assertEqual(data["filled"].shape, (n, 3, 2, 4))
        self.assertEqual(data["adverse_half"].shape, (n, 3, 2, 3))
        self.assertEqual(data["side"][:4].tolist(), [1, 1, -1, -1])
        self.assertEqual(data["offset"][:4].tolist(), [0, 1, 0, 1])
        self.assertEqual(int(np.sum(data["anomalies"])), 0)

    def test_fills_are_monotone_in_horizon_and_bounded_by_size(self):
        filled = self.data["filled"]
        self.assertTrue(np.all(np.diff(filled, axis=-1) >= 0))
        self.assertTrue(np.all(filled <= 100))
        self.assertGreater(int(np.sum(filled[..., -1] > 0)), 0)

    def test_pessimistic_never_fills_more_than_optimistic_at_zero_ties(self):
        filled = self.data["filled"][..., -1]
        # Pessimistic arrival is never earlier than optimistic arrival.
        self.assertGreaterEqual(int(np.sum(filled[:, :, 0])), int(np.sum(filled[:, :, 1])))

    def test_labels_and_value(self):
        filled, observed, markout, markout_observed = training_labels(self.data)
        self.assertTrue(np.all(~markout_observed | filled))
        self.assertTrue(np.all(markout[~markout_observed] == 0))
        value = realized_value_half(self.data, 0, 1)
        unfilled = self.data["covered"][:, 0, 1, 1] == 0
        self.assertTrue(np.all(value[unfilled] == 0))


if __name__ == "__main__":
    unittest.main()

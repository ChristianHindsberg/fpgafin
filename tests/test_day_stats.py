import unittest

import numpy as np

from src.research import day_stats as ds


class GroupByDayTest(unittest.TestCase):
    def test_groups_values_and_weights_by_day(self):
        records = [{"day": "d1", "v": 1.0, "covered": 3}, {"day": "d2", "v": -2.0, "covered": 1},
                   {"day": "d1", "v": 5.0, "covered": 1}]
        values, weights = ds.group_by_day(records, lambda r: r["v"])
        np.testing.assert_array_equal(values["d1"], [1.0, 5.0])
        np.testing.assert_array_equal(weights["d1"], [3, 1])
        np.testing.assert_array_equal(values["d2"], [-2.0])

    def test_day_summary_on_grouped_records(self):
        records = [{"day": d, "v": v, "covered": 1}
                   for d, v in (("a", 2.0), ("a", 4.0), ("b", -1.0), ("c", 6.0))]
        out = ds.day_summary(*ds.group_by_day(records, lambda r: r["v"]), resamples=50)
        self.assertEqual(out["day_means"], {"a": 3.0, "b": -1.0, "c": 6.0})
        self.assertAlmostEqual(out["mean_of_day_means"], 8.0 / 3)
        self.assertEqual((out["positive_days"], out["days"]), (2, 3))
        self.assertEqual(out["median"], 3.0)


if __name__ == "__main__":
    unittest.main()

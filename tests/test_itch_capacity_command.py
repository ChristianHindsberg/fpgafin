import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from src.commands.itch_capacity import collect, ladder_base_for, main
from tests.itch_fixtures import synthetic_day


class CapacityCommandTests(unittest.TestCase):
    def test_ladder_base_centres_on_the_median_bid_and_never_goes_negative(self):
        self.assertEqual(ladder_base_for(300_050), 300_000 - 1024 * 100)
        self.assertEqual(ladder_base_for(5_000), 0)

    def test_collect_and_main_write_symbol_then_day_reports(self):
        events = synthetic_day(seed=2, events=2000)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for day in ("2025-12-08", "2025-12-09"):
                (root / day).mkdir()
                np.savez(root / day / "TEST.npz", **events)
            report = collect(root)
            self.assertEqual(list(report), ["TEST"])
            self.assertEqual(list(report["TEST"]), ["2025-12-08", "2025-12-09"])
            self.assertEqual(report["TEST"]["2025-12-08"], report["TEST"]["2025-12-09"])
            self.assertIn("exact_on_chip", report["TEST"]["2025-12-08"])
            out = root / "out" / "capacity.json"
            main([str(root), "--output", str(out)])
            self.assertEqual(json.loads(out.read_text(encoding="utf-8")), report)
            with self.assertRaises(SystemExit):
                main([str(root / "out"), "--output", str(root / "none.json")])

    def test_days_limits_the_day_directories_and_reports_carry_a_verdict(self):
        events = synthetic_day(seed=2, events=2000)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for day, symbol in (("2026-05-15", "AAA"), ("2019-01-30", "BBB"),
                                ("2025-12-08", "AAA")):
                (root / day).mkdir(exist_ok=True)
                np.savez(root / day / f"{symbol}.npz", **events)
            report = collect(root, days=["2026-05-15", "2019-01-30"])
            self.assertEqual(report["AAA"].keys(), {"2026-05-15"})
            self.assertEqual(report["BBB"].keys(), {"2019-01-30"})
            verdict = report["AAA"]["2026-05-15"]["verdict"]
            self.assertEqual(verdict == "exact", report["AAA"]["2026-05-15"]["exact_on_chip"])
            out = root / "itch-capacity-heldout.json"
            main([str(root), "--days", "2026-05-15", "2019-01-30", "--output", str(out)])
            info = json.loads((root / "itch-capacity-heldout" / "run_info.json")
                              .read_text(encoding="utf-8"))
            self.assertEqual(info["name"], "itch-capacity-heldout")
            with self.assertRaises(SystemExit):
                main([str(root), "--days", "2021-07-13", "--output", str(out)])


if __name__ == "__main__":
    unittest.main()

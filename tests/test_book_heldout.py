import csv
import json
import tempfile
import unittest
from pathlib import Path

from src.commands.itch_book_heldout import main
from src.hardware.book_heldout import (
    combine,
    confusion,
    rtl_outcome,
    select,
    summary_row,
    verdict,
)

COUNTERS = ("overflows", "off_grid_inside", "outside_touch_removals", "wide_orders",
            "large_refs")


def report(**faults):
    out = {key: 0 for key in COUNTERS}
    out.update(outside_window_adds=faults.pop("adds", 0), **faults)
    out["exact_on_chip"] = not any(out[key] for key in COUNTERS)
    return out


def capacity(exact=4, faulty=30):
    """Two days; ``exact`` exact symbols and ``faulty`` overflowing ones per day."""
    out = {}
    for i in range(exact):
        out[f"E{i:02d}"] = {day: report(adds=i) for day in ("2026-05-15", "2019-01-30")}
    for i in range(faulty):
        out[f"F{i:02d}"] = {day: report(overflows=i + 1) for day in ("2026-05-15", "2019-01-30")}
    out["E00"]["2025-12-08"] = report()   # a December day, outside the held-out set
    return out


def result(day, symbol, *, decisions=100, rtl=None, fault=0, mismatch=()):
    rtl = decisions if rtl is None else rtl
    exact = rtl == decisions and not mismatch and fault == 0
    return {"day": day, "symbol": symbol, "events": 1000, "ladder_base": 0,
            "capacity": {"outside_window_adds": 3, "outside_touch_removals": 0},
            "rtl_status": {"fault": fault, "events": 990}, "python_decisions": decisions,
            "rtl_decisions": rtl, "bit_exact": decisions - len(mismatch) if rtl == decisions
            else None, "first_mismatch": list(mismatch), "exact_full_day": exact,
            "seconds": 5}


class VerdictTests(unittest.TestCase):
    def test_exact_and_fault_priority(self):
        self.assertEqual(verdict(report(adds=7)), "exact")
        self.assertEqual(verdict(report(off_grid_inside=1, outside_touch_removals=2)),
                         "off-grid")
        self.assertEqual(verdict(report(outside_touch_removals=1)), "outside-touch removal")
        self.assertEqual(verdict(report(overflows=1, large_refs=1)), "overflow")

    def test_disagreement_with_exact_on_chip_raises(self):
        bad = report()
        bad["exact_on_chip"] = False
        with self.assertRaises(ValueError):
            verdict(bad)


class SelectionTests(unittest.TestCase):
    def test_all_exact_and_seeded_faulty_sample(self):
        days = ["2026-05-15", "2019-01-30"]
        chosen = select(capacity(), days=days, faulty_sample=10, seed=28)
        exact = [row for row in chosen if row["selected_as"] == "exact"]
        faulty = [row for row in chosen if row["selected_as"] == "faulty-sample"]
        self.assertEqual(len(exact), 8)
        self.assertEqual(len(faulty), 10)
        self.assertTrue(all(row["verdict"] == "exact" for row in exact))
        self.assertTrue(all(row["verdict"] == "overflow" for row in faulty))
        self.assertNotIn("2025-12-08", {row["day"] for row in chosen})
        self.assertEqual(chosen, sorted(chosen, key=lambda row: (row["day"], row["symbol"])))
        self.assertEqual(chosen, select(capacity(), days=days, faulty_sample=10, seed=28))
        self.assertNotEqual(chosen, select(capacity(), days=days, faulty_sample=10, seed=29))

    def test_sample_is_capped_by_the_faulty_count(self):
        chosen = select(capacity(exact=1, faulty=2), days=["2026-05-15"], faulty_sample=10)
        self.assertEqual([row["symbol"] for row in chosen], ["E00", "F00", "F01"])


class CombineTests(unittest.TestCase):
    def choice(self, symbol, verdict_name):
        return {"day": "2026-05-15", "symbol": symbol, "verdict": verdict_name,
                "reasons": [] if verdict_name == "exact" else [verdict_name],
                "selected_as": "exact" if verdict_name == "exact" else "faulty-sample"}

    def test_outcomes(self):
        self.assertEqual(rtl_outcome(None), "missing")
        self.assertEqual(rtl_outcome(result("d", "S")), "bit-exact")
        self.assertEqual(rtl_outcome(result("d", "S", rtl=40, fault=1)), "faulted")
        self.assertEqual(rtl_outcome(result("d", "S", mismatch=(7,))), "diverged")
        self.assertEqual(rtl_outcome(result("d", "S", rtl=99)), "diverged")

    def test_confusion_cells_and_conservatism(self):
        day = "2026-05-15"
        selection = [self.choice("A", "exact"), self.choice("B", "exact"),
                     self.choice("C", "overflow"), self.choice("D", "outside-touch removal"),
                     self.choice("E", "off-grid"), self.choice("G", "overflow")]
        results = {(day, "A"): result(day, "A"),
                   (day, "B"): result(day, "B", mismatch=(3, 9)),
                   (day, "C"): result(day, "C", rtl=50, fault=1),
                   (day, "D"): result(day, "D"),
                   (day, "E"): result(day, "E", rtl=10, fault=1)}
        summary = combine(selection, results)
        counts = summary["confusion"]["counts"]
        self.assertEqual(counts["exact_and_bit_exact"], 1)
        self.assertEqual(counts["exact_but_diverged"], 1)
        self.assertEqual(counts["faulty_and_faulted"], 2)
        self.assertEqual(counts["faulty_but_would_have_been_exact"], 1)
        self.assertEqual(counts["missing"], 1)
        self.assertFalse(summary["confusion"]["claim_holds"])
        self.assertAlmostEqual(summary["confusion"]["conservatism_rate"], 1 / 3)
        self.assertEqual(summary["bit_exact_decisions"], 200)
        self.assertEqual(summary["by_verdict"]["overflow"]["faulted"], 1)
        self.assertEqual(summary["by_verdict"]["overflow"]["missing"], 1)
        rows = {row["symbol"]: row for row in summary["rows"]}
        self.assertEqual(rows["B"]["first_mismatch"], 3)
        self.assertEqual(rows["C"]["decisions_compared"], 50)
        self.assertIsNone(rows["G"]["rtl_decisions"])

    def test_claim_holds_only_with_every_exact_day_bit_exact(self):
        day = "2026-05-15"
        rows = [summary_row(self.choice("A", "exact"), result(day, "A")),
                summary_row(self.choice("C", "overflow"), result(day, "C", rtl=5, fault=1))]
        self.assertTrue(confusion(rows)["claim_holds"])
        self.assertEqual(confusion(rows)["conservatism_rate"], 0.0)
        rows.append(summary_row(self.choice("B", "exact"), result(day, "B", rtl=5, fault=1)))
        self.assertEqual(confusion(rows)["counts"]["exact_but_faulted"], 1)
        self.assertFalse(confusion(rows)["claim_holds"])
        self.assertFalse(confusion([])["claim_holds"])


class CommandTests(unittest.TestCase):
    def test_select_then_combine(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cap = root / "itch-capacity-heldout.json"
            cap.write_text(json.dumps(capacity(exact=2, faulty=3)), encoding="utf-8")
            out = root / "book-heldout"
            self.assertEqual(main(["select", str(cap), "--days", "2026-05-15",
                                   "--faulty-sample", "2", "--output-dir", str(out)]), 0)
            jobs = (out / "jobs.txt").read_text(encoding="utf-8").split("\n")
            self.assertEqual(len(jobs), 5)   # 4 jobs and a trailing newline
            self.assertEqual(jobs[0], "2026-05-15 E00")
            (out / "days").mkdir()
            for line in filter(None, jobs):
                day, symbol = line.split()
                fault = int(symbol.startswith("F"))
                (out / "days" / f"{day}_{symbol}.json").write_text(
                    json.dumps(result(day, symbol, rtl=20 if fault else None, fault=fault)),
                    encoding="utf-8")
            self.assertEqual(main(["combine", "--output-dir", str(out)]), 0)
            summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
            self.assertTrue(summary["confusion"]["claim_holds"])
            self.assertEqual(summary["confusion"]["counts"]["faulty_and_faulted"], 2)
            with (out / "summary.csv").open(encoding="utf-8", newline="") as handle:
                table = list(csv.DictReader(handle))
            self.assertEqual([row["rtl_outcome"] for row in table],
                             ["bit-exact", "bit-exact", "faulted", "faulted"])
            info = json.loads((out / "run_info.json").read_text(encoding="utf-8"))
            self.assertEqual(info["name"], "book-heldout")
            (out / "days" / "2026-05-15_E01.json").unlink()
            self.assertEqual(main(["combine", "--output-dir", str(out)]), 1)


if __name__ == "__main__":
    unittest.main()

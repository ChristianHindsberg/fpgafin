import json
import tempfile
import unittest
from pathlib import Path

from src.commands.determinism_report import build_report, parse_cpu_log
from src.research.determinism import gate_counts, merge_histograms, percentile, summarize


def transcript(by_action, failures=()):
    overall = merge_histograms(by_action.values())
    total = sum(overall.values())
    return {"clock_hz": 50_000_000, "failures": list(failures), "itch_replay": {
        "symbol_file": "data\\itch\\derived\\2025-12-12\\AAA.npz",
        "decisions_expected": total, "decisions_received": total, "decisions_bit_exact": total,
        "latency_histogram": {str(k): v for k, v in overall.items()},
        "latency_by_action": {a: {str(k): v for k, v in h.items()}
                              for a, h in by_action.items()}}}


class HistogramTests(unittest.TestCase):
    def test_percentiles_nearest_rank(self):
        histogram = {22: 900, 23: 90, 27: 10}
        self.assertEqual(percentile(histogram, 0.5), 22)
        self.assertEqual(percentile(histogram, 0.9), 22)
        self.assertEqual(percentile(histogram, 0.99), 23)
        self.assertEqual(percentile(histogram, 0.999), 27)
        self.assertEqual(percentile(histogram, 1.0), 27)

    def test_summary_ns_and_distinct(self):
        s = summarize({22: 1, 27: 1}, 50_000_000)
        self.assertEqual((s["min"], s["max"], s["max_ns"]), (22, 27, 540.0))
        self.assertEqual(s["distinct_cycles"], [22, 27])

    def test_gate_counts(self):
        gate = gate_counts({"move accepted": {"24": 9}, "move": {"25": 1},
                            "skip_or_keep": {"22": 5}})
        self.assertEqual(gate["move"], {"accepted": 9, "refused": 1, "refusal_share": 0.1})
        self.assertIsNone(gate["post"]["refusal_share"])

    def test_cpu_log_parser(self):
        part = {"calls": 5, "per_call_ns": {"p50": 1}, "batch_ns_per_call": {"p50": 1}}
        body = {"tree": part, "mlp": {**part, "per_call_ns": {"p50": 2}}}
        text = "RUN 1 load: 1.0 2.0 3.0 4/5 6\n" + json.dumps(body, indent=2) + "\nafter\n"
        runs = parse_cpu_log(text)
        self.assertEqual((runs[0]["run"], runs[0]["mlp"]["p50"]), (1, 2))


class ReportTests(unittest.TestCase):
    def test_pooling_skips_failed_transcripts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for sub in ("replays", "replays-alldays", "replays-protect"):
                (root / sub).mkdir()
            good = {"skip_or_keep": {22: 3, 27: 1}}
            (root / "replays" / "a.json").write_text(json.dumps(transcript(good)))
            (root / "replays" / "bad.json").write_text(
                json.dumps(transcript(good, failures=["x"])))
            (root / "replays-alldays" / "b.json").write_text(
                json.dumps(transcript({"skip_or_keep": {23: 4}})))
            protect = {"move accepted": {24: 2}, "move": {24: 1}, "cancel accepted": {22: 1}}
            (root / "replays-protect" / "c.json").write_text(json.dumps(transcript(protect)))
            report = build_report(root, root / "missing.txt")
        posting = report["fpga"]["posting"]
        self.assertEqual(posting["runs"], 2)
        self.assertEqual(posting["overall"]["distinct_cycles"], [22, 23, 27])
        self.assertEqual(report["skipped_transcripts"], ["replays/bad.json"])
        self.assertEqual(report["fpga"]["protection"]["gate"]["move"]["refused"], 1)
        self.assertEqual(report["cpu"]["runs"], [])


if __name__ == "__main__":
    unittest.main()

"""Extra ITCH days: manifest schema, file-name dates, trading-date check, year table."""

import copy
import csv
import gzip
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from src.commands import itch_extra_days, itch_extract
from src.data.itch import encode_message, frame
from src.research import extra_days

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "manifests" / "itch-extra-days.json"
OPEN = extra_days.MARKET_OPEN_NS
CLOSE = extra_days.MARKET_CLOSE_NS
EARLY = extra_days.EARLY_CLOSE_NS


def synthetic_day(close_ns=CLOSE):
    """One encoded session: directory, open, two symbols' trades, close and end of messages."""
    s = lambda t, code: encode_message("S", timestamp_ns=t, event=code)  # noqa: E731
    messages = [
        s(3 * 3600 * 10**9, "O"),
        encode_message("R", locate=1, timestamp_ns=3 * 3600 * 10**9 + 5, symbol="AAA"),
        encode_message("R", locate=2, timestamp_ns=3 * 3600 * 10**9 + 6, symbol="BBB"),
        s(4 * 3600 * 10**9, "S"),
        s(OPEN, "Q"),
        encode_message("A", locate=1, timestamp_ns=OPEN + 10, ref=1, side="B", shares=100,
                       symbol="AAA", price=99_900),
        encode_message("A", locate=2, timestamp_ns=OPEN + 20, ref=2, side="S", shares=300,
                       symbol="BBB", price=200_100),
        encode_message("P", locate=1, timestamp_ns=close_ns - 10**9, side="B", shares=100,
                       symbol="AAA", price=100_000),
        encode_message("C", locate=2, timestamp_ns=close_ns - 2 * 10**9, ref=2, shares=100,
                       price=200_100),
        # A non-printable execution and a trade after the close are not the last trade.
        encode_message("C", locate=2, timestamp_ns=close_ns - 10**9, ref=2, shares=100,
                       price=210_000, printable="N"),
        s(close_ns, "M"),
        encode_message("P", locate=1, timestamp_ns=close_ns + 10**9, side="B", shares=100,
                       symbol="AAA", price=105_000),
        s(20 * 3600 * 10**9, "E"),
        s(20 * 3600 * 10**9 + 5 * 60 * 10**9, "C"),
    ]
    return frame(messages)


def write_day(directory, name="03272019.NASDAQ_ITCH50.gz", close_ns=CLOSE):
    """Gzip the synthetic session to ``name``, scan and extract it; return (raw, derived)."""
    raw = Path(directory) / name
    with open(raw, "wb") as handle:
        with gzip.GzipFile(filename=name[:-3], mode="wb", fileobj=handle, mtime=1553731200) as z:
            z.write(synthetic_day(close_ns))
    derived = Path(directory) / "derived"
    activity = itch_extract.scan(raw, derived / "activity.json")
    itch_extract.extract(raw, ["AAA", "BBB"], derived, activity)
    return raw, derived


def write_closes(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["date", "symbol", "close"])
        writer.writerows(rows)


class ManifestSchemaTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))

    def test_committed_manifest_is_valid(self):
        entries = extra_days.validate_manifest(self.manifest)
        years = {e["inferred_date"][:4] for e in entries if e["role"] == "years"}
        self.assertTrue({"2019", "2020", "2021"} <= years)
        self.assertTrue(extra_days.select(entries, role="sealed"))
        for entry in entries:
            self.assertEqual(set(extra_days.ENTRY_FIELDS) - set(entry), set())
            if entry["status"] in ("extracted", "processed"):   # day manifest committed
                day = json.loads((ROOT / "manifests" / f"itch-{entry['inferred_date']}.json")
                                 .read_text(encoding="utf-8"))
                self.assertEqual(day["source_file"], entry["file"])
                self.assertEqual(day["trading_day"], entry["inferred_date"])

    def test_no_day_is_a_fitted_or_opened_v1_day(self):
        split = json.loads((ROOT / "manifests" / "itch-split-v2-oot.json").read_text())
        used = {d for days in split["days"].values() for d in days}
        for entry in extra_days.validate_manifest(self.manifest):
            if entry["status"] != "processed":
                self.assertNotIn(entry["inferred_date"], used)

    def test_rejects_bad_entries(self):
        good = {"file": "S081321-v50.txt.gz", "inferred_date": "2021-08-13",
                "status": "candidate", "role": "years"}
        cases = {
            "schema": ({"schema": "other", "days": [good]}),
            "date": {"schema": extra_days.SCHEMA,
                     "days": [{**good, "inferred_date": "2021-08-12"}]},
            "status": {"schema": extra_days.SCHEMA, "days": [{**good, "status": "done"}]},
            "role": {"schema": extra_days.SCHEMA, "days": [{**good, "role": "train"}]},
            "missing": {"schema": extra_days.SCHEMA,
                        "days": [{k: v for k, v in good.items() if k != "status"}]},
            "duplicate": {"schema": extra_days.SCHEMA, "days": [good, copy.deepcopy(good)]},
            "weekend": {"schema": extra_days.SCHEMA,
                        "days": [{**good, "file": "S081421-v50.txt.gz",
                                  "inferred_date": "2021-08-14"}]},
            "name": {"schema": extra_days.SCHEMA,
                     "days": [{**good, "file": "S081321.csv"}]},
            "empty": {"schema": extra_days.SCHEMA, "days": []},
        }
        for label, manifest in cases.items():
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    extra_days.validate_manifest(manifest)

    def test_select_and_list(self):
        entries = extra_days.validate_manifest(self.manifest)
        active = extra_days.select(entries, statuses=extra_days.ACTIVE_STATUSES)
        self.assertTrue(all(e["status"] in extra_days.ACTIVE_STATUSES for e in active))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "m.json"
            path.write_text(json.dumps(self.manifest), encoding="utf-8")
            out = StringIO()
            with redirect_stdout(out):
                itch_extra_days.main(["--manifest", str(path), "list", "--role", "years"])
            lines = [line.split("\t") for line in out.getvalue().splitlines()]
        self.assertEqual(len(lines), len(extra_days.select(entries, role="years")))
        for date, name, url, role, _ in lines:
            self.assertEqual(role, "years")
            self.assertTrue(url.endswith("/" + name))
            self.assertEqual(extra_days.infer_date(name), date)


class FileNameDateTests(unittest.TestCase):
    def test_patterns(self):
        self.assertEqual(extra_days.infer_date("01302019.NASDAQ_ITCH50.gz"), "2019-01-30")
        self.assertEqual(extra_days.infer_date("S071321-v50.txt.gz"), "2021-07-13")
        self.assertEqual(extra_days.infer_date("itch50_05_15.gz", 2026), "2026-05-15")
        with self.assertRaises(ValueError):
            extra_days.infer_date("itch50_05_15.gz")
        with self.assertRaises(ValueError):
            extra_days.infer_date("13302019.NASDAQ_ITCH50.gz")   # month 13

    def test_committed_day_manifests_agree_with_their_names(self):
        for path in sorted((ROOT / "manifests").glob("itch-20*.json")):
            day = json.loads(path.read_text(encoding="utf-8"))
            year = int(day["trading_day"][:4])
            self.assertEqual(extra_days.infer_date(day["source_file"], year),
                             day["trading_day"], path.name)


class TradingDateReaderTests(unittest.TestCase):
    def test_first_system_event_from_a_cut_stream_head(self):
        stream = synthetic_day()
        self.assertEqual(extra_days.first_system_event(stream[:40]),
                         (3 * 3600 * 10**9, "O"))
        self.assertIsNone(extra_days.first_system_event(stream[:5]))

    def test_confirmed_full_day(self):
        with tempfile.TemporaryDirectory() as directory:
            raw, derived = write_day(directory)
            closes = Path(directory) / "closes.csv"
            write_closes(closes, [["2019-03-27", "AAA", "10.02"], ["2019-03-27", "BBB", "20.01"],
                                  ["2019-03-28", "AAA", "12.00"]])
            output = Path(directory) / "check.json"
            itch_extra_days.main(["date-check", str(raw), "--day", "2019-03-27",
                                  "--derived", str(derived), "--closes", str(closes),
                                  "--output", str(output)])
            report = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "confirmed")
        self.assertEqual(report["session"]["first_event"],
                         {"timestamp_ns": 3 * 3600 * 10**9, "code": "O"})
        self.assertEqual(report["session"]["session"], "full")
        self.assertTrue(all(report["session"]["checks"].values()))
        self.assertEqual(report["gzip_header"]["name"], "03272019.NASDAQ_ITCH50")
        self.assertEqual(report["gzip_header"]["mtime"], 1553731200)
        by_symbol = {r["symbol"]: r for r in report["closes"]}
        self.assertEqual(by_symbol["AAA"]["itch_last_trade_price4"], 100_000)   # not 10.50
        self.assertEqual(by_symbol["BBB"]["itch_last_trade_price4"], 200_100)   # printable
        self.assertEqual(by_symbol["AAA"]["abs_diff_price4"], 200)
        self.assertEqual(report["closes_compared"], 2)

    def test_without_closes_and_with_wrong_closes(self):
        with tempfile.TemporaryDirectory() as directory:
            raw, derived = write_day(directory)
            report = itch_extra_days.date_check_files(raw, "2019-03-27", raw.name, derived)
            self.assertEqual(report["status"], "structure-only")
            closes = Path(directory) / "closes.csv"
            write_closes(closes, [["2019-03-27", "AAA", "11.00"], ["2019-03-27", "BBB", "25"]])
            with self.assertRaises(SystemExit):
                itch_extra_days.main(["date-check", str(raw), "--day", "2019-03-27",
                                      "--derived", str(derived), "--closes", str(closes),
                                      "--output", str(Path(directory) / "c.json")])
            # Once the raw file is deleted, the extracted system events still give the session.
            raw.unlink()
            report = itch_extra_days.date_check_files(raw, "2019-03-27", raw.name, derived)
            self.assertTrue(report["session"]["passed"])
            self.assertIsNone(report["gzip_header"])

    def test_early_close_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            raw, derived = write_day(directory, "S112825-v50.txt.gz", close_ns=EARLY)
            report = itch_extra_days.date_check_files(raw, "2025-11-28", raw.name, derived)
        self.assertEqual(report["session"]["session"], "early_close")
        self.assertEqual(report["status"], "structure-only")

    def test_session_check_fails_without_start_of_messages(self):
        events = [(OPEN, "Q"), (CLOSE, "M")]
        session = extra_days.session_check(events)
        self.assertFalse(session["passed"])
        self.assertEqual(extra_days.date_check("x", "2019-03-27", session, [])["status"],
                         "failed")
        weekend = extra_days.session_check([(1, "O"), (2, "S"), (OPEN, "Q"), (CLOSE, "M"),
                                            (CLOSE + 1, "E"), (CLOSE + 2, "C")])
        self.assertTrue(weekend["passed"])
        self.assertEqual(extra_days.date_check("x", "2019-03-30", weekend, [])["status"],
                         "failed")


class DownloadRecordTests(unittest.TestCase):
    def test_local_hashes_server_md5_and_day_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            raw, derived = write_day(directory)
            url = extra_days.BASE_URL + raw.name
            record = Path(directory) / "dl.json"
            itch_extra_days.main(["record-download", str(raw), "--url", url, "--md5-file",
                                  str(Path(directory) / "none.md5sum"), "--md5-status", "404",
                                  "--done-status", "000", "--output", str(record)])
            local = json.loads(record.read_text())
            self.assertIn("computed locally", local["download_check"])
            md5 = Path(directory) / "x.md5sum"
            md5.write_text(f"{local['md5']}  {raw.name}\n")
            itch_extra_days.main(["record-download", str(raw), "--url", url, "--md5-file",
                                  str(md5), "--md5-status", "200", "--output",
                                  str(Path(directory) / "dl2.json")])
            self.assertEqual(json.loads((Path(directory) / "dl2.json").read_text())[
                "download_check"], "md5 equals the server's .md5sum")
            md5.write_text("0" * 32 + "\n")
            with self.assertRaises(SystemExit):
                itch_extra_days.main(["record-download", str(raw), "--url", url, "--md5-file",
                                      str(md5), "--md5-status", "200", "--output",
                                      str(Path(directory) / "dl3.json")])
            out = Path(directory) / "itch-2019-03-27.json"
            itch_extra_days.main(["day-manifest", "--day", "2019-03-27", "--activity",
                                  str(derived / "activity.json"), "--extract-dir", str(derived),
                                  "--download", str(record), "--universe-note", "u",
                                  "--output", str(out)])
            day = json.loads(out.read_text())
        self.assertEqual(day["schema"], "itch-day-manifest-v1")
        self.assertEqual(day["source_sha256"], local["sha256"])
        self.assertEqual(day["source_file"], raw.name)
        self.assertEqual(set(day["extracted"]), {"AAA", "BBB"})
        self.assertEqual(day["directory_symbols"], 2)


class UniverseAndSplitTests(unittest.TestCase):
    def test_universe_split_and_sealed_split(self):
        def row(symbol, executions, price=100_000):
            return {"symbol": symbol, "round_lot": 100, "last_add_price": price,
                    "executions": executions}
        activity = {"source": "S081321-v50.txt.gz", "source_sha256": "0" * 64,
                    "symbols": [row(f"S{chr(65 + i)}", 10_000 + i) for i in range(20)]
                    + [row("INTC", 6_000), row("SOFI", 100), row("WVE", 9_000, price=10)]}
        with tempfile.TemporaryDirectory() as directory:
            d = Path(directory)
            (d / "activity.json").write_text(json.dumps(activity))
            itch_extra_days.main(["universe", str(d / "activity.json"), "--day", "2021-08-13",
                                  "--output", str(d / "u.json"),
                                  "--extract-output", str(d / "x.json")])
            universe = json.loads((d / "u.json").read_text())
            extract = json.loads((d / "x.json").read_text())
            itch_extra_days.main(["split", str(d / "u.json"), "--day", "2021-08-13",
                                  "--output", str(d / "split.json")])
            split = json.loads((d / "split.json").read_text())
            itch_extra_days.main(["sealed-split", "--day", "2025-11-28", "--activity",
                                  str(d / "activity.json"), "--output", str(d / "s.json")])
            sealed = json.loads((d / "s.json").read_text())
            with self.assertRaises(SystemExit):   # a fitted v1 day is refused
                itch_extra_days.main(["sealed-split", "--day", "2025-12-11", "--activity",
                                      str(d / "activity.json"), "--output", str(d / "t.json")])
        self.assertEqual(universe["symbols"], [f"S{chr(65 + i)}" for i in range(19, 3, -1)])
        self.assertEqual(universe["v1_symbols_present_for_reference"], ["WVE", "INTC", "SOFI"])
        self.assertEqual(extract["symbols"], universe["symbols"] + ["WVE", "INTC", "SOFI"])
        self.assertEqual(split["days"], {"test": ["2021-08-13"]})
        self.assertEqual(split["universe"], universe["symbols"])
        self.assertEqual(sealed["days"]["out_of_time_test"], ["2025-11-28"])
        self.assertEqual(sealed["universe_rule_2026"]["passing_on_all_three_days"], ["INTC"])
        self.assertEqual(sealed["days"]["train"],
                         ["2025-12-08", "2025-12-09", "2025-12-10"])


if __name__ == "__main__":
    unittest.main()

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from src.commands import snapshot_results

AFTER_SHARE = ("reaction,latency_ns,after_share,band_low,band_high\n"
               "same,1000,0.99,0.98,1.0\n"
               "same,30000,0.7537241,0.7323983,0.7725983\n")


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def make_results(root):
    """A fixture repository holding only a results/ directory."""
    write(root / "results/race-timing-summary/after_share.csv", AFTER_SHARE)
    write(root / "results/race-timing-summary/summary.json", json.dumps({"peak": 33.5}))
    write(root / "results/race-timing-summary/big.csv", "x\n" * 100)
    write(root / "results/queue-race/stability/table.csv", "a,b\n1,2\n")
    write(root / "results/queue-race/stability/RUN_SUMMARY.md", "# Summary\n")
    write(root / "results/queue-race/stability/plot.png", "not a table\n")
    write(root / "results/sweep/a.csv", "a\n1\n")
    write(root / "results/sweep/b.csv", "b\n2\n")
    write(root / "results/sweep/notes.txt", "notes\n")
    write(root / "results/huge-run/data.csv", "y\n" * 600)


class SnapshotResultsTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        make_results(self.root)
        self.base = self.root / "artifacts/results-snapshot"

    def run_snapshot(self, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            snapshot_results.main(["--repo", str(self.root), *args])
        return json.loads((self.base / "provenance.json").read_text(encoding="utf-8"))

    def cite_list(self, *lines):
        path = self.root / "cited.txt"
        write(path, "\n".join(lines) + "\n")
        return str(path)

    def test_cite_list_file_directory_and_glob(self):
        cited = self.cite_list("# a comment line", "",
                               "results/race-timing-summary/after_share.csv",
                               "queue-race/stability/  # a directory",
                               "results/sweep/*.csv")
        provenance = self.run_snapshot("--cite-list", cited)
        copied = {item["path"]: item for item in provenance["files"]}
        self.assertEqual(sorted(copied), [
            "queue-race/stability/RUN_SUMMARY.md",
            "queue-race/stability/table.csv",
            "race-timing-summary/after_share.csv",
            "sweep/a.csv", "sweep/b.csv"])  # no plot.png, notes.txt or uncited big.csv
        self.assertEqual(copied["race-timing-summary/after_share.csv"]["bytes"],
                         len(AFTER_SHARE.encode()))
        self.assertEqual(provenance["missing_cited"], [])
        self.assertEqual((self.base / "race-timing-summary/after_share.csv")
                         .read_text(encoding="utf-8"), AFTER_SHARE)

    def test_extra_directory_takes_every_file(self):
        provenance = self.run_snapshot("--extra", "results/sweep")
        copied = [item["path"] for item in provenance["files"]]
        self.assertIn("sweep/notes.txt", copied)

    def test_default_list_is_the_current_snapshot(self):
        cited = self.cite_list("results/race-timing-summary/after_share.csv",
                               "results/queue-race/stability/")
        first = self.run_snapshot("--cite-list", cited,
                                  "--extra", "results/huge-run/data.csv", "--max-bytes", "1000")
        self.assertEqual(first["refused_over_limit"],
                         [{"path": "huge-run/data.csv", "bytes": 1200}])
        write(self.root / "results/queue-race/stability/table.csv", "a,b\n3,4\n")
        write(self.root / "results/queue-race/stability/new.csv", "c\n5\n")
        second = self.run_snapshot("--max-bytes", "1000")
        self.assertEqual([item["path"] for item in second["files"]],
                         [item["path"] for item in first["files"]])  # new.csv not listed
        self.assertEqual(second["refused_over_limit"], first["refused_over_limit"])
        hashes = {item["path"]: item["sha256"] for item in second["files"]}
        old = {item["path"]: item["sha256"] for item in first["files"]}
        self.assertNotEqual(hashes["queue-race/stability/table.csv"],
                            old["queue-race/stability/table.csv"])
        self.assertEqual(hashes["race-timing-summary/after_share.csv"],
                         old["race-timing-summary/after_share.csv"])

    def test_missing_listed_file_refuses_and_keeps_the_snapshot(self):
        self.run_snapshot("--cite-list", self.cite_list("results/sweep/a.csv"))
        before = (self.base / "provenance.json").read_bytes()
        (self.root / "results/sweep/a.csv").unlink()
        with self.assertRaises(SystemExit) as raised:
            self.run_snapshot()
        self.assertIn("sweep/a.csv", str(raised.exception))
        self.assertEqual((self.base / "provenance.json").read_bytes(), before)
        self.assertTrue((self.base / "sweep/a.csv").exists())

    def test_allow_missing_records_the_path(self):
        cited = self.cite_list("results/nowhere/table.csv", "results/sweep/a.csv")
        provenance = self.run_snapshot("--cite-list", cited, "--allow-missing")
        self.assertEqual(provenance["missing_cited"], ["results/nowhere/table.csv"])
        self.assertIn("sweep/a.csv", [item["path"] for item in provenance["files"]])
        # The missing path stays listed: a plain rerun still asks for it and stops.
        with self.assertRaises(SystemExit) as raised:
            self.run_snapshot()
        self.assertIn("nowhere/table.csv", str(raised.exception))
        again = self.run_snapshot("--allow-missing")
        self.assertEqual(again["missing_cited"], ["results/nowhere/table.csv"])

    def test_no_snapshot_yet_and_no_list_copies_nothing(self):
        provenance = self.run_snapshot()
        self.assertEqual(provenance["files"], [])

    def test_output_inside_results_is_refused(self):
        with self.assertRaises(SystemExit):
            self.run_snapshot("--output", str(self.root / "results/snap"))
        self.assertFalse((self.root / "results/snap").exists())

    def test_directory_kind(self):
        kind = snapshot_results.directory_kind
        self.assertTrue(kind(Path("x/table.csv")))
        self.assertTrue(kind(Path("x/RUN_SUMMARY.md")))
        self.assertTrue(kind(Path("x/run_info.json")))
        self.assertFalse(kind(Path("x/notes.md")))
        self.assertFalse(kind(Path("x/plot.png")))


if __name__ == "__main__":
    unittest.main()

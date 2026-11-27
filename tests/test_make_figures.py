import tempfile
import unittest
from pathlib import Path

try:
    import matplotlib  # noqa: F401
except ImportError:  # pragma: no cover
    matplotlib = None

from src.commands.make_figures import FIGURES, make_all

CURVE = "group,fit,policy,bound,latency_ns,saving,always_post\n{rows}"


def write_curve(path):
    path.parent.mkdir(parents=True)
    rows = "".join(f"all,f2f4__contract,{policy},{bound},{latency},{1500 - i},{1400 - i}\n"
                   for policy in ("saving_teacher_zero", "saving_tree_int8_zero")
                   for bound in ("pessimistic", "optimistic")
                   for i, latency in enumerate((100, 1000, 30000, 1000000)))
    path.write_text(CURVE.format(rows=rows), encoding="utf-8")


class MakeFiguresTest(unittest.TestCase):
    @unittest.skipIf(matplotlib is None, "matplotlib missing")
    def test_synthetic_curve_is_made_and_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            res, out1, out2 = Path(tmp, "res"), Path(tmp, "o1"), Path(tmp, "o2")
            write_curve(res / "t66-saving-oot/curve.csv")
            for out in (out1, out2):
                made, skipped = make_all(res, out)
                self.assertEqual(made, ["fig_saving_latency"])
                self.assertEqual(len(skipped), len(FIGURES) - 1)
                for ext in ("pdf", "png"):
                    self.assertGreater((out / f"fig_saving_latency.{ext}").stat().st_size, 1000)
            for ext in ("pdf", "png"):
                self.assertEqual((out1 / f"fig_saving_latency.{ext}").read_bytes(),
                                 (out2 / f"fig_saving_latency.{ext}").read_bytes())
            self.assertIn("fig_saving_latency",
                          (out1 / "CAPTIONS.md").read_text(encoding="utf-8"))

    @unittest.skipIf(matplotlib is None, "matplotlib missing")
    def test_empty_results_skip_everything(self):
        with tempfile.TemporaryDirectory() as tmp:
            made, skipped = make_all(Path(tmp, "none"), Path(tmp, "out"))
            self.assertEqual(made, [])
            self.assertEqual(len(skipped), len(FIGURES))


if __name__ == "__main__":
    unittest.main()

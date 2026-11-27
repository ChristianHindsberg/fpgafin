"""T75 options: fitting on the symbol-days present, and scoring a model that is not T65's."""

import json
import tempfile
import unittest
from pathlib import Path

from src.commands import itch_saving_fidelity as fid
from src.commands import itch_saving_oot as oot
from src.commands._run_info import file_sha256


class FittingPartsTest(unittest.TestCase):
    def test_missing_symbol_days_stop_the_run_unless_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "components" / "d1").mkdir(parents=True)
            (out / "components" / "d2").mkdir(parents=True)
            with self.assertRaises(SystemExit):
                fid.fitting_parts(out, ["d1"], ["AAA"], [0] * 20)
            with self.assertRaises(SystemExit) as stop:    # allowed, but d1 has nothing
                fid.fitting_parts(out, ["d1", "d2"], ["AAA"], [0] * 20, allow_missing=True)
            self.assertIn("days_without_components", str(stop.exception))


class CheckHashesTest(unittest.TestCase):
    def test_a_non_frozen_model_passes_only_when_asked(self):
        with tempfile.TemporaryDirectory() as tmp:
            models = Path(tmp)
            (models / "f2f4__contract").mkdir()
            path = models / "f2f4__contract" / "saving-policy.json"
            path.write_text("{}", encoding="utf-8")
            (models / "hashes.json").write_text(json.dumps(
                {"sha256": {"f2f4__contract/saving-policy.json": file_sha256(path)}}),
                encoding="utf-8")
            with self.assertRaises(SystemExit):
                oot.check_hashes(models)
            self.assertIn("sha256", oot.check_hashes(models, frozen=False))
            path.write_text("{ }", encoding="utf-8")            # tampered after recording
            with self.assertRaises(SystemExit):
                oot.check_hashes(models, frozen=False)


if __name__ == "__main__":
    unittest.main()

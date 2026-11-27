import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "boards" / "nexys_a7"


class NexysBuildScriptTests(unittest.TestCase):
    def test_every_source_and_constraint_in_build_tcl_exists(self):
        # $generated defaults to rtl/generated (GENERATED_DIR overrides it for eth/uart_itch).
        text = (BOARD / "build.tcl").read_text().replace("$board", "boards/nexys_a7")
        text = text.replace("$generated", "rtl/generated")
        paths = set(re.findall(r"[\w/]+\.(?:sv|xdc)\b", text))
        self.assertGreaterEqual(len(paths), 12)
        for path in sorted(paths):
            self.assertTrue((ROOT / path).is_file(), path)

    def test_each_design_has_one_top_and_constraint_file(self):
        text = (BOARD / "build.tcl").read_text()
        for design, top in (("led", "fpgafin_nexys_led_top"),
                            ("uart", "fpgafin_nexys_uart_loopback_top"),
                            ("model", "fpgafin_nexys_model_uart_top")):
            self.assertRegex(text, rf"{design} \{{\s*set top {top}\b")
            module = re.search(rf"module {top}\b", "".join(
                p.read_text() for p in BOARD.glob("*_top.sv")))
            self.assertIsNotNone(module, top)


if __name__ == "__main__":
    unittest.main()

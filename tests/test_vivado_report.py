import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from src.hardware.vivado_report import achievable_period_ns, parse_reports

ROOT = Path(__file__).resolve().parents[1]

# Excerpts in the layout of Vivado's routed reports for an out-of-context
# block build (boards/nexys_a7/ooc.tcl, core "tree", 10 ns, timing missed).
OOC_UTILIZATION = """\
| Tool Version : Vivado v.2025.2 (lin64) Build 6299465 Fri Nov 14 12:34:56 MST 2025
| Design       : fpgafin_itch_tree
| Design State : Routed
+----------------------------+-------+-------+------------+-----------+-------+
|          Site Type         |  Used | Fixed | Prohibited | Available | Util% |
+----------------------------+-------+-------+------------+-----------+-------+
| Slice LUTs                 |  2523 |     0 |          0 |     63400 |  3.98 |
| Slice Registers            |   993 |     0 |          0 |    126800 |  0.78 |
| Block RAM Tile             |     0 |     0 |          0 |       135 |  0.00 |
| DSPs                       |     0 |     0 |          0 |       240 |  0.00 |
"""
OOC_TIMING = """\
---------------------------------------------------------------------------------------
| Tool Version : Vivado v.2025.2 (lin64) Build 6299465 Fri Nov 14 12:34:56 MST 2025
| Date         : Mon Oct 12 10:00:00 2026
| Host         : labhost running 64-bit Ubuntu 24.04 LTS
| Command      : report_timing_summary -max_paths 10 -file timing_route.rpt
| Design       : fpgafin_itch_tree
| Device       : 7a100t-csg324
| Speed File   : -1  PRODUCTION 1.23 2018-06-13
| Design State : Routed
---------------------------------------------------------------------------------------

------------------------------------------------------------------------------------------------
| Design Timing Summary
| ---------------------
------------------------------------------------------------------------------------------------

    WNS(ns)      TNS(ns)  TNS Failing Endpoints  TNS Total Endpoints      WHS(ns)      THS(ns)
    -------      -------  ---------------------  -------------------      -------      -------
     -1.250      -42.817                     61                 1985        0.052        0.000


------------------------------------------------------------------------------------------------
| Clock Summary
| -------------
------------------------------------------------------------------------------------------------

Clock  Waveform(ns)       Period(ns)      Frequency(MHz)
-----  ------------       ----------      --------------
clk    {0.000 5.000}      10.000          100.000


------------------------------------------------------------------------------------------------
| Intra Clock Table
"""
OOC_SUMMARY = """\
core tree
top fpgafin_itch_tree
period_ns 10
wns_ns -1.250
whs_ns 0.052
achievable_period_ns 11.250
"""


class VivadoReportTests(unittest.TestCase):
    def test_extracts_only_explicit_routed_fields(self):
        utilization = """| Slice LUTs | 1,234 | 0 | 63,400 |
| Slice Registers | 2,345 | 0 | 126,800 |
| Block RAM Tile | 12 | 0 | 135 |
| DSPs | 3 | 0 | 240 |"""
        timing = "WNS(ns)  TNS(ns)\n0.314  -1.00\n"
        got = parse_reports(utilization, timing)
        self.assertEqual(got["slice_luts"], 1234)
        self.assertEqual(got["block_ram_tiles"], 12)
        self.assertEqual(got["wns_ns"], 0.314)
        self.assertEqual(got["tns_ns"], -1.0)
        self.assertIsNone(got["power_w"])
        self.assertIsNone(got["period_ns"])
        self.assertIsNone(got["achievable_period_ns"])

    def test_half_tile_block_ram(self):
        got = parse_reports("| Block RAM Tile | 1.5 | 0 | 135 |", "")
        self.assertEqual(got["block_ram_tiles"], 1.5)

    def test_missing_fields_stay_missing(self):
        got = parse_reports("", "")
        self.assertIsNone(got["slice_luts"])
        self.assertIsNone(got["wns_ns"])
        for key in ("core", "top", "period_ns", "vivado_version", "achievable_period_ns"):
            self.assertIsNone(got[key], key)


class OutOfContextReportTests(unittest.TestCase):
    def test_ooc_fixture_reads_version_top_period_and_achievable_period(self):
        got = parse_reports(OOC_UTILIZATION, OOC_TIMING, core="tree")
        self.assertEqual((got["core"], got["top"]), ("tree", "fpgafin_itch_tree"))
        self.assertEqual(got["vivado_version"], "2025.2")
        self.assertEqual(got["period_ns"], 10.0)
        self.assertEqual((got["wns_ns"], got["tns_ns"]), (-1.25, -42.817))
        # Missed timing at 10 ns: the achievable period at this placement is 11.25 ns.
        self.assertEqual(got["achievable_period_ns"], 11.25)
        self.assertEqual((got["slice_luts"], got["slice_registers"], got["dsps"]),
                         (2523, 993, 0))

    def test_explicit_build_records_override_the_report(self):
        got = parse_reports(OOC_UTILIZATION, OOC_TIMING, core="tree", period_ns=20,
                            vivado_version="2026.1")
        self.assertEqual((got["period_ns"], got["vivado_version"]), (20.0, "2026.1"))
        self.assertEqual(got["achievable_period_ns"], 21.25)

    def test_several_clocks_leave_the_period_unknown(self):
        timing = OOC_TIMING.replace(
            "clk    {0.000 5.000}      10.000          100.000\n",
            "clk    {0.000 5.000}      10.000          100.000\n"
            "eth    {0.000 10.000}     20.000          50.000\n")
        got = parse_reports(OOC_UTILIZATION, timing)
        self.assertIsNone(got["period_ns"])
        self.assertIsNone(got["achievable_period_ns"])

    def test_achievable_period(self):
        self.assertEqual(achievable_period_ns(20, 7.743), 12.257)
        self.assertEqual(achievable_period_ns("10", -0.5), 10.5)
        self.assertIsNone(achievable_period_ns(None, 1.0))
        self.assertIsNone(achievable_period_ns(20, None))


class OutOfContextManifestTests(unittest.TestCase):
    def _manifest_module(self):
        spec = importlib.util.spec_from_file_location(
            "nexys_manifest", ROOT / "boards" / "nexys_a7" / "manifest.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_ooc_manifest_records_core_top_period_and_version(self):
        module = self._manifest_module()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "sources.txt").write_text("rtl/generated/fpgafin_itch_tree.sv\n")
            (out / "tool_version.txt").write_text("2025.2\n")
            (out / "part.txt").write_text("xc7a100tcsg324-1\n")
            (out / "timing_summary.txt").write_text(OOC_SUMMARY)
            (out / "utilization_route.rpt").write_text(OOC_UTILIZATION)
            (out / "timing_route.rpt").write_text(OOC_TIMING)
            got = module.manifest(out, "ooc-tree")
        self.assertEqual(got["stage"], "ooc-tree-out-of-context")
        self.assertEqual((got["core"], got["top"]), ("tree", "fpgafin_itch_tree"))
        self.assertEqual((got["period_ns"], got["achievable_period_ns"]), (10.0, 11.25))
        self.assertEqual(got["vivado_version"], "2025.2")
        self.assertIn("boards/nexys_a7/ooc.tcl", got["inputs_sha256"])
        self.assertIn("rtl/generated/fpgafin_itch_tree.sv", got["inputs_sha256"])
        self.assertNotIn("boards/nexys_a7/build.tcl", got["inputs_sha256"])
        self.assertIn("timing_summary.txt", got["outputs_sha256"])
        self.assertNotIn("programming_observed", got)
        self.assertIsInstance(got["git_tracked_dirty"], bool)
        routed = got["routed_report"]
        self.assertEqual((routed["core"], routed["period_ns"]), ("tree", 10.0))

    def test_eth_manifest_records_generated_dir_and_tree_role(self):
        module = self._manifest_module()
        with tempfile.TemporaryDirectory() as tmp:
            out, generated = Path(tmp) / "build", Path(tmp) / "cores"
            out.mkdir()
            generated.mkdir()
            names = [f"fpgafin_itch_{core}.sv" for core in ("serial", "pipelined", "tree")]
            for name in names:
                (generated / name).write_text(f"// {name}\n")
            (generated / "fpgafin_itch_models.json").write_text(json.dumps(
                {"tree_role": "protection", "tree_artifact_sha256": "ab",
                 "mlp_artifact_sha256": "cd"}))
            sources = [(generated / name).as_posix() for name in names]
            (out / "sources.txt").write_text("\n".join(sources) + "\n")
            (out / "generated_dir.txt").write_text(generated.as_posix() + "\n")
            (out / "tool_version.txt").write_text("2025.2\n")
            (out / "part.txt").write_text("xc7a100tcsg324-1\n")
            got = module.manifest(out, "eth")
        entry = got["generated_dir"]
        self.assertEqual((entry["path"], entry["tree_role"], entry["tree_artifact_sha256"]),
                         (generated.as_posix(), "protection", "ab"))
        self.assertEqual(len(entry["models_json_sha256"]), 64)
        self.assertTrue(all(source in got["inputs_sha256"] for source in sources))

    def test_ooc_manifest_records_a_sweep_generated_dir(self):
        module = self._manifest_module()
        with tempfile.TemporaryDirectory() as tmp:
            out, generated = Path(tmp) / "build", Path(tmp) / "tree-t16-d3"
            out.mkdir()
            generated.mkdir()
            (generated / "fpgafin_itch_tree.sv").write_text("// tree\n")
            (generated / "fpgafin_itch_models.json").write_text(json.dumps(
                {"sweep_point": "tree-t16-d3", "tree_role": "sweep",
                 "tree_artifact_sha256": "ab", "mlp_artifact_sha256": None}))
            source = (generated / "fpgafin_itch_tree.sv").as_posix()
            (out / "sources.txt").write_text(source + "\n")
            (out / "generated_dir.txt").write_text(generated.as_posix() + "\n")
            (out / "tool_version.txt").write_text("2025.2\n")
            (out / "part.txt").write_text("xc7a100tcsg324-1\n")
            (out / "timing_summary.txt").write_text(OOC_SUMMARY)
            got = module.manifest(out, "ooc-tree")
        entry = got["generated_dir"]
        self.assertEqual((entry["path"], entry["tree_role"], entry["tree_artifact_sha256"]),
                         (generated.as_posix(), "sweep", "ab"))
        self.assertEqual(len(entry["models_json_sha256"]), 64)
        self.assertIn(source, got["inputs_sha256"])
        self.assertEqual(got["core"], "tree")

    def test_unknown_ooc_core_is_refused(self):
        module = self._manifest_module()
        with self.assertRaises(ValueError):
            module.manifest(Path("."), "ooc-nonsense")


if __name__ == "__main__":
    unittest.main()

"""The must-complete saving tree as a single-head RTL research core (T69)."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

from src.commands.saving_tree_rtl import (
    COMMITTED_DIR,
    MODULE,
    OUTPUT_PORT,
    generate,
    golden_cases,
)
from src.deployment.bundle import export_bundle
from src.deployment.tree import load_tree_bundle, tree_head_reference
from src.hardware.tree_rtl import render_single_head_tree_rtl, render_tree_rtl
from src.research.must_complete_saving import SCHEMA, saving_tree_score
from tests.artifacts import WIDTH, mlp_artifact, protection_tree_artifact, tree_artifact
from tests.itch_core_sim import run_stream
from tests.rtl_sim import requires_iverilog

ROOT = Path(__file__).resolve().parents[1]
# The real core, generated locally from the frozen T65 f2f4__contract tree.
REAL_DIR = ROOT / "results" / "t69-saving-tree-rtl"


def saving_artifact(source=None):
    """A synthetic single-head saving artifact (the fill head of the test tree)."""
    head = (source or tree_artifact())["heads"]["fill_probability"]
    return {"schema": SCHEMA, "feature_names": [f"f{i}" for i in range(WIDTH)],
            "input": "signed_int8_saturating", "output": "saving_half_shares", "head": head}


class SingleHeadRenderTests(unittest.TestCase):
    def test_two_head_render_is_unchanged_by_the_shared_body(self):
        source, info = render_tree_rtl(tree_artifact(), "fpgafin_itch_tree")
        self.assertIn("output logic signed [7:0] fill_probability,", source)
        self.assertIn("output logic signed [7:0] conditional_markout\n);", source)
        self.assertIn("  assign conditional_markout = mark_out;\nendmodule\n", source)
        self.assertEqual(info["latency_cycles"], 3)

    def test_single_head_has_one_output_and_the_head_structure(self):
        artifact = saving_artifact()
        source, info = render_single_head_tree_rtl(
            artifact["head"], artifact["feature_names"], "dut", output_port="saving_score",
            comment=["test"])
        self.assertTrue(source.startswith("// test\n"))
        self.assertIn("output logic signed [7:0] saving_score\n);", source)
        self.assertNotIn("fill_probability", source)
        self.assertEqual(info["structure"]["trees"], len(artifact["head"]["trees"]))
        with self.assertRaises(ValueError):
            render_single_head_tree_rtl(artifact["head"], artifact["feature_names"], "dut",
                                        output_port="bad port", comment=[])


class GoldenCaseTests(unittest.TestCase):
    def test_cases_cover_extremes_split_edges_and_are_unique(self):
        head = saving_artifact()["head"]
        cases = golden_cases(head, WIDTH, seed=3, random_rows=50)
        rows = [row for _, row in cases]
        self.assertEqual(len(rows), len(set(rows)))
        names = [name for name, _ in cases]
        self.assertEqual(names[:3], ["zero", "all_positive_max", "all_negative_min"])
        self.assertTrue(all(-128 <= v <= 127 for row in rows for v in row))
        node = next(n for n in head["trees"][0]["nodes"] if "leaf" not in n)
        at = dict(cases)["edge_t0_n0_at"]
        above = dict(cases).get("edge_t0_n0_above")
        self.assertEqual(at[node["feature"]], max(-128, min(127, node["threshold"])))
        if above is not None:
            self.assertEqual(above[node["feature"]], max(-128, min(127, node["threshold"] + 1)))
        self.assertEqual(cases, golden_cases(head, WIDTH, seed=3, random_rows=50))


class GenerateTests(unittest.TestCase):
    def test_generate_writes_core_description_and_two_slot_bundle(self):
        artifact = saving_artifact()
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "core"
            description = generate(artifact, out, source_sha256="ab" * 32, random_rows=40)
            self.assertEqual(sorted(p.name for p in out.iterdir()), [
                "bundle-tree", "fpgafin_itch_models.json", f"{MODULE}.sv"])
            on_disk = json.loads((out / "fpgafin_itch_models.json").read_text())
            loaded = load_tree_bundle(out / "bundle-tree")
            source = (out / f"{MODULE}.sv").read_text()
            with self.assertRaisesRegex(ValueError, "immutable"):
                generate(artifact, out, source_sha256="ab" * 32)
        self.assertEqual(on_disk, description)
        self.assertEqual(description["tree_role"], "saving")
        self.assertEqual(description["latency_cycles"], {"tree": 3})
        inputs = np.asarray(description["golden_inputs"], dtype=np.int64)
        expected = saving_tree_score(artifact, inputs).tolist()
        self.assertEqual(description["golden_saving_outputs"], expected)
        self.assertEqual(expected, [tree_head_reference(artifact["head"], row)[0]
                                    for row in inputs.tolist()])
        self.assertEqual(loaded["cases"], len(inputs))
        self.assertEqual(loaded["manifest"]["source_model"]["artifact_sha256"],
                         description["tree_artifact_sha256"])
        self.assertIn(f"module {MODULE} (", source)
        self.assertIn(f"output logic signed [7:0] {OUTPUT_PORT}", source)

    def test_refuses_rtl_generated_and_other_schemas(self):
        with self.assertRaisesRegex(ValueError, "rtl/generated"):
            generate(saving_artifact(), COMMITTED_DIR, source_sha256="0" * 64)
        with tempfile.TemporaryDirectory() as directory, \
                self.assertRaisesRegex(ValueError, "expected"):
            generate(dict(saving_artifact(), schema="other"), directory,
                     source_sha256="0" * 64)


@requires_iverilog
class SingleHeadSimulationTests(unittest.TestCase):
    def test_single_head_core_matches_the_integer_reference(self):
        for source in (tree_artifact(), protection_tree_artifact()):
            artifact = saving_artifact(source)
            rtl, info = render_single_head_tree_rtl(
                artifact["head"], artifact["feature_names"], "saving_dut",
                output_port=OUTPUT_PORT, comment=["test"])
            cases = golden_cases(artifact["head"], WIDTH, seed=5, random_rows=150)
            inputs = np.asarray([row for _, row in cases], dtype=np.int64)
            expected = saving_tree_score(artifact, inputs)[:, None]
            with self.subTest(status=source.get("status")):
                run_stream(self, rtl, "saving_dut", inputs, expected, info["latency_cycles"],
                           ports=(OUTPUT_PORT,))


@requires_iverilog
@unittest.skipUnless((REAL_DIR / "fpgafin_itch_models.json").exists(),
                     "the T69 saving core is generated locally (results/ is not in Git)")
class RealSavingCoreTests(unittest.TestCase):
    def test_real_core_reproduces_its_golden_outputs(self):
        description = json.loads((REAL_DIR / "fpgafin_itch_models.json").read_text(
            encoding="utf-8"))
        inputs = np.asarray(description["golden_inputs"], dtype=np.int64)
        expected = np.asarray(description["golden_saving_outputs"], dtype=np.int64)[:, None]
        run_stream(self, (REAL_DIR / f"{MODULE}.sv").read_text(encoding="utf-8"), MODULE,
                   inputs, expected, description["latency_cycles"]["tree"],
                   ports=(OUTPUT_PORT,))


@unittest.skipUnless(shutil.which("g++"), "g++ is required for the C++ tree oracle")
class CppOracleTests(unittest.TestCase):
    """The C++ tree oracle replays the two-slot bundle's golden vectors (synthetic head)."""

    def test_model_benchmark_replays_the_two_slot_bundle(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "model_benchmark"
            subprocess.run([
                "g++", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror",
                f"-I{ROOT / 'cpp' / 'include'}", "-isystem", str(ROOT / "third_party"),
                *(str(ROOT / "cpp" / "src" / name) for name in
                  ("artifact_loader.cpp", "inference.cpp", "tree_inference.cpp")),
                str(ROOT / "cpp" / "apps" / "model_benchmark.cpp"), "-o", str(executable),
                *(["-static"] if sys.platform == "win32" else []),
            ], check=True, cwd=ROOT, capture_output=True, text=True)
            export_bundle(mlp_artifact(), root / "mlp", provenance={
                "model_version": "test", "candidate_id": "m", "feature_schema_version": "itch-v1",
                "dataset_version": "synthetic", "git_commit": "0" * 40, "git_dirty": True})
            description = generate(saving_artifact(), root / "core", source_sha256="0" * 64,
                                   random_rows=40)
            out = subprocess.run([executable, root / "mlp", root / "core" / "bundle-tree", "10"],
                                 check=True, capture_output=True, text=True)
        result = json.loads(out.stdout)
        self.assertEqual(result["status"], "bit_exact_pass")
        self.assertEqual(result["golden_examples"], len(description["golden_inputs"]))


if __name__ == "__main__":
    unittest.main()

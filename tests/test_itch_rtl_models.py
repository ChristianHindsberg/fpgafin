import tempfile
import unittest
from pathlib import Path

import numpy as np

from src.deployment.bundle import default_golden_inputs
from src.deployment.mlp import integer_student_batch
from src.deployment.tree import tree_student_batch
from src.hardware.mlp_pipelined_rtl import render_pipelined_mlp_rtl
from src.hardware.tree_rtl import render_tree_rtl
from tests.artifacts import (
    WIDTH,
    mlp_artifact,
    protection_tree_artifact,
    tree_artifact,
)
from tests.itch_core_sim import check_generated_dir, run_stream
from tests.rtl_sim import requires_iverilog


def vectors(seed=13, random_rows=200):
    golden = [row for _, row in default_golden_inputs(WIDTH)]
    rng = np.random.default_rng(seed)
    return np.asarray(golden + rng.integers(-128, 128, (random_rows, WIDTH)).tolist(),
                      dtype=np.int64)


@requires_iverilog
class GeneratedModelRtlTests(unittest.TestCase):
    def test_pipelined_mlp_matches_integer_reference(self):
        artifact = mlp_artifact()
        source, info = render_pipelined_mlp_rtl(artifact, "mlp_dut")
        inputs = vectors()
        run_stream(self, source, "mlp_dut", inputs, integer_student_batch(artifact, inputs),
                   info["latency_cycles"])

    def test_tree_matches_integer_reference(self):
        artifact = tree_artifact()
        source, info = render_tree_rtl(artifact, "tree_dut")
        inputs = vectors(14)
        run_stream(self, source, "tree_dut", inputs, tree_student_batch(artifact, inputs),
                   info["latency_cycles"])


GENERATED = Path(__file__).resolve().parents[1] / "rtl" / "generated"


@requires_iverilog
@unittest.skipUnless((GENERATED / "fpgafin_itch_models.json").exists(),
                     "the generated itch-v1 cores are missing")
class CommittedItchCoresTests(unittest.TestCase):
    """The generated cores in rtl/generated reproduce their recorded golden outputs."""

    def test_pipelined_core(self):
        self.assertEqual(check_generated_dir(self, GENERATED, ["pipelined"]), ["pipelined"])

    def test_tree_core(self):
        self.assertEqual(check_generated_dir(self, GENERATED, ["tree"]), ["tree"])

    def test_serial_core(self):
        self.assertEqual(check_generated_dir(self, GENERATED, ["serial"]), ["serial"])


class TreeArtifactGenerationTests(unittest.TestCase):
    """generate_itch_rtl --tree-artifact: another tree in the tree slot."""

    @classmethod
    def setUpClass(cls):
        cls.mlp = mlp_artifact()
        cls.posting = tree_artifact()
        cls.protection = protection_tree_artifact()

    def _write(self, root, name, artifact):
        import json
        path = Path(root) / name
        path.write_text(json.dumps(artifact), encoding="utf-8")
        return path

    def test_tree_artifact_records_role_and_protection_golden_vectors(self):
        import json

        from src.commands.generate_itch_rtl import main
        with tempfile.TemporaryDirectory() as directory:
            mlp = self._write(directory, "mlp.json", self.mlp)
            tree = self._write(directory, "protection.json", self.protection)
            out = Path(directory) / "cores"
            main([str(mlp), "--tree-artifact", str(tree), "--output-dir", str(out)])
            description = json.loads((out / "fpgafin_itch_models.json").read_text())
            source = (out / "fpgafin_itch_tree.sv").read_text()
            self.assertEqual(sorted(p.name for p in out.iterdir()), [
                "fpgafin_itch_models.json", "fpgafin_itch_pipelined.sv",
                "fpgafin_itch_serial.sv", "fpgafin_itch_tree.sv"])
        self.assertEqual(description["tree_role"], "protection")
        self.assertEqual(description["tree_artifact_status"], "protection_research_model")
        self.assertEqual(description["tree_artifact_source"], tree.as_posix())
        self.assertEqual(description["tree_artifact_sha256"],
                         self.protection["artifact_sha256"])
        inputs = np.asarray(description["golden_inputs"], dtype=np.int64)
        self.assertEqual(description["golden_tree_outputs"],
                         tree_student_batch(self.protection, inputs).tolist())
        self.assertNotEqual(description["golden_tree_outputs"],
                            tree_student_batch(self.posting, inputs).tolist())
        self.assertEqual(description["golden_mlp_outputs"],
                         integer_student_batch(self.mlp, inputs).tolist())
        self.assertEqual(source, render_tree_rtl(self.protection, "fpgafin_itch_tree")[0])

    def test_default_output_has_no_role(self):
        from src.commands.generate_itch_rtl import generate
        with tempfile.TemporaryDirectory() as directory:
            description = generate(self.mlp, self.posting, directory)
        self.assertNotIn("tree_role", description)
        self.assertEqual(list(description)[:5], [
            "schema", "feature_names", "mlp_artifact_sha256", "tree_artifact_sha256",
            "latency_cycles"])

    def test_role_tree_is_never_written_to_rtl_generated(self):
        from src.commands.generate_itch_rtl import generate
        with self.assertRaisesRegex(ValueError, "rtl/generated"):
            generate(self.mlp, self.protection, GENERATED, tree_role="protection")
        other = dict(self.protection, feature_names=[f"g{i}" for i in range(WIDTH)])
        with tempfile.TemporaryDirectory() as directory, \
                self.assertRaisesRegex(ValueError, "feature order"):
            generate(self.mlp, other, directory, tree_role="protection")

    def test_cli_needs_exactly_one_tree(self):
        from src.commands.generate_itch_rtl import main
        with tempfile.TemporaryDirectory() as directory:
            mlp = self._write(directory, "mlp.json", self.mlp)
            tree = self._write(directory, "tree.json", self.posting)
            for argv in ([str(mlp)], [str(mlp), str(tree), "--tree-artifact", str(tree)]):
                with self.assertRaises(SystemExit):
                    main([*argv, "--output-dir", str(Path(directory) / "out")])


if __name__ == "__main__":
    unittest.main()

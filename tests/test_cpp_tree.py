import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from src.deployment.bundle import export_bundle
from src.deployment.tree import export_tree_bundle
from tests.artifacts import mlp_artifact, tree_artifact

ROOT = Path(__file__).resolve().parents[1]
PROVENANCE = {"model_version": "test", "feature_schema_version": "itch-v1",
              "dataset_version": "synthetic", "git_commit": "0" * 40, "git_dirty": True}


@unittest.skipUnless(shutil.which("g++"), "g++ is required for the C++ references")
class CppTreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        root = Path(cls.directory.name)
        cls.executable = root / "model_benchmark"
        subprocess.run([
            "g++", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror",
            f"-I{ROOT / 'cpp' / 'include'}", "-isystem", str(ROOT / "third_party"),
            *(str(ROOT / "cpp" / "src" / name) for name in
              ("artifact_loader.cpp", "inference.cpp", "tree_inference.cpp")),
            str(ROOT / "cpp" / "apps" / "model_benchmark.cpp"), "-o", str(cls.executable),
            *(["-static"] if sys.platform == "win32" else []),
        ], check=True, cwd=ROOT, capture_output=True, text=True)
        cls.mlp = root / "mlp"
        cls.tree = root / "tree"
        export_bundle(mlp_artifact(), cls.mlp, provenance={**PROVENANCE, "candidate_id": "m"})
        export_tree_bundle(tree_artifact(), cls.tree,
                           provenance={**PROVENANCE, "candidate_id": "t"})

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_both_bundles_replay_bit_exact_and_time(self):
        out = subprocess.run([self.executable, self.mlp, self.tree, "20000"], check=True,
                             capture_output=True, text=True)
        result = json.loads(out.stdout)
        self.assertEqual(result["status"], "bit_exact_pass")
        self.assertEqual(result["golden_examples"], 45)
        for name in ("mlp", "tree"):
            self.assertGreater(result[name]["batch_ns_per_call"]["p50"], 0)

    def test_tampered_tree_bundle_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory) / "tree"
            shutil.copytree(self.tree, copy)
            data = bytearray((copy / "model.json").read_bytes())
            data[-3] ^= 1
            (copy / "model.json").write_bytes(bytes(data))
            out = subprocess.run([self.executable, self.mlp, copy, "10"], capture_output=True,
                                 text=True)
            self.assertNotEqual(out.returncode, 0)


if __name__ == "__main__":
    unittest.main()

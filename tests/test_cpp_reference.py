import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from src.deployment.bundle import export_bundle
from tests.artifacts import bundle_artifact, bundle_provenance

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("g++"), "g++ is required for the portable C++ oracle")
class CppReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory()
        cls.executable = Path(cls.build.name) / "cpu_reference"
        subprocess.run([
            "g++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
            f"-I{ROOT / 'cpp' / 'include'}", "-isystem", str(ROOT / "third_party"),
            str(ROOT / "cpp" / "src" / "artifact_loader.cpp"),
            str(ROOT / "cpp" / "src" / "inference.cpp"),
            str(ROOT / "cpp" / "apps" / "cpu_reference.cpp"),
            "-o", str(cls.executable),
            # MinGW: link the runtime statically so an older libstdc++ DLL
            # earlier on PATH (Git for Windows ships one) cannot be loaded.
            *(["-static"] if sys.platform == "win32" else []),
        ], check=True, cwd=ROOT, capture_output=True, text=True)

    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.bundle = Path(self.temporary.name) / "bundle"
        export_bundle(bundle_artifact(), self.bundle, provenance=bundle_provenance())

    def tearDown(self):
        self.temporary.cleanup()

    def test_cpp_loader_matches_every_python_golden_vector(self):
        completed = subprocess.run([self.executable, self.bundle], check=True,
                                   capture_output=True, text=True)
        result = json.loads(completed.stdout)
        self.assertEqual(result["status"], "bit_exact_pass")
        self.assertEqual(result["input_features"], 2)
        self.assertEqual(result["golden_examples"], 9)

    def test_cpp_loader_rejects_hash_mismatched_payload(self):
        weights = self.bundle / "weights.bin"
        payload = bytearray(weights.read_bytes())
        payload[-1] ^= 1
        weights.write_bytes(payload)
        completed = subprocess.run([self.executable, self.bundle], check=False,
                                   capture_output=True, text=True)
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("SHA-256", completed.stderr)


if __name__ == "__main__":
    unittest.main()

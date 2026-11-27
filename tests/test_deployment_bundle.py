import json
import struct
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from src.commands.export_deployment_bundle import run as export_command
from src.deployment.bundle import (
    FILES,
    HEADER,
    MAGICS,
    BundleValidationError,
    export_bundle,
    load_bundle,
    validate_bundle,
)
from tests.artifacts import bundle_artifact, bundle_provenance


class DeploymentBundleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def _export(self, name="bundle"):
        path = self.root / name
        return path, export_bundle(bundle_artifact(), path, provenance=bundle_provenance())

    def test_round_trip_is_deterministic_and_replays_golden_vectors(self):
        first, first_summary = self._export("first")
        second, second_summary = self._export("second")
        self.assertEqual({entry.name for entry in first.iterdir()}, FILES)
        for name in FILES:
            self.assertEqual((first / name).read_bytes(), (second / name).read_bytes())
        self.assertEqual(first_summary.bundle_sha256, second_summary.bundle_sha256)
        loaded = load_bundle(first)
        self.assertEqual(loaded.artifact, bundle_artifact())
        self.assertEqual(len(loaded.golden_inputs), 9)
        self.assertEqual(len(loaded.golden_inputs), len(loaded.golden_outputs))
        self.assertEqual(validate_bundle(first).topology, (2, 2, 1))

    def test_binary_headers_are_versioned_little_endian_and_self_sized(self):
        path, _ = self._export()
        for name, magic in MAGICS.items():
            data = (path / name).read_bytes()
            values = HEADER.unpack_from(data)
            self.assertEqual(values[0], magic)
            self.assertEqual(values[1:6], (1, 0, HEADER.size, 0x01020304, 0))
            self.assertEqual(values[-1], len(data) - HEADER.size)
        self.assertEqual(struct.unpack_from("<b", (path / "golden_inputs.bin").read_bytes(),
                                            HEADER.size)[0], 0)

    def test_file_tampering_and_truncation_fail_closed(self):
        for filename, mutation in (
                ("weights.bin", lambda data: data[:-1]),
                ("golden_outputs.bin", lambda data: data[:-1] + bytes([data[-1] ^ 1]))):
            path, _ = self._export(filename.replace(".", "-"))
            target = path / filename
            target.write_bytes(mutation(target.read_bytes()))
            with self.assertRaises(BundleValidationError) as caught:
                load_bundle(path)
            self.assertEqual(caught.exception.code, "file_hash_mismatch")

    def test_extra_file_is_rejected(self):
        path, _ = self._export()
        (path / "notes.txt").write_text("not part of the ABI")
        with self.assertRaises(BundleValidationError) as caught:
            load_bundle(path)
        self.assertEqual(caught.exception.code, "bundle_file_set")

    def test_wrong_source_hash_and_constant_heads_are_rejected_before_publish(self):
        wrong_hash = bundle_artifact()
        wrong_hash["artifact_sha256"] = "0" * 64
        constant = bundle_artifact()
        constant["heads"]["fill_probability"] = {
            "kind": "constant", "layers": [], "constant": 1,
            "output_scale": 1.0}
        unhashed = dict(constant)
        unhashed.pop("artifact_sha256")
        constant["artifact_sha256"] = sha256(json.dumps(
            unhashed, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        for index, artifact in enumerate((wrong_hash, constant)):
            destination = self.root / f"invalid-{index}"
            with self.assertRaises(BundleValidationError):
                export_bundle(artifact, destination, provenance=bundle_provenance())
            self.assertFalse(destination.exists())
            self.assertFalse(any(self.root.glob(f".{destination.name}.tmp-*")))

    def test_existing_destination_is_immutable(self):
        path, summary = self._export()
        before = {name: (path / name).read_bytes() for name in FILES}
        with self.assertRaises(BundleValidationError) as caught:
            export_bundle(bundle_artifact(), path, provenance=bundle_provenance())
        self.assertEqual(caught.exception.code, "destination_exists")
        self.assertEqual(before, {name: (path / name).read_bytes() for name in FILES})
        self.assertEqual(summary.bundle_sha256, validate_bundle(path).bundle_sha256)

    def test_golden_inputs_are_prequantized_int8_not_real_features(self):
        path = self.root / "custom"
        export_bundle(bundle_artifact(), path, provenance=bundle_provenance(),
                      golden_inputs=((127, -128), (-1, 1)))
        loaded = load_bundle(path)
        self.assertEqual(loaded.golden_inputs, ((127, -128), (-1, 1)))
        self.assertEqual(loaded.manifest["golden_contract"]["case_names"],
                         ["provided_0", "provided_1"])

    def test_command_exports_from_json_without_training_dependencies(self):
        artifact_path = self.root / "student-int8.json"
        artifact_path.write_text(json.dumps(bundle_artifact()))
        output = self.root / "command-bundle"
        result = export_command(
            artifact_path, output, model_version="fixture-v1",
            candidate_id="dense-2-2-1", feature_schema_version="fixture-features-v1",
            dataset_version="fixture-data-v1", git_commit="abc123")
        self.assertEqual(result["bundle_sha256"], validate_bundle(output).bundle_sha256)
        self.assertEqual(result["golden_examples"], 9)


if __name__ == "__main__":
    unittest.main()

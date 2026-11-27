import gzip
import hashlib
import tempfile
import unittest
from pathlib import Path

import numpy as np

from src.data import files
from src.data.itch import EVENT_FIELDS


class FilesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_dataset_round_trip(self):
        dataset = {"schema": "s", "symbol": "AAA", "day": "d1", "state_sha256": "abc",
                   "raw_features": np.arange(6, dtype=np.int64).reshape(3, 2),
                   "ref_status": np.array([0, 1, 2], dtype=np.int8)}
        (self.root / "d1").mkdir()
        path = self.root / "d1" / "AAA.npz"
        files.save_dataset(dataset, path)
        loaded = files.load_dataset(path)
        self.assertEqual(set(loaded), set(dataset))
        for key in files.SCALAR_KEYS:
            self.assertIsInstance(loaded[key], str)
            self.assertEqual(loaded[key], dataset[key])
        np.testing.assert_array_equal(loaded["raw_features"], dataset["raw_features"])
        self.assertEqual(loaded["ref_status"].dtype, np.int8)
        subset = files.load_dataset(path, keys=["ref_status"])
        self.assertEqual(set(subset), {"ref_status", *files.SCALAR_KEYS})
        sets = files.load_sets(self.root, ["d1"], ["AAA", "MISSING"])
        self.assertEqual(len(sets), 1)
        with self.assertRaisesRegex(FileNotFoundError, "no datasets for"):
            files.load_sets(self.root, ["d2"], ["AAA"])

    def test_load_events_returns_int64_fields(self):
        path = self.root / "AAA.npz"
        np.savez_compressed(path, **{name: np.arange(3, dtype=np.int32)
                                     for name in EVENT_FIELDS})
        events = files.load_events(path)
        self.assertEqual(list(events), list(EVENT_FIELDS))
        for name in EVENT_FIELDS:
            self.assertEqual(events[name].dtype, np.int64)
            np.testing.assert_array_equal(events[name], [0, 1, 2])

    def test_stream_gzip_hashes_compressed_bytes(self):
        payload = bytes(range(256)) * 100
        path = self.root / "day.gz"
        path.write_bytes(gzip.compress(payload))
        chunks = []
        sha, size = files.stream_gzip(path, chunks.append)
        raw = path.read_bytes()
        self.assertEqual(b"".join(chunks), payload)
        self.assertEqual(sha, hashlib.sha256(raw).hexdigest())
        self.assertEqual(size, len(raw))


if __name__ == "__main__":
    unittest.main()

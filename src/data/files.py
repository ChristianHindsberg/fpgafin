"""File I/O helpers for extracted ITCH events and per-symbol-day datasets.

``stream_gzip`` feeds a gzipped day to a consumer while hashing the compressed
bytes; ``load_events`` reads one extracted ``<symbol>.npz``;
``save_dataset``/``load_dataset`` write and read one dataset file; ``load_sets``
reads every existing dataset for a day and symbol grid.
"""

import gzip
import hashlib
from pathlib import Path

import numpy as np

from .itch import EVENT_FIELDS

CHUNK_BYTES = 64 << 20
SCALAR_KEYS = ("schema", "symbol", "day", "state_sha256")


def stream_gzip(path, consumer):
    """Feed decompressed chunks to ``consumer``; return (sha256, compressed bytes)."""
    digest = hashlib.sha256()
    size = 0

    class _Hashing:
        def __init__(self, handle):
            self._handle = handle

        def read(self, count=-1):
            nonlocal size
            data = self._handle.read(count)
            digest.update(data)
            size += len(data)
            return data

        def readinto(self, buffer):
            data = self.read(len(buffer))
            buffer[:len(data)] = data
            return len(data)

    with open(path, "rb") as raw:
        with gzip.GzipFile(fileobj=_Hashing(raw)) as handle:
            while True:
                chunk = handle.read(CHUNK_BYTES)
                if not chunk:
                    break
                consumer(chunk)
    return digest.hexdigest(), size


def load_events(path):
    """Load one extracted symbol file as ``{field: int64 array}``."""
    with np.load(path) as data:
        return {name: data[name].astype(np.int64, copy=False) for name in EVENT_FIELDS}


def save_dataset(dataset, path):
    arrays = {key: value for key, value in dataset.items() if key not in SCALAR_KEYS}
    arrays.update({key: np.asarray(dataset[key]) for key in SCALAR_KEYS})
    np.savez_compressed(path, **arrays)


def load_dataset(path, keys=None):
    """Load one dataset file; ``keys`` (default every array) limits what is read."""
    with np.load(path) as data:
        wanted = data.files if keys is None else [key for key in data.files
                                                  if key in keys or key in SCALAR_KEYS]
        dataset = {key: data[key] for key in wanted}
    for key in SCALAR_KEYS:
        dataset[key] = str(dataset[key])
    return dataset


def load_sets(root, days, symbols, keys=None):
    datasets = []
    for day in days:
        for symbol in symbols:
            path = Path(root) / day / f"{symbol}.npz"
            if path.exists():
                datasets.append(load_dataset(path, keys))
    if not datasets:
        raise FileNotFoundError(f"no datasets for {days}")
    return datasets

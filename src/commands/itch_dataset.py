"""Build `itch-v1` example files for every extracted symbol-day.

Usage::

    python -m src.commands.itch_dataset data/itch/derived/2025-12-08 \
        --output-dir data/itch/datasets/2025-12-08

Each ``<symbol>.npz`` from ``itch_extract`` becomes ``<symbol>.npz`` with the
arrays of :func:`src.research.itch_dataset.build_symbol_day`; ``manifest.json``
records the contract hash, counts, fill and censoring diagnostics, replay
anomalies and state hashes, and the SHA-256 of every output.
"""

import argparse
import json
import time
from pathlib import Path

from ..data.files import SCALAR_KEYS, load_dataset, load_events, save_dataset  # noqa: F401
from ..research.contract_itch import contract
from ..research.itch_dataset import build_symbol_day, training_labels
from ._run_info import file_sha256, read_json


def build_day(extract_dir, output_dir, symbols=None):
    extract_dir, output_dir = Path(extract_dir), Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    day = extract_dir.name
    document = contract()
    records = {}
    for source in sorted(extract_dir.glob("*.npz")):
        symbol = source.stem
        if symbols and symbol not in symbols:
            continue
        started = time.perf_counter()
        dataset = build_symbol_day(load_events(source), symbol=symbol, day=day)
        target = output_dir / f"{symbol}.npz"
        save_dataset(dataset, target)
        filled, observed, _, marked = training_labels(dataset)
        records[symbol] = {
            "examples": int(dataset["raw_features"].shape[0]),
            "reference_fill_observed": int(observed.sum()),
            "reference_filled": int(filled[observed].sum()),
            "reference_markout_observed": int(marked.sum()),
            "rejected_reference": int((dataset["ref_status"] == 1).sum()),
            "anomalies": dataset["anomalies"].tolist(),
            "state_sha256": dataset["state_sha256"],
            "seconds": round(time.perf_counter() - started, 2),
            "sha256": file_sha256(target),
        }
        print(json.dumps({symbol: records[symbol]}), flush=True)
    manifest = {"schema": "itch-v1-dataset-manifest", "day": day,
                "contract_sha256": document["sha256"], "contract": document,
                "source_manifest": read_json(extract_dir / "manifest.json")
                if (extract_dir / "manifest.json").exists() else None,
                "symbols": records}
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("extract_dir", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--symbol", action="append")
    args = parser.parse_args(argv)
    build_day(args.extract_dir, args.output_dir, args.symbol)


if __name__ == "__main__":
    main()

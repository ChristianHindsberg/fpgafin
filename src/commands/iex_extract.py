"""Extract IEX DEEP+ (``DPLS``) days into itch-v1 symbol files (T59).

Usage::

    python -m src.commands.iex_extract extract data/iex/20251212_IEXTP1_DPLS1.0.pcap.gz \
        --day 2025-12-12 --universe manifests/itch-universe-v1.json \
        --output-dir data/venues/iex/derived/2025-12-12

Writes ``<output-dir>/<SYMBOL>.npz`` in the ``itch_extract`` layout (so
``itch_dataset``, the book replay and the race studies read them unchanged),
``manifest.json`` (schema ``itch-extract-v1`` plus ``venue``), and
``quality.json``: the pcapng and IEX-TP counters (packets, segments, sequence
gaps) and the translation counters per symbol (``src/data/iex_deep.py``). The
book anomaly counters come from the next step (``itch_dataset``). IEX's
Historical Data Terms of Use apply to the input and the derived files: they
stay on the machine that downloaded them.
"""

import argparse
import json
from pathlib import Path

import numpy as np

from ..data.files import stream_gzip
from ..data.iex_deep import DeepPlusConverter, DeepPlusScanner
from ..data.itch import EVENT_FIELDS, stock_code
from ._run_info import file_sha256, read_json

TERMS = "IEX Historical Data Terms of Use (https://iextrading.com/trading/market-data/)"


def extract(path, day, symbols, output_dir):
    scanner = DeepPlusScanner(symbols)
    parts = []

    def consume(chunk):
        rows = scanner.feed(chunk)
        if len(rows):
            parts.append(rows)

    sha, size = stream_gzip(path, consume)
    counters = scanner.finish()
    raw = np.concatenate(parts) if parts else np.zeros((0, 9), dtype=np.int64)
    system = raw[raw[:, 2] == ord("S")]
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    files, quality, missing = {}, {}, []
    for locate, symbol in enumerate(symbols, start=1):
        own = raw[raw[:, 1] == stock_code(symbol)].copy()
        if not len(own):
            missing.append(symbol)
            continue
        # DEEP+ orders timestamps only within one (message type, symbol) pair, so
        # feed order is kept and a timestamp below an earlier one of the same
        # symbol is raised to it (counted). System events then merge by time,
        # first within a timestamp.
        monotone = np.maximum.accumulate(own[:, 0])
        clamped = int((monotone != own[:, 0]).sum())
        own[:, 0] = monotone
        merged = np.concatenate([own, system])
        merged = merged[np.lexsort((np.arange(len(merged)), merged[:, 2] != ord("S"),
                                    merged[:, 0]))]
        converter = DeepPlusConverter(symbol, day, locate=locate)
        converter.feed(merged)
        rows, quality[symbol] = converter.finish()
        quality[symbol]["time_clamped"] = clamped
        if np.any(np.diff(rows[:, 0]) < 0):
            raise AssertionError(f"{symbol}: event times decrease after the merge")
        target = output / f"{symbol}.npz"
        np.savez_compressed(target, **{name: rows[:, i] for i, name in enumerate(EVENT_FIELDS)})
        files[symbol] = {"events": int(len(rows)), "sha256": file_sha256(target)}
    manifest = {"schema": "itch-extract-v1", "venue": "iex", "feed": "DEEP+ (DPLS) v1.06",
                "day": day, "source": Path(path).name, "source_sha256": sha,
                "source_bytes": size, "decompressed_bytes": scanner.bytes_consumed,
                "symbols": files, "missing_symbols": missing, "terms": TERMS}
    (output / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    report = {"scan": counters, "per_symbol": quality,
              "note": "DEEP+ carries displayed orders only; non-displayed trades are "
                      "TRADE rows with side 0 (nondisplayed_trades)."}
    (output / "quality.json").write_text(json.dumps(report, indent=1) + "\n")
    return manifest, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("extract")
    p.add_argument("raw", type=Path, help="<date>_IEXTP1_DPLS1.0.pcap.gz")
    p.add_argument("--day", required=True, help="trading day, YYYY-MM-DD")
    p.add_argument("--universe", type=Path, required=True)
    p.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    symbols = read_json(args.universe)["symbols"]
    manifest, report = extract(args.raw, args.day, symbols, args.output_dir)
    print(json.dumps({"symbols": {s: v["events"] for s, v in manifest["symbols"].items()},
                      "missing": manifest["missing_symbols"], "scan": report["scan"]}))


if __name__ == "__main__":
    main()

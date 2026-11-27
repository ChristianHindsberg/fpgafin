"""Scan Nasdaq ITCH 5.0 sample days and extract per-symbol event files.

``scan`` streams one gzipped day and writes per-symbol activity
(adds, executions, cancels, last add price) plus the file's SHA-256.
``universe`` chooses the symbol universe from one *training* day's scan.
``extract`` streams a day again and writes one ``<symbol>.npz`` of decoded
integer events per selected symbol, including the global system events.
"""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from ..data.files import CHUNK_BYTES, load_events, stream_gzip  # noqa: F401
from ..data.itch import (
    EVENT_FIELDS,
    SYSTEM_EVENT,
    ActivityCounter,
    ItchScanner,
    stock_name,
)
from ._run_info import file_sha256, read_json


def scan(path, output):
    counter = ActivityCounter()
    sha, size = stream_gzip(path, counter.feed)
    counter.finish()
    rows = []
    for locate in np.flatnonzero(counter.counts[:, 5] != 0):
        values = counter.counts[locate]
        rows.append({"locate": int(locate), "symbol": stock_name(values[5]),
                     **{name: int(values[index])
                        for index, name in enumerate(ActivityCounter.COLUMNS)
                        if name != "stock"}})
    report = {"schema": "itch-activity-v1", "source": Path(path).name,
              "source_sha256": sha, "source_bytes": size,
              "decompressed_bytes": counter.bytes_consumed,
              "scanned_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "symbols": rows}
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_text(json.dumps(report, indent=1) + "\n")
    return report


def choose_universe(activity, *, count=16, minimum_price=50_000, maximum_price=600_000,
                    minimum_executions=5_000):
    """Deterministically pick liquid, low-priced names where the tick binds.

    Prices are ITCH price(4) units ($5 to $60 by default). Ranking is by
    execution count, ties by symbol, using a single training day only.
    """
    eligible = [row for row in activity["symbols"]
                if row["round_lot"] == 100
                and minimum_price <= row["last_add_price"] <= maximum_price
                and row["executions"] >= minimum_executions
                and row["symbol"].isalpha()]
    eligible.sort(key=lambda row: (-row["executions"], row["symbol"]))
    return [row["symbol"] for row in eligible[:count]]


def extract(path, symbols, output_dir, activity):
    """Write ``<output_dir>/<symbol>.npz`` and ``manifest.json`` for one day.

    ``activity`` is this same day's ``scan`` report; stock locates are
    assigned per day, so it supplies the locate of each symbol.
    """
    by_symbol = {row["symbol"]: row["locate"] for row in activity["symbols"]}
    locates = {by_symbol[symbol]: symbol for symbol in symbols if symbol in by_symbol}
    scanner = ItchScanner(locates=list(locates))
    parts = {symbol: [] for symbol in symbols}
    system = []

    def consume(chunk):
        rows = scanner.feed(chunk)
        if not len(rows):
            return
        kinds = rows[:, 2]
        system.append(rows[kinds == SYSTEM_EVENT])
        rows = rows[(kinds != SYSTEM_EVENT) & (kinds != ord("R"))]
        for locate, symbol in locates.items():
            selected = rows[rows[:, 1] == locate]
            if len(selected):
                parts[symbol].append(selected)

    sha, size = stream_gzip(path, consume)
    scanner.finish()
    if sha != activity["source_sha256"]:
        raise ValueError("activity report was produced from a different file")
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    system_rows = np.concatenate(system) if system else np.zeros((0, len(EVENT_FIELDS)),
                                                                  dtype=np.int64)
    files = {}
    for symbol in symbols:
        rows = np.concatenate(parts[symbol] + [system_rows]) if parts[symbol] \
            else system_rows
        # Merge system events into file order by timestamp; within a timestamp
        # system events go first (stable sort keeps symbol order otherwise).
        order = np.lexsort((rows[:, 2] != SYSTEM_EVENT, rows[:, 0]))
        rows = rows[order]
        target = output / f"{symbol}.npz"
        np.savez_compressed(target, **{name: rows[:, index]
                                       for index, name in enumerate(EVENT_FIELDS)})
        files[symbol] = {"events": int(len(rows)),
                         "sha256": file_sha256(target)}
    manifest = {"schema": "itch-extract-v1", "source": Path(path).name,
                "source_sha256": sha, "source_bytes": size,
                "decompressed_bytes": scanner.bytes_consumed,
                "symbols": files,
                "missing_symbols": sorted(set(symbols) - set(locates.values()))}
    (output / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    scan_parser = commands.add_parser("scan")
    scan_parser.add_argument("day", type=Path)
    scan_parser.add_argument("--output", type=Path, required=True)
    universe_parser = commands.add_parser("universe")
    universe_parser.add_argument("activity", type=Path)
    universe_parser.add_argument("--count", type=int, default=16)
    universe_parser.add_argument("--output", type=Path, required=True)
    extract_parser = commands.add_parser("extract")
    extract_parser.add_argument("day", type=Path)
    extract_parser.add_argument("--universe", type=Path, required=True)
    extract_parser.add_argument("--activity", type=Path, required=True,
                                help="this day's scan report (locates are per day)")
    extract_parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "scan":
        report = scan(args.day, args.output)
        print(json.dumps({"symbols": len(report["symbols"]),
                          "source_sha256": report["source_sha256"]}))
    elif args.command == "universe":
        activity = read_json(args.activity)
        symbols = choose_universe(activity, count=args.count)
        universe = {"schema": "itch-universe-v1", "selected_from": activity["source"],
                    "selected_from_sha256": activity["source_sha256"],
                    "rule": "round_lot 100, $5-$60 last add price, >=5000 executions, "
                            "alphabetic, top by executions", "symbols": symbols}
        args.output.write_text(json.dumps(universe, indent=1) + "\n")
        print(json.dumps(universe))
    else:
        universe = read_json(args.universe)
        manifest = extract(args.day, universe["symbols"], args.output_dir,
                           read_json(args.activity))
        print(json.dumps({"symbols": len(manifest["symbols"]),
                          "missing": manifest["missing_symbols"]}))


if __name__ == "__main__":
    main()

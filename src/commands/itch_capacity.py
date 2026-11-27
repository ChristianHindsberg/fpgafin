"""Capacity of the on-chip ITCH book for every extracted symbol-day.

For each ``<derived>/<day>/<SYMBOL>.npz`` this replays the book (to find the
tradable median bid), places the price ladder as ``boards/nexys_a7/check_eth_model.py``
does (median bid rounded down to a tick, minus half the window, clamped at 0 for
low-priced symbols) and runs ``src.hardware.itch_book_model.capacity_report``.
Writes ``{symbol: {day: report}}`` as JSON (default ``results/itch-capacity.json``);
each report carries a ``verdict`` (``exact`` or the first fault reason, see
``src.hardware.book_heldout``). ``--days`` limits the run to some day directories; each
day directory holds that day's own universe (per-day universes for 2019-2021), so the
held-out check is

    python -m src.commands.itch_capacity --days 2026-05-15 2026-05-18 2026-06-12 \\
        2019-01-30 2020-01-30 2021-07-13 --output results/itch-capacity-heldout.json
"""

import argparse
import json
from pathlib import Path

import numpy as np

from ..data.l3_book import BookConfig, replay_book
from ..hardware.book_heldout import verdict
from ..hardware.itch_book_model import capacity_report
from ._run_info import command_line, write_run_info

RUN_INFO = {
    "name": "itch-capacity",
    "title": "On-chip order-book capacity per symbol-day",
    "hypothesis": (
        "The on-chip ITCH book (price ladder of 2**11 ticks around the median bid, bounded "
        "order table) holds the full day exactly for most symbol-days; symbol-days that "
        "exceed it are the ones the board cannot replay bit-exactly."),
    "how_to_analyse": {
        "tables": {
            "capacity.csv": "export table: one row per symbol and day with the capacity report "
                            "fields (orders, overflows, outside_window_adds, peak_live, "
                            "exact_on_chip, ...)",
            "../itch-capacity.json": "source {symbol: {day: report}}"},
        "plots": ["symbol x day grid coloured by exact_on_chip",
                  "peak_live per symbol-day against the table size"],
        "confirms_if": "the exact_on_chip count matches the symbol-days the board replays "
                       "bit-exactly (37 of 80, docs/HARDWARE.md) and each failure names a "
                       "resource (ladder range, order slots, off-grid prices)",
        "refutes_if": "a symbol-day marked exact diverges on the board replay, or a failing "
                      "day is marked exact"},
    "evidence_label": "provisional-smoke-hardware (model of the RTL book, not a board result)",
    "caveats": ["Ladder is placed from the median bid per symbol-day, as the board check does.",
                "Software capacity model; the board replays are the hardware evidence.",
                "run_info.json sits in results/itch-capacity/ beside the JSON the command "
                "writes (default results/itch-capacity.json)."],
}

TICK = 100                      # price ticks per ladder step (1/10000 dollar units)
HALF_WINDOW_TICKS = 1024        # the ladder spans 2**11 ticks, centred on the median bid


def ladder_base_for(median_bid):
    """Ladder base for a symbol-day: the median bid's tick, half a window lower, never negative."""
    return max(0, int(median_bid) // TICK * TICK - HALF_WINDOW_TICKS * TICK)


def day_capacity(events):
    """Capacity report of one symbol-day's events with the ladder centred on the median bid."""
    replay = replay_book(events, BookConfig(close_exclusion_ns=0))
    bids = replay.best_bid[replay.tradable]
    if bids.size == 0:
        raise ValueError("no tradable decision times; cannot place the ladder")
    return capacity_report(events, ladder_base=ladder_base_for(np.median(bids)))


def collect(derived, days=None):
    """Reports for every ``<day>/<SYMBOL>.npz`` under ``derived``, keyed symbol then day.

    ``days`` (optional) limits the day directories read; a requested day with no
    ``.npz`` files is an error, so a missing extraction is not silently skipped.
    """
    paths = sorted(Path(derived).glob("*/*.npz"))
    if days is not None:
        missing = sorted(set(days) - {path.parent.name for path in paths})
        if missing:
            raise FileNotFoundError(f"no <day>/<SYMBOL>.npz under {derived} for {missing}")
        paths = [path for path in paths if path.parent.name in set(days)]
    out = {}
    for path in paths:
        with np.load(path) as data:
            events = {name: data[name] for name in data.files}
        report = day_capacity(events)
        report["verdict"] = verdict(report)
        out.setdefault(path.stem, {})[path.parent.name] = report
    return {symbol: out[symbol] for symbol in sorted(out)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("derived", type=Path, nargs="?", default=Path("data/itch/derived"))
    parser.add_argument("--output", type=Path, default=Path("results/itch-capacity.json"))
    parser.add_argument("--days", nargs="+", help="only these day directories (default all)")
    args = parser.parse_args(argv)
    try:
        report = collect(args.derived, args.days)
    except FileNotFoundError as error:
        raise SystemExit(str(error)) from None
    if not report:
        raise SystemExit(f"no <day>/<SYMBOL>.npz files under {args.derived}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    write_run_info(args.output.parent / args.output.stem,
                   command=command_line("src.commands.itch_capacity", argv),
                   inputs=[str(args.derived / day) for day in args.days] if args.days
                   else [str(args.derived)], **dict(RUN_INFO, name=args.output.stem))
    for symbol, days in report.items():
        exact = sum(day["exact_on_chip"] for day in days.values())
        print(f"{symbol:6s} exact on chip: {exact}/{len(days)} symbol-days")


if __name__ == "__main__":
    main()

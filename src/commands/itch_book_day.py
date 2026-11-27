"""Full-day RTL book equivalence for one symbol-day (iverilog).

Replays an extracted ``<day>/<SYMBOL>.npz`` through the Python book and through
the book RTL simulation, and compares every decision of candidate 0 (the same
check the Nexys board makes). Exits nonzero unless the day is bit-exact and the
RTL raised no fault. A day with an order resting outside the ladder window is
reported as ``exact_on_chip: false`` and is expected to fault.

    python -m src.commands.itch_book_day 2025-12-08 QBTS --output out/2025-12-08_QBTS.json

The RTL testbench driver is ``src/hardware/book_sim.py``, shared with
``tests/test_itch_book_rtl.py``.
"""

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

from src.data.l3_book import CANDIDATES, BookConfig, replay_book
from src.hardware.book_sim import book_events, python_decisions, run_book
from src.hardware.itch_book_model import capacity_report

LADDER_TICKS = 1024


class _Check:
    """Minimal stand-in for a unittest.TestCase, which the RTL driver asserts on."""

    def assertEqual(self, a, b, msg=None):  # noqa: N802
        assert a == b, msg


def ladder_base(events, replay):
    """Ladder base: the median tradable best bid, rounded down to $1, minus 1,024 ticks."""
    bids = replay.best_bid[replay.tradable]
    return max(0, int(np.median(bids)) // 100 * 100 - LADDER_TICKS * 100)


def book_day(events, day, symbol, runner, expected_fn, book_events, config=None, base=None):
    """Compare Python and RTL decisions for one symbol-day; returns a plain dict."""
    start = time.time()
    config = config or BookConfig(close_exclusion_ns=0)
    replay = replay_book(events, config)
    base = ladder_base(events, replay) if base is None else base
    capacity = {k: v for k, v in capacity_report(events, ladder_base=base).items()
                if not isinstance(v, (list, dict))}
    stop = int(events["timestamp_ns"].max())
    side, offset = CANDIDATES[0]
    common = dict(spacing=config.decision_spacing_ns, open_exclusion=config.open_exclusion_ns,
                  last_decision=stop, max_spread=config.maximum_spread_ticks)
    expected, _ = expected_fn(events, candidate=0, **common)
    got, status = runner(_Check(), book_events(events), base=base, candidate_buy=side > 0,
                         offset=offset, **common)
    mismatch = [i for i, (a, b) in enumerate(zip(got, expected)) if a != b]
    same_length = len(got) == len(expected)
    return {"day": day, "symbol": symbol, "events": int(len(events["kind"])),
            "ladder_base": base, "capacity": capacity, "rtl_status": status,
            "python_decisions": len(expected), "rtl_decisions": len(got),
            "bit_exact": len(expected) - len(mismatch) if same_length else None,
            "first_mismatch": mismatch[:5],
            "exact_full_day": same_length and not mismatch and status["fault"] == 0,
            "seconds": round(time.time() - start)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("day", help="trading day, e.g. 2025-12-08")
    parser.add_argument("symbol")
    parser.add_argument("--derived", type=Path, default=Path("data/itch/derived"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    with np.load(args.derived / args.day / f"{args.symbol}.npz") as data:
        events = {k: data[k] for k in data.files}
    result = book_day(events, args.day, args.symbol, run_book, python_decisions, book_events)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result) + "\n", encoding="utf-8")
    print(json.dumps(result))
    return 0 if result["exact_full_day"] else 1


if __name__ == "__main__":
    sys.exit(main())

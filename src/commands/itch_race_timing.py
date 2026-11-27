"""Race timing on one extracted symbol-day: event-pair gaps and reaction-time excess hazard.

Usage::

    python -m src.commands.itch_race_timing data/itch/derived/2025-12-12/WVE.npz \
        --output-dir results/race-timing

Writes ``<output-dir>/<day>/<SYMBOL>.json`` with

* ``event_pairs``: the gap to the previous event by event pair (add,
  execution, cancel; same or other level), with the log10 mode and the
  70%-of-peak band, inside the session (5 minutes after the open to 5 minutes
  before the close, tradable book states only);
* ``reactions``: for sweeps that empty the touch (bursts with one timestamp
  merged, per side), the excess hazard of three responses, against jitter and
  uniform placebos, censored at the next same-side sweep:
  ``touch_cancel_same_side`` (makers cancelling at the new touch),
  ``sweep_same_side`` (the next taker sweep, not censored) and
  ``touch_cancel_other_side``.

One symbol-day per run, so memory stays bounded. Exploratory research
output; see ``src/research/race_timing.py`` for the method and assumptions.
"""

import argparse
import json
from pathlib import Path

import numpy as np

from ..data.files import load_events
from ..data.l3_book import replay_book
from ..research.contract_itch import BOOK_CONFIG
from ..research.race_timing import (
    TIME_BUCKETS,
    event_pair_timing,
    lag_edges,
    merge_bursts,
    placebo_anchors,
    pooled_excess_hazard,
    touch_events,
    window_anchors,
)

WINDOWS_NS = ((0, 1_000), (1_000, 20_000), (20_000, 50_000), (50_000, 200_000),
              (200_000, 2_000_000), (2_000_000, 100_000_000))


def _summary(result, include_bins):
    edges = np.asarray(result["edges_ns"])
    density = np.asarray(result["excess_density"])
    centres = (edges[:-1] + edges[1:]) / 2
    out = {key: result[key] for key in ("triggers", "placebos", "excess_mass", "peak_lag_ns",
                                        "median_lag_ns")}
    out["excess_mass_by_window_ns"] = {
        f"{lo}-{hi}": float(density[(centres >= lo) & (centres < hi)].sum())
        for lo, hi in WINDOWS_NS}
    if include_bins:
        out["bins"] = {key: result[key] for key in (
            "edges_ns", "excess_density", "trigger_hazard", "baseline_hazard",
            "trigger_at_risk", "trigger_events")}
    return out


RESPONSES = ("touch_cancel_same_side", "sweep_same_side", "touch_cancel_other_side")


def _reactions(sides, edges, seed, start, end, window=None):
    """Excess hazard of the three responses to sweeps, optionally for one time window.

    With a ``window`` only sweeps inside it are anchors (and the placebo anchors are
    drawn over the window); responses and the censoring sweeps (the next sweep on the
    side, wherever it falls) are unchanged, so a window result is the same estimator
    on a subset of triggers.
    """
    lo, hi = (start, end) if window is None else window
    reactions = {}
    for response in RESPONSES:
        for kind in ("jitter", "uniform"):
            groups = []
            for side, streams in sides.items():
                trigger = window_anchors(streams["sweep"], window)
                if trigger.size == 0:
                    continue
                placebo = placebo_anchors(trigger, kind=kind, seed=seed + (side > 0),
                                          start_ns=lo, end_ns=hi)
                # The next sweep is itself the response there, so it cannot censor.
                censor = None if response == "sweep_same_side" else streams["sweep"]
                groups.append((trigger, streams[response], placebo, censor))
            if groups:
                result = pooled_excess_hazard(groups, edges)
                reactions[f"{response}/{kind}"] = _summary(result, include_bins=kind == "jitter")
        # Placebo gate: jitter-shifted anchors as "triggers" against a uniform baseline,
        # censored as above. A real reaction-time signal needs this to show no excess.
        groups = []
        for side, streams in sides.items():
            trigger = window_anchors(streams["sweep"], window)
            if trigger.size == 0:
                continue
            fake = placebo_anchors(trigger, kind="jitter", seed=seed + 10 + (side > 0),
                                   start_ns=lo, end_ns=hi)
            baseline = placebo_anchors(trigger, kind="uniform", seed=seed + 20 + (side > 0),
                                       start_ns=lo, end_ns=hi)
            censor = None if response == "sweep_same_side" else streams["sweep"]
            groups.append((fake, streams[response], baseline, censor))
        if groups:
            reactions[f"{response}/placebo_gate"] = _summary(
                pooled_excess_hazard(groups, edges), include_bins=True)
    return reactions


def analyze(events, *, seed=0, windows=None):
    """Race-timing report for one symbol-day.

    With ``windows`` (a mapping name -> ``(start_ns, end_ns)`` of time of day) the report
    holds ``windows``: the ``reactions`` of each window, instead of the event-pair
    section; without it the report is the all-session analysis.
    """
    replay = replay_book(events, BOOK_CONFIG)
    ts = replay.timestamp_ns
    start = replay.open_ns + BOOK_CONFIG.open_exclusion_ns
    end = replay.close_ns - BOOK_CONFIG.close_exclusion_ns
    session = (ts >= start) & (ts <= end) & replay.tradable
    report = {"session_ns": [int(start), int(end)], "events": int(ts.size),
              "session_events": int(session.sum()), "anomalies": replay.anomalies}
    if windows is None:
        report["event_pairs"] = event_pair_timing(ts, replay.action, replay.side, replay.price,
                                                  session)
    masks = touch_events(replay)
    edges = lag_edges()
    sides = {}
    for side in (1, -1):
        on_side = session & (replay.side == side)
        other = session & (replay.side == -side)
        sides[side] = {
            "sweep": merge_bursts(ts[masks["sweep"] & on_side]),
            "touch_cancel_same_side": merge_bursts(ts[masks["touch_cancel"] & on_side]),
            "touch_cancel_other_side": merge_bursts(ts[masks["touch_cancel"] & other])}
        sides[side]["sweep_same_side"] = sides[side]["sweep"]
    report["sweeps"] = {"buy_side_bid": int(sides[1]["sweep"].size),
                        "sell_side_ask": int(sides[-1]["sweep"].size)}
    if windows is None:
        report["reactions"] = _reactions(sides, edges, seed, start, end)
    else:
        report["open_ns"] = int(replay.open_ns)
        report["windows"] = {}
        for name, window in windows.items():
            counts = {side: int(window_anchors(streams["sweep"], window).size)
                      for side, streams in sides.items()}
            report["windows"][name] = {
                "window_ns": [int(window[0]), int(window[1])],
                "sweeps": {"buy_side_bid": counts[1], "sell_side_ask": counts[-1]},
                "reactions": _reactions(sides, edges, seed, start, end, window)}
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("symbol_file", type=Path, help="extracted <day>/<SYMBOL>.npz")
    parser.add_argument("--output-dir", type=Path, default=Path("results/race-timing"))
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--time-of-day", action="store_true",
                        help="instead of the all-session report, write one report per time-of-day "
                             "bucket (open 09:35-10:30, midday 10:30-15:00, close 15:00-15:55) "
                             "to <output-dir>/<bucket>/<day>/<SYMBOL>.json")
    args = parser.parse_args(argv)
    if args.time_of_day:
        full = analyze(load_events(args.symbol_file), seed=args.seed, windows=TIME_BUCKETS)
        for name, window in full["windows"].items():
            report = {"label": f"exploratory, one symbol-day, {name} window",
                      "symbol_file": str(args.symbol_file), "bucket": name,
                      "session_ns": full["session_ns"], "open_ns": full["open_ns"],
                      "anomalies": full["anomalies"], **window}
            output = args.output_dir / name / args.symbol_file.parent.name / (
                f"{args.symbol_file.stem}.json")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(report) + "\n")
            print(json.dumps({"output": str(output), "sweeps": report["sweeps"]}))
        return
    report = {"label": "exploratory, one symbol-day", "symbol_file": str(args.symbol_file),
              **analyze(load_events(args.symbol_file), seed=args.seed)}
    output = args.output_dir / args.symbol_file.parent.name / f"{args.symbol_file.stem}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report) + "\n")
    pairs = report["event_pairs"]["pairs"]
    print(json.dumps({"output": str(output), "sweeps": report["sweeps"],
                      "modes_us": {name: (value["peak"] or {}).get("mode_us")
                                   for name, value in pairs.items() if value["count"] >= 100},
                      "reactions": {name: {k: v for k, v in value.items() if k != "bins"}
                                    for name, value in report["reactions"].items()}},
                     indent=1))


if __name__ == "__main__":
    main()

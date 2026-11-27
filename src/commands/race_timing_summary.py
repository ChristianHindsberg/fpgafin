"""Pool per-symbol-day race-timing reports into one reaction-time summary.

Usage::

    python -m src.commands.race_timing_summary results/race-timing \
        --output-dir results/race-timing-summary

Reads every ``<day>/<SYMBOL>.json`` written by ``src.commands.itch_race_timing``
and, for each reaction type and placebo kind, pools the excess reaction-time
density over symbol-days (trigger-weighted, bootstrap over symbol-days; see
``src.research.race_timing.pool_reactions``). Writes ``summary.json``,
``after_share.csv`` (one row per reaction, placebo and latency) and
``density.csv`` (one row per reaction, placebo and lag bin) and
``event_pairs.csv`` (pooled inter-event gap mode and band per event pair, bootstrap
over symbol-days; see ``pool_event_pairs``). Exploratory
research output on one week of sample data.
"""

import argparse
import csv
import json
from pathlib import Path

from ..research.race_timing import (
    pool_symbol_days,
)
from ._run_info import command_line, read_json, write_run_info

RUN_INFO = {
    "name": "race-timing-summary",
    "title": "Competing reaction times after a sweep, pooled over symbol-days",
    "hypothesis": (
        "After a sweep empties the touch, other participants react with a measurable excess "
        "hazard of cancels (same side, other side) and next sweeps, concentrated at 20-200 us, "
        "so a response inside the 30 us race window is contested but not decided: the share "
        "of competing responses arriving at or after a latency L is the chance an order sent "
        "with latency L is still ahead of them."),
    "how_to_analyse": {
        "tables": {
            "after_share.csv": "one row per reaction, placebo kind and latency (ns): "
                               "after_share is the share of triggered competing responses at or "
                               "after that latency, with bootstrap band over symbol-days",
            "density.csv": "one row per reaction, placebo and lag bin: excess hazard density of "
                           "the response after the trigger (per trigger, and per us)",
            "windows.csv": "excess mass per trigger inside each window (ns) per reaction and "
                           "placebo",
            "event_pairs.csv": "one row per event-type pair: pooled inter-event gap mode, "
                               "band (>=70% of peak) and bootstrap interval of the mode (us)",
            "summary.json": "everything above plus the symbol-day list"},
        "plots": ["after_share vs latency_ns (log x), one line per reaction, shaded band; mark "
                  "the 30 us race window",
                  "excess_density_per_us vs lag (log x) per reaction",
                  "event_pairs: mode_us with the CI as error bars per pair"],
        "confirms_if": "excess mass is far above the placebo (placebo gate: ~0.005 per trigger) "
                       "and after_share stays high (>0.9) below ~10 us and falls through "
                       "20-200 us",
        "refutes_if": "excess mass is not above the placebo, or the density is flat in lag, "
                      "or after_share falls well below 1 already at 1 us (competitors faster "
                      "than replay can resolve)"},
    "evidence_label": "exploratory, pooled over symbol-days (one week of sample data)",
    "caveats": ["Not a race-win probability for any strategy and not a latency claim for our "
                "hardware.",
                "Latencies inside the 30 us race window are not resolvable by replay.",
                "Sample ITCH timestamps are exchange time; per-participant identity is "
                "unknown."],
}


def load_reports(root):
    reports = []
    for path in sorted(Path(root).glob("*/*.json")):
        report = read_json(path)
        if "reactions" in report:
            reports.append((path.parent.name, path.stem, report))
    return reports


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("reports", type=Path, help="directory of <day>/<SYMBOL>.json reports")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--bootstrap", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=0)
    return parser


def load_inputs(args):
    reports = load_reports(args.reports)
    if not reports:
        raise SystemExit(f"no race-timing reports under {args.reports}")
    return reports


def write_outputs(output, summary, windows):
    output.mkdir(parents=True, exist_ok=True)
    (output / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    with (output / "after_share.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["reaction", "placebo", "latency_ns", "after_share", "band_low",
                         "band_high", "symbol_days", "triggers", "excess_mass", "peak_lag_ns"])
        for name, pooled in summary["reactions"].items():
            reaction, placebo = name.split("/")
            for latency, share, band in zip(pooled["latencies_ns"], pooled["after_share"],
                                            pooled["after_share_band"]):
                writer.writerow([reaction, placebo, latency, share, *band,
                                 pooled["symbol_days"], pooled["triggers"],
                                 pooled["excess_mass"], pooled["peak_lag_ns"]])
    with (output / "density.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["reaction", "placebo", "lag_start_ns", "lag_end_ns",
                         "excess_density", "excess_density_per_us"])
        for name, pooled in summary["reactions"].items():
            reaction, placebo = name.split("/")
            edges = pooled["edges_ns"]
            for start, end, value in zip(edges[:-1], edges[1:], pooled["excess_density"]):
                writer.writerow([reaction, placebo, start, end, value,
                                 value / ((end - start) / 1000)])
    with (output / "windows.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["reaction", "placebo", "window_ns", "excess_mass_per_trigger"])
        for name, by_window in windows.items():
            reaction, placebo = name.split("/")
            for window, mass in by_window.items():
                writer.writerow([reaction, placebo, window, mass])
    with (output / "event_pairs.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["pair", "count", "zero_gap", "symbol_days", "mode_us", "band_low_us",
                         "band_high_us", "mode_ci_low_us", "mode_ci_high_us"])
        for name, pooled in summary.get("event_pairs", {}).items():
            writer.writerow([name, pooled["count"], pooled["zero_gap"], pooled["symbol_days"],
                             pooled["peak"]["mode_us"], *pooled["peak"]["band_us"],
                             *pooled["mode_band_us"]])


def print_summary(summary, windows):
    for name, by_window in windows.items():
        print(f"{name:34s} " + "  ".join(f"{w}: {m:.3f}" for w, m in by_window.items()))
    for name, pooled in summary["reactions"].items():
        shares = ", ".join(f"{lat // 1000 if lat >= 1000 else lat}{'us' if lat >= 1000 else 'ns'}"
                           f" {share:.3f}" for lat, share in
                           zip(pooled["latencies_ns"], pooled["after_share"]) if share is not None)
        print(f"{name:34s} days {pooled['symbol_days']:3d} triggers {pooled['triggers']:8d} "
              f"mass {pooled['excess_mass']:.3f} peak {pooled['peak_lag_ns'] / 1000:.1f}us | "
              f"after: {shares}")


def main(argv=None):
    args = build_parser().parse_args(argv)
    reports = load_inputs(args)
    summary, windows = pool_symbol_days(reports, bootstrap=args.bootstrap, seed=args.seed)
    write_outputs(args.output_dir, summary, windows)
    write_run_info(
        args.output_dir, command=command_line("src.commands.race_timing_summary", argv),
        inputs=[str(args.reports)], **RUN_INFO)
    print_summary(summary, windows)


if __name__ == "__main__":
    main()

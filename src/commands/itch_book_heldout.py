"""Held-out test of the book capacity rule: pick symbol-days, then combine RTL results.

``select`` reads a capacity JSON (``itch_capacity --days ...``) and writes
``selection.json`` plus ``jobs.txt`` (one ``<day> <SYMBOL>`` per line): every symbol-day
the model calls exact and a seeded sample of the ones it calls faulty. Run
``itch_book_day`` once per line, in parallel processes, writing
``<results-dir>/<day>_<SYMBOL>.json``. ``combine`` reads those and writes
``summary.csv``, ``summary.json`` (rows, confusion table, per-verdict table) and
``run_info.json``.

    python -m src.commands.itch_book_heldout select results/itch-capacity-heldout.json \\
        --output-dir results/book-heldout
    xargs -P 16 -L 1 sh -c 'python -m src.commands.itch_book_day "$0" "$1" \\
        --output results/book-heldout/days/"$0"_"$1".json' < results/book-heldout/jobs.txt
    python -m src.commands.itch_book_heldout combine --output-dir results/book-heldout
"""

import argparse
import csv
import json
from pathlib import Path

from ..hardware.book_heldout import combine, select
from ._run_info import command_line, read_json, write_run_info

HELDOUT_DAYS = ("2026-05-15", "2026-05-18", "2026-06-12", "2019-01-30", "2020-01-30",
                "2021-07-13")
SEED = 28
FAULTY_SAMPLE = 10

RUN_INFO = {
    "name": "book-heldout",
    "title": "Capacity rule against the full-day book RTL on held-out days",
    "hypothesis": (
        "The capacity rule (faults on overflow, off-grid prices inside the window, and "
        "removals of an outside-window order that could be the touch), fitted on the "
        "December 2025 week, predicts the full-day book RTL on held-out days: every "
        "symbol-day it calls exact is bit-exact with no fault."),
    "how_to_analyse": {
        "tables": {
            "summary.csv": "one row per simulated symbol-day: model verdict, RTL outcome "
                           "(bit-exact / faulted / diverged / missing), decisions compared",
            "summary.json": "rows, confusion counts, conservatism rate, per-verdict table",
            "selection.json": "the chosen symbol-days, the seed and the faulty sample size",
            "days/<day>_<SYMBOL>.json": "raw itch_book_day output per symbol-day"},
        "plots": ["confusion table (model exact/faulty x RTL bit-exact/faulted/diverged)",
                  "RTL outcome per model verdict"],
        "confirms_if": "exact_but_diverged and exact_but_faulted are 0 and nothing is missing "
                       "(claim_holds); the conservatism rate is the share of sampled "
                       "faulty-called days the RTL replays bit-exactly",
        "refutes_if": "any symbol-day the model calls exact diverges or faults in the RTL"},
    "evidence_label": "provisional-smoke-hardware (RTL simulation of the book, not a board run)",
    "caveats": [
        "Candidate 0 only, as in the December full-day check.",
        "Faulty-called days are a seeded random sample, not all of them.",
        "A faulted RTL run stops being comparable at the fault, so faulty_and_faulted does "
        "not show whether decisions after the fault would have matched.",
        "Held-out days use per-day universes (manifests/itch-universe-<day>.json)."],
}


def _write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["day"])
        writer.writeheader()
        writer.writerows(rows)


def run_select(args):
    capacity = read_json(args.capacity)
    chosen = select(capacity, days=args.days, faulty_sample=args.faulty_sample, seed=args.seed)
    if not chosen:
        raise SystemExit(f"no symbol-days for {args.days} in {args.capacity}")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    selection = {"capacity": str(args.capacity), "days": list(args.days), "seed": args.seed,
                 "faulty_sample": args.faulty_sample, "symbol_days": chosen}
    (args.output_dir / "selection.json").write_text(json.dumps(selection, indent=1) + "\n",
                                                    encoding="utf-8")
    (args.output_dir / "jobs.txt").write_text(
        "".join(f"{row['day']} {row['symbol']}\n" for row in chosen), encoding="utf-8")
    exact = sum(row["selected_as"] == "exact" for row in chosen)
    print(f"{len(chosen)} symbol-days: {exact} called exact, {len(chosen) - exact} faulty "
          f"(seed {args.seed}); jobs in {args.output_dir / 'jobs.txt'}")


def load_results(results_dir, selection):
    """``{(day, symbol): result}`` for the selected symbol-days whose JSON exists."""
    out = {}
    for row in selection:
        path = Path(results_dir) / f"{row['day']}_{row['symbol']}.json"
        if path.is_file():
            out[(row["day"], row["symbol"])] = read_json(path)
    return out


def run_combine(args):
    results_dir = args.results_dir or args.output_dir / "days"
    selection_path = args.selection or args.output_dir / "selection.json"
    selection = read_json(selection_path)
    summary = combine(selection["symbol_days"], load_results(results_dir,
                                                             selection["symbol_days"]))
    summary.update(seed=selection["seed"], faulty_sample=selection["faulty_sample"],
                   days=selection["days"])
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "summary.json").write_text(json.dumps(summary, indent=1) + "\n",
                                                  encoding="utf-8")
    _write_csv(args.output_dir / "summary.csv", summary["rows"])
    write_run_info(args.output_dir, command=command_line("src.commands.itch_book_heldout",
                                                         args.argv),
                   inputs=[str(selection_path), selection["capacity"], str(results_dir)],
                   **RUN_INFO)
    conf = summary["confusion"]
    for cell, count in conf["counts"].items():
        print(f"{cell:34s} {count}")
    rate = conf["conservatism_rate"]
    print(f"claim holds: {conf['claim_holds']}; conservatism rate: "
          f"{'n/a' if rate is None else f'{rate:.2f}'}; "
          f"{summary['bit_exact_decisions']:,} bit-exact decisions")
    return 0 if conf["claim_holds"] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    pick = sub.add_parser("select", help="choose the symbol-days to simulate")
    pick.add_argument("capacity", type=Path, nargs="?",
                      default=Path("results/itch-capacity-heldout.json"))
    pick.add_argument("--days", nargs="+", default=list(HELDOUT_DAYS))
    pick.add_argument("--seed", type=int, default=SEED)
    pick.add_argument("--faulty-sample", type=int, default=FAULTY_SAMPLE)
    pick.add_argument("--output-dir", type=Path, default=Path("results/book-heldout"))
    join = sub.add_parser("combine", help="summarise the itch_book_day results")
    join.add_argument("--output-dir", type=Path, default=Path("results/book-heldout"))
    join.add_argument("--selection", type=Path, help="default <output-dir>/selection.json")
    join.add_argument("--results-dir", type=Path, help="default <output-dir>/days")
    args = parser.parse_args(argv)
    args.argv = argv
    if args.command == "select":
        run_select(args)
        return 0
    return run_combine(args)


if __name__ == "__main__":
    raise SystemExit(main())

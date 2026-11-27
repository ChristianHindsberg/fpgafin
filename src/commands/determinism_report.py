"""FPGA latency determinism, CPU tail and risk-gate override counts from recorded results.

Usage::

    python -m src.commands.determinism_report \
        --board-dir results/nexys-a7-eth-c742fd2 \
        --cpu-log results/determinism/cpu_raw.txt --output-dir results/determinism

Reads the board replay transcripts (``replays``, ``replays-alldays``, ``replays-protect``) and
the model_benchmark log. Only fully bit-exact transcripts without
failures are pooled. Writes ``report.json`` and ``table.csv``. FPGA numbers are on-chip
last-byte-to-verdict cycles at 50 MHz (label provisional-smoke-hardware); CPU numbers are
model-only per-call times, so the two have different scopes.
"""

import argparse
import csv
import json
import re
from pathlib import Path

from ..research.determinism import (
    decisions_by_action,
    gate_counts,
    merge_histograms,
    summarize,
)
from ._run_info import command_line, read_json, write_run_info

LABEL = "provisional-smoke-hardware"
RUN_INFO = {
    "name": "determinism",
    "title": "FPGA latency determinism, CPU tail and risk-gate counts",
    "hypothesis": (
        "The on-chip ITCH path has bounded, nearly constant last-byte-to-verdict latency "
        "(22-29 cycles at 50 MHz, set by message type and gate path) while a CPU model call "
        "has a heavy tail (max about 4-12x its p99), and the risk gate overrides a measurable "
        "share of decisions."),
    "how_to_analyse": {
        "tables": {
            "table.csv": "one row per scope (fpga_posting, fpga_protection, cpu_model_only) and "
                         "action: count, min/p50/p99/p99.9/max in cycles or ns/call, "
                         "unit, ns columns and the distinct cycle values seen",
            "report.json": "same plus the risk-gate counts per day (accepted/refused orders) and "
                           "the demo limits"},
        "plots": ["bar of p50/p99/p99.9/max in ns per scope and action (log y) to show the "
                  "FPGA spread against the CPU tail",
                  "histogram of FPGA cycles per action (board_latency.csv in the export)"],
        "confirms_if": "FPGA max/p50 stays near 1.2 and the distinct cycle set is small, while "
                       "the CPU max/p99 is >> 1",
        "refutes_if": "FPGA latency has an unbounded tail or depends on load, or CPU tails are "
                      "as tight as the FPGA's"},
    "evidence_label": LABEL,
    "caveats": ["FPGA: on-chip last-byte-to-verdict cycles at 50 MHz, not end-to-end latency.",
                "CPU: model-only per-call time on a shared lab machine, no feature extraction "
                "or I/O; different scope, not a race.",
                "RKLB is excluded (failed-closed transcript); gate has demo limits and no "
                "value effect was computed."],
}
DEMO_MAX_POSITION = 1_000_000  # boards/nexys_a7/check_eth_model.py demo limits
DEMO_ORDER_SHARES = 100
GATE_RATE_BURST, GATE_RATE_PERIOD = 16, 5000  # rtl/itch_decision_engine.sv


def clean_replay(path):
    """Return (transcript, itch_replay) if complete and bit-exact without failures, else None."""
    data = read_json(Path(path))
    replay = data.get("itch_replay") or {}
    if data.get("failures") or not replay.get("latency_histogram"):
        return None
    expected = replay.get("decisions_expected")
    if {replay.get("decisions_bit_exact"), replay.get("decisions_received")} != {expected}:
        return None
    return data, replay


def load_runs(board_dir):
    """Clean posting and protection transcripts as lists of (name, clock_hz, replay)."""
    board_dir = Path(board_dir)
    posting, protection, skipped = [], [], []
    for sub in ("replays", "replays-alldays", "replays-protect"):
        for path in sorted((board_dir / sub).glob("*.json")):
            loaded = clean_replay(path)
            name = f"{sub}/{path.name}"
            if loaded is None:
                skipped.append(name)
                continue
            data, replay = loaded
            target = protection if sub == "replays-protect" else posting
            target.append((name, data["clock_hz"], replay))
    return posting, protection, skipped


def pool(runs):
    """Pooled overall and per-action statistics over clean runs (one clock required)."""
    clocks = {clock for _, clock, _ in runs}
    if len(clocks) != 1:
        raise ValueError(f"expected one clock, got {sorted(clocks)}")
    clock = clocks.pop()
    by_action = {}
    for _, _, replay in runs:
        for action, histogram in replay["latency_by_action"].items():
            by_action.setdefault(action, []).append(histogram)
    overall = merge_histograms(r["latency_histogram"] for _, _, r in runs)
    merged = {action: merge_histograms(hs) for action, hs in sorted(by_action.items())}
    return {"clock_hz": clock, "runs": len(runs), "decisions": sum(overall.values()),
            "overall": summarize(overall, clock),
            "by_action": {a: summarize(h, clock) for a, h in merged.items()},
            "decisions_by_action": decisions_by_action(merged),
            "gate": gate_counts(merged)}


def gate_by_day(runs):
    """Per symbol-day gate-checked counts (for the position-cap diagnosis)."""
    rows = []
    for name, _, replay in runs:
        counts = gate_counts(replay["latency_by_action"])
        parts = replay["symbol_file"].replace("\\", "/").split("/")
        row = {"run": name, "symbol": parts[-1].removesuffix(".npz"), "day": parts[-2]}
        for action, count in counts.items():
            row[f"{action}_accepted"] = count["accepted"]
            row[f"{action}_refused"] = count["refused"]
        rows.append(row)
    return rows


def parse_cpu_log(text):
    """Parse lab output: ``RUN n load: ...`` lines each followed by a benchmark JSON object."""
    runs = []
    pattern = r"RUN (\d+) load: ([\d.]+ [\d.]+ [\d.]+)[^\n]*\n(\{.*?\n\})"
    for match in re.finditer(pattern, text, re.DOTALL):
        result = json.loads(match.group(3))
        runs.append({"run": int(match.group(1)), "loadavg_at_start": match.group(2),
                     "calls": result["tree"]["calls"],
                     "tree": result["tree"]["per_call_ns"], "mlp": result["mlp"]["per_call_ns"],
                     "tree_batch_ns": result["tree"]["batch_ns_per_call"],
                     "mlp_batch_ns": result["mlp"]["batch_ns_per_call"]})
    return runs


def table_rows(report):
    rows = []
    for mode in ("posting", "protection"):
        block = report["fpga"][mode]
        for action, s in [("all", block["overall"])] + sorted(block["by_action"].items()):
            rows.append({"scope": f"fpga_{mode}", "action": action, "count": s["count"],
                         "min": s["min"], "p50": s["p50"], "p99": s["p99"],
                         "p999": s["p999"], "max": s["max"], "unit": "cycles@50MHz",
                         "min_ns": s["min_ns"], "p50_ns": s["p50_ns"], "p99_ns": s["p99_ns"],
                         "p999_ns": s["p999_ns"], "max_ns": s["max_ns"],
                         "distinct": " ".join(map(str, s["distinct_cycles"]))})
    for run in report["cpu"]["runs"]:
        for model in ("tree", "mlp"):
            s = run[model]
            rows.append({"scope": "cpu_model_only", "action": f"{model}_run{run['run']}",
                         "count": run["calls"], "min": "", "p50": s["p50"], "p99": s["p99"],
                         "p999": s["p999"], "max": s.get("max", ""), "unit": "ns/call",
                         "min_ns": "", "p50_ns": s["p50"], "p99_ns": s["p99"],
                         "p999_ns": s["p999"], "max_ns": s.get("max", ""), "distinct": ""})
    return rows


def build_report(board_dir, cpu_log):
    posting, protection, skipped = load_runs(board_dir)
    cap = DEMO_MAX_POSITION // DEMO_ORDER_SHARES
    path = Path(cpu_log) if cpu_log else None
    text = path.read_text(encoding="utf-8") if path and path.exists() else ""
    return {
        "label": LABEL,
        "scope_note": ("FPGA: on-chip ITCH last-byte-to-verdict cycles at 50 MHz, not "
                       "end-to-end latency. CPU: model-only per-call time on a shared lab "
                       "machine, no feature extraction or I/O. Different scopes; not a race."),
        "skipped_transcripts": skipped,
        "fpga": {"posting": pool(posting), "protection": pool(protection)},
        "gate": {
            "demo_limits": {"max_position": DEMO_MAX_POSITION, "order_shares": DEMO_ORDER_SHARES,
                            "accepted_orders_before_position_cap": cap,
                            "rate_burst": GATE_RATE_BURST,
                            "rate_period_cycles": GATE_RATE_PERIOD,
                            "note": "no fills or cancels reach the gate on replay, so exposure "
                                    "only grows within a day"},
            "protection_by_day": gate_by_day(protection),
            "posting_by_day_with_gated_actions": [
                r for r in gate_by_day(posting) if r["post_accepted"] or r["post_refused"]],
            "value_effect": None,
            "value_effect_note": ("not computed: transcripts carry no per-decision value, "
                                  "board protection thresholds are percentiles (a mechanism "
                                  "check, not a policy), and no Python risk-gate reference "
                                  "exists under src/, so no realistic-limit simulation was run."),
        },
        "cpu": {"runs": parse_cpu_log(text)},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--board-dir", default="results/nexys-a7-eth-c742fd2")
    parser.add_argument("--cpu-log", default="results/determinism/cpu_raw.txt")
    parser.add_argument("--output-dir", default="results/determinism")
    args = parser.parse_args(argv)
    report = build_report(args.board_dir, args.cpu_log)
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    rows = table_rows(report)
    with (out / "table.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    write_run_info(out, command=command_line("src.commands.determinism_report", argv),
                   inputs=[str(args.board_dir), str(args.cpu_log)], **RUN_INFO)
    print(f"wrote {out / 'report.json'} and {out / 'table.csv'}")


if __name__ == "__main__":
    main()

"""Simulator fidelity and fee regimes (T64): rerun the headline numbers with each fix.

Usage (three stages; ``day`` is heavy, one process per symbol-day)::

    python -m src.commands.itch_fidelity tape <raw ITCH .gz or a prefix of it> \
        --split manifests/itch-split-v1.json --output results/t64-fidelity/tapes.json
    python -m src.commands.itch_fidelity day data/itch/derived \
        --split manifests/itch-split-v1.json --models results/itch-models \
        --protection results/itch-protection --symbol QBTS --output-dir results/t64-fidelity
    python -m src.commands.itch_fidelity report --split manifests/itch-split-v1.json \
        --models results/itch-models --tapes results/t64-fidelity/tapes.json \
        --output-dir results/t64-fidelity

``tape`` reads the ITCH Stock Directory (``R``) messages at the start of a raw
day file (a truncated prefix is enough; they precede the open) and maps each
universe symbol's Market Category to its consolidated tape.

``day`` replays one symbol-day of the sealed test day (or ``--day``) and writes
``components/<day>/<symbol>.npz``: per candidate and (latency, bound) cell the
Gate A sums and must-complete savings with the frozen simulator and with
``sweep_cap`` (F2), each with touch-priced and depth-walked takes (F4), plus
the frozen protection tree's keep, cancel and move sums for the protection
variants (F2, F3). Scores come from the frozen posting models (as in
``itch_must_complete``) and the frozen protection tree; nothing is refitted.

``report`` pools seen and held-out symbol-days and evaluates every variant
(baseline, F2, F3, F4, all) under every fee regime (F5), each with a
percentile bootstrap, the exact sign-flip p and a Student-t interval over
symbol-days (F1), and the paired difference against the baseline at contract
fees. Writes ``report.json``, ``cells.csv``, ``headline.csv`` and
``run_info.json``.
"""

import argparse
import json
import zlib
from pathlib import Path

import numpy as np

from ..data.files import load_events
from ..data.itch import STOCK_DIRECTORY, ItchScanner, stock_name
from ..deployment.tree import tree_student_batch
from ..research.contract_itch import contract
from ..research.itch_models import posting_masks
from ..research.itch_protection import build_protection_day
from ..research.paired_tests import paired_bootstrap, sign_flip_test, t_interval
from ..research.sim_fidelity import (
    FEE_REGIMES,
    LATENCIES_NS,
    PROTECTION_POLICIES,
    TAPE_DEFAULT,
    VARIANTS,
    build_fidelity_day,
    fee_adjusted,
    listing_tapes,
    protection_sums,
    regime_fees,
    value_at_rebate,
)
from ..research.simulator_mode import simulator_record
from ._frozen_protection import load_frozen_protection
from ._run_info import command_line, file_sha256, read_json, write_csv, write_json, write_run_info
from .itch_must_complete import load_models, model_scores

BOUNDS = ("optimistic", "pessimistic")
GROUPS = (("test_seen", False), ("test_held_out", True))
CELL_KEYS = ("rejected", "uncovered", "covered_base", "adverse_base", "filled_base",
             "saving_base", "saving_walk_base", "covered_sweep", "adverse_sweep",
             "filled_sweep", "saving_sweep", "saving_walk_sweep")
POSTING_POLICIES = ("always_post", "tree_int8_top10")
HEADLINE = (  # (framework, policy, latency, bound) of the published headline numbers
    ("gate_a", "always_post", 1_000, "pessimistic"),
    ("gate_a", "tree_int8_top10", 1_000, "pessimistic"),
    ("protection", "tree_int8_cancel_minus_keep", 100, "pessimistic"),
    ("protection", "tree_int8_move_minus_keep", 100, "pessimistic"),
    ("protection", "tree_int8_cancel", 100, "pessimistic"),
    ("protection", "tree_int8_move", 100, "pessimistic"),
    ("must_complete", "always_post", 100, "pessimistic"),
    ("must_complete", "tree_int8_top10", 100, "pessimistic"),
)
CELLS_HEADER = ["group", "variant", "fee_regime", "framework", "policy", "latency_ns", "bound",
                "symbol_days", "mean", "boot_ci95_low", "boot_ci95_high", "p_sign_flip",
                "t_ci95_low", "t_ci95_high", "diff_vs_baseline", "diff_p_sign_flip",
                "diff_t_ci95_low", "diff_t_ci95_high", "diff_positive_pairs",
                "diff_negative_pairs", "unit"]
UNIT = "half price(4) x shares per candidate (Gate A, must-complete) or per order (protection)"


# ------------------------------------------------------------------------- tape

def read_directory(path, symbols, *, chunk=1 << 20):
    """Stock Directory rows of ``symbols`` from the start of a (possibly truncated) gz file."""
    scanner = ItchScanner(locates=[])
    inflate = zlib.decompressobj(16 + zlib.MAX_WBITS)
    rows, wanted, read = [], set(symbols), 0
    with open(path, "rb") as handle:
        while wanted - {symbol for symbol, _ in rows}:
            block = handle.read(chunk)
            if not block:
                break
            read += len(block)
            decoded = scanner.feed(inflate.decompress(block))
            directory = decoded[decoded[:, 2] == STOCK_DIRECTORY]
            rows.extend((stock_name(row[10]), int(row[9])) for row in directory)
    return rows, read


def tape_stage(args):
    split = read_json(args.split)
    rows, read = read_directory(args.source, split["universe"])
    tapes = listing_tapes(rows, set(split["universe"]))
    missing = sorted(set(split["universe"]) - set(tapes))
    document = {"schema": "itch-listing-tapes-v1", "source": Path(args.source).name,
                "compressed_bytes_read": read, "source_bytes": Path(args.source).stat().st_size,
                "source_sha256": file_sha256(args.source),
                "field": "ITCH 5.0 Stock Directory (R) Market Category",
                "mapping": "Q/G/S Nasdaq -> Tape C; N NYSE -> Tape A; "
                           "A/P/Z/V NYSE American/Arca/Cboe BZX/IEX -> Tape B",
                "symbols": tapes, "missing": missing}
    write_json(args.output, document)
    print(json.dumps({s: v["tape"] for s, v in tapes.items()}), flush=True)
    if missing:
        raise SystemExit(f"no Stock Directory message for {missing} in the bytes read")


# -------------------------------------------------------------------------- day

def day_stage(args):
    split = read_json(args.split)
    day = args.day or split["days"]["test"][0]
    if day in set(split["days"]["train"]) | set(split["days"]["validation"]):
        raise SystemExit(f"{day} was used for fitting in {args.split}; evaluate test days only")
    models = load_models(args.models)
    shifts, artifact, threshold = load_frozen_protection(args.models / "policy.json",
                                                         args.protection)
    target = args.output_dir / "components" / day
    target.mkdir(parents=True, exist_ok=True)
    for symbol in args.symbol or split["universe"]:
        path = args.derived / day / f"{symbol}.npz"
        if not path.exists():
            print(json.dumps({"missing": str(path)}), flush=True)
            continue
        events = load_events(path)
        data = build_fidelity_day(events, symbol=symbol, day=day)
        arrays = {key: data[key] for key in CELL_KEYS}
        arrays["latencies_ns"] = data["latencies_ns"]
        arrays["side"] = data["side"]
        for name, score in model_scores(models, data["raw_features"]).items():
            arrays[f"score_{name}"] = np.asarray(score)
        walk = data["walk"]
        del data
        protection = build_protection_day(events, shifts, symbol=symbol, day=day)
        tree = tree_student_batch(artifact, protection["row_features"])[:, 0]
        for key, cells in protection_sums(protection, tree, threshold).items():
            arrays[f"protection_{key.replace(':', '__')}"] = cells
        np.savez_compressed(target / f"{symbol}.npz", symbol=np.asarray(symbol),
                            day=np.asarray(day), walk=np.asarray(json.dumps(walk)), **arrays)
        print(json.dumps({"done": [day, symbol], "walk": walk}), flush=True)


# ----------------------------------------------------------------------- report

def load_component(path):
    with np.load(path) as data:
        out = {key: data[key] for key in data.files}
    out["symbol"], out["day"] = str(out["symbol"]), str(out["day"])
    out["walk"] = json.loads(str(out["walk"]))
    return out


def _sim_keys(variant):
    """Simulation arrays a variant reads: (gate A / fills suffix, saving key, protection keys)."""
    _, sweep, move_fix, take_latency = next(v for v in VARIANTS if v[0] == variant)
    suffix = "sweep" if sweep else "base"
    saving = f"saving_walk_{suffix}" if take_latency else f"saving_{suffix}"
    move = {(False, False): "base", (True, False): "sweep", (False, True): "move_fix",
            (True, True): "sweep_move_fix"}[(sweep, move_fix)]
    return suffix, saving, {"keep_all": suffix, "tree_int8_cancel": suffix,
                            "tree_int8_move": move}


def symbol_day_values(component, mask, variant, taker2, rebate2):
    """Per (framework, policy) the ``(L, 2)`` values of one symbol-day under one scenario."""
    suffix, saving_key, _ = _sim_keys(variant)
    n = component["side"].size
    m = mask[:, None, None]
    gate = value_at_rebate(component[f"covered_{suffix}"], component[f"adverse_{suffix}"],
                           rebate2)
    covered = ~component["uncovered"]
    counted = m & covered
    saving = fee_adjusted(np.where(counted, component[saving_key], 0).sum(axis=0),
                          np.where(counted, component[f"filled_{suffix}"], 0).sum(axis=0),
                          taker2, rebate2)
    return {"gate_a": np.where(m, gate, 0).sum(axis=0) / max(n, 1),
            "must_complete": saving / np.maximum(covered.sum(axis=0), 1)}


def protection_values(component, variant, rebate2):
    """Per protection policy (and tree minus keep) the ``(L, 2)`` value per order."""
    _, _, keys = _sim_keys(variant)
    out = {}
    for policy in PROTECTION_POLICIES:
        cells = component[f"protection_{policy}__{keys[policy]}"]
        out[policy] = value_at_rebate(cells[..., 0], cells[..., 1], rebate2) / np.maximum(
            cells[..., 2], 1)
    for policy in ("tree_int8_cancel", "tree_int8_move"):
        out[f"{policy}_minus_keep"] = out[policy] - out["keep_all"]
    return out


def scenario_values(components, masks, variant, regime, tapes):
    """``{framework: {policy: array (symbol_days, L, 2)}}`` for one variant and fee regime."""
    out = {"gate_a": {}, "must_complete": {}, "protection": {}}
    for policy in POSTING_POLICIES:
        rows = {"gate_a": [], "must_complete": []}
        for component, mask in zip(components, masks[policy]):
            taker2, rebate2 = regime_fees(regime, tapes.get(component["symbol"]))
            for framework, value in symbol_day_values(component, mask, variant, taker2,
                                                      rebate2).items():
                rows[framework].append(value)
        for framework, values in rows.items():
            out[framework][policy] = np.stack(values)
    rows = {}
    for component in components:
        _, rebate2 = regime_fees(regime, tapes.get(component["symbol"]))
        for policy, value in protection_values(component, variant, rebate2).items():
            rows.setdefault(policy, []).append(value)
    out["protection"] = {policy: np.stack(values) for policy, values in rows.items()}
    return out


def cell_statistics(values, baseline, *, resamples):
    """Mean, bootstrap, sign-flip and t interval of one cell, and its paired change."""
    band = paired_bootstrap(values, resamples=resamples)
    flip = sign_flip_test(values)
    t = t_interval(values)
    diff = np.asarray(values) - np.asarray(baseline)
    out = {"mean": float(np.mean(values)), "boot_ci95_low": band["ci95_low"],
           "boot_ci95_high": band["ci95_high"], "p_sign_flip": flip["p_sign_flip"],
           "t_ci95_low": t["t_ci95_low"], "t_ci95_high": t["t_ci95_high"],
           "per_symbol_day": [float(v) for v in values]}
    if np.any(diff != 0):
        dt = t_interval(diff)
        out["vs_baseline"] = {"mean_diff": float(diff.mean()),
                              "p_sign_flip": sign_flip_test(diff)["p_sign_flip"],
                              "t_ci95_low": dt["t_ci95_low"], "t_ci95_high": dt["t_ci95_high"],
                              "positive_pairs": int((diff > 0).sum()),
                              "negative_pairs": int((diff < 0).sum())}
    else:
        out["vs_baseline"] = {"mean_diff": 0.0, "p_sign_flip": 1.0, "t_ci95_low": 0.0,
                              "t_ci95_high": 0.0, "positive_pairs": 0, "negative_pairs": 0}
    return out


def group_section(components, thresholds, tapes, *, resamples):
    latencies = [int(v) for v in components[0]["latencies_ns"]]
    scores = np.concatenate([c["score_tree_int8"] for c in components])
    pooled = posting_masks({"tree_int8": scores}, {"tree_int8": thresholds["tree_int8"]},
                           np.zeros(scores.size))
    spans, start = [], 0
    for c in components:
        spans.append((start, start + c["side"].size))
        start += c["side"].size
    masks = {policy: [pooled[policy][lo:hi] for lo, hi in spans] for policy in POSTING_POLICIES}
    regimes = [r for r in FEE_REGIMES
               if r[0] != TAPE_DEFAULT or all(c["symbol"] in tapes for c in components)]
    baseline = scenario_values(components, masks, "baseline", FEE_REGIMES[0], tapes)
    section = {"symbol_days": len(components),
               "keys": [[c["symbol"], c["day"]] for c in components],
               "posted_fraction": {p: float(pooled[p].mean()) for p in POSTING_POLICIES},
               "walk": {c["symbol"]: c["walk"] for c in components},
               "fee_regimes": [r[0] for r in regimes], "scenarios": {}}
    for variant, *_ in VARIANTS:
        for regime in regimes:
            values = scenario_values(components, masks, variant, regime, tapes)
            cells = {}
            for framework, policies in values.items():
                for policy, array in policies.items():
                    for li, latency in enumerate(latencies):
                        for bi, bound in enumerate(BOUNDS):
                            cells.setdefault(framework, {}).setdefault(policy, {}).setdefault(
                                str(latency), {})[bound] = cell_statistics(
                                    array[:, li, bi], baseline[framework][policy][:, li, bi],
                                    resamples=resamples)
            section["scenarios"].setdefault(variant, {})[regime[0]] = cells
    return section


def table_rows(report, only_headline=False):
    rows = []
    for label, _ in GROUPS:
        section = report.get(label)
        if not section:
            continue
        for variant, regimes in section["scenarios"].items():
            for regime, frameworks in regimes.items():
                for framework, policies in frameworks.items():
                    for policy, latencies in policies.items():
                        for latency, bounds in latencies.items():
                            for bound, cell in bounds.items():
                                if only_headline and (framework, policy, int(latency),
                                                      bound) not in HEADLINE:
                                    continue
                                d = cell["vs_baseline"]
                                rows.append([label, variant, regime, framework, policy,
                                             int(latency), bound, section["symbol_days"],
                                             cell["mean"], cell["boot_ci95_low"],
                                             cell["boot_ci95_high"], cell["p_sign_flip"],
                                             cell["t_ci95_low"], cell["t_ci95_high"],
                                             d["mean_diff"], d["p_sign_flip"], d["t_ci95_low"],
                                             d["t_ci95_high"], d["positive_pairs"],
                                             d["negative_pairs"], UNIT])
    return rows


def report_stage(args):
    split = read_json(args.split)
    day = args.day or split["days"]["test"][0]
    thresholds = read_json(args.models / "policy.json")["thresholds"]
    tapes = {}
    if args.tapes:
        tapes = {s: v["tape"] for s, v in read_json(args.tapes)["symbols"].items()}
    held_out = set(split["held_out_symbols"])
    folder = args.output_dir / "components" / day
    report = {"schema": "itch-sim-fidelity-report", "contract": contract(), "day": day,
              "split": str(args.split), "models": str(args.models),
              "tapes": tapes, "tapes_source": str(args.tapes) if args.tapes else None,
              "units": UNIT + "; divide by 2 for price(4), by 20000 for dollars",
              "fee_regimes_half_units": {name: {"taker2": taker2, "rebate2": rebate2}
                                         for name, taker2, rebate2 in FEE_REGIMES},
              "variants": {name: {"sweep_cap": a, "move_fix": b, "take_latency": c}
                           for name, a, b, c in VARIANTS},
              "latencies_ns": list(LATENCIES_NS), "resamples": args.bootstrap,
              "headline_cells": [list(h) for h in HEADLINE]}
    for label, is_held_out in GROUPS:
        symbols = sorted(s for s in split["universe"] if (s in held_out) == is_held_out)
        paths = [folder / f"{s}.npz" for s in symbols if (folder / f"{s}.npz").exists()]
        missing = [s for s in symbols if not (folder / f"{s}.npz").exists()]
        if missing:
            print(json.dumps({"missing_components": [label, missing]}), flush=True)
        if not paths:
            continue
        report[label] = group_section([load_component(p) for p in paths], thresholds, tapes,
                                      resamples=args.bootstrap)
        report[label]["missing_symbols"] = missing
    write_json(args.output_dir / "report.json", report)
    write_csv(args.output_dir / "cells.csv", CELLS_HEADER, table_rows(report))
    write_csv(args.output_dir / "headline.csv", CELLS_HEADER, table_rows(report, True))
    write_run_info(
        args.output_dir, command=command_line("src.commands.itch_fidelity", args.argv),
        # {variant: {fee regime: record}} over the regimes any group scored.
        simulator={name: {regime: simulator_record(sweep_cap=a, move_fix=b, take_latency=c,
                                                   fee_regime=regime)
                          for regime, *_ in FEE_REGIMES
                          if any(regime in report[label]["fee_regimes"]
                                 for label, _ in GROUPS if label in report)}
                   for name, a, b, c in VARIANTS},
        args=vars(args),
        name=f"t64-sim-fidelity-{day}",
        title="Simulator fidelity and fee regimes: headline numbers under F2-F5",
        hypothesis=("The headline signs survive the audit fixes: capping sweep-through fills "
                    "(F2) makes Gate A always-post less negative but still negative; the "
                    "Nasdaq Tape C default rebate (F5) lowers the must-complete always-post "
                    "saving by about 270 per candidate; under the $0.0010 access-fee cap the "
                    "held-out must-complete always-post saving falls below +300."),
        how_to_analyse={
            "tables": {"headline.csv": "the published headline cells for every variant and "
                                       "fee regime: mean, percentile bootstrap, exact "
                                       "sign-flip p and t interval over symbol-days, and the "
                                       "paired change against baseline at contract fees",
                       "cells.csv": "the same for every latency, bound and policy",
                       "report.json": "per-symbol-day values, tapes, depth-walk diagnostics"},
            "plots": [],
            "confirms_if": "gate_a always_post stays negative under f2_sweep_cap but rises; "
                           "must_complete always_post at tape_default is ~270 below contract; "
                           "cap10_* held-out must_complete always_post is below +300",
            "refutes_if": "f2 turns Gate A always-post positive or leaves it unchanged, the "
                          "tape default moves the saving by far more or less than ~270, or the "
                          "capped-fee saving stays above +300"},
        evidence_label="research-model-one-week; secondary analysis of frozen decisions under "
                       "simulator and fee variants, not a policy and not a profitability claim",
        inputs=[f"{args.output_dir}/components/{day}/*.npz", str(args.split),
                f"{args.models}/policy.json"] + ([str(args.tapes)] if args.tapes else []),
        caveats=["Every variant is an analysis option; the itch-v1 labels and contract are "
                 "unchanged (baseline reproduces the published cells).",
                 "Fee regimes are applied linearly after simulation; per-tape rebates use the "
                 "ITCH Stock Directory market category of the sealed day.",
                 "The depth walk sees displayed liquidity only (no hidden orders, no impact on "
                 "other participants).",
                 "Held-out n = 4 symbol-days: the smallest two-sided sign-flip p is 0.125.",
                 "Latencies inside the 30 us race window are bracketed by the bounds, not "
                 "resolved."])
    print(json.dumps({label: {variant: report[label]["scenarios"][variant]["contract"][
        "must_complete"]["always_post"]["100"]["pessimistic"]["mean"]
        for variant, *_ in VARIANTS} for label, _ in GROUPS if label in report}, indent=1))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="stage", required=True)
    tape = sub.add_parser("tape", help="listing tape per symbol from a raw ITCH day prefix")
    tape.add_argument("source", type=Path)
    tape.add_argument("--output", type=Path, required=True)
    day = sub.add_parser("day", help="one process per symbol-day (heavy)")
    day.add_argument("derived", type=Path, help="directory of <day>/<symbol>.npz events")
    day.add_argument("--symbol", action="append", help="repeatable; default every symbol")
    day.add_argument("--protection", type=Path, default=Path("results/itch-protection"),
                     help="frozen protection-tree-int8.json and report.json (read only)")
    rep = sub.add_parser("report", help="pool the components (light)")
    rep.add_argument("--bootstrap", type=int, default=10000)
    rep.add_argument("--tapes", type=Path, help="tape stage output; needed for tape_default")
    for p in (tape, day, rep):
        p.add_argument("--split", type=Path, required=True)
    for p in (day, rep):
        p.add_argument("--models", type=Path, default=Path("results/itch-models"))
        p.add_argument("--day", help="default: the split's sealed test day")
        p.add_argument("--output-dir", type=Path, default=Path("results/t64-fidelity"))
    args = parser.parse_args(argv)
    args.argv = argv
    {"tape": tape_stage, "day": day_stage, "report": report_stage}[args.stage](args)


if __name__ == "__main__":
    main()

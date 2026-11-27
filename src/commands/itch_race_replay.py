"""Probabilistic race replay: P(win | L), protection value vs L, and the MSL.

Three stages, run from the repository root::

    python -m src.commands.itch_race_replay replay data/itch/derived \
        --split manifests/itch-split-v1.json --policy results/itch-models/policy.json \
        --protection results/itch-protection --race-timing results/race-timing \
        --output-dir results/race-replay [--symbols A,B]
    python -m src.commands.itch_race_replay validate --output-dir results/race-replay
    python -m src.commands.itch_race_replay report --split manifests/itch-split-v1.json \
        --race-timing results/race-timing --output-dir results/race-replay

``replay`` writes one ``per-symbol-day/<day>_<SYMBOL>.json`` per sealed-test
symbol-day (several processes may split ``--symbols``). ``validate`` runs the
known-answer gate. ``report`` aggregates everything into ``report.json``,
CSV tables, plots and ``run_info.json``. Method and identification:
``src/research/race_replay.py``. Research result on public sample data.
"""

import argparse
import datetime
import json
import socket
import subprocess
import sys
from pathlib import Path

import numpy as np

from ..data.files import load_events
from ..deployment.tree import tree_student_batch
from ..research.itch_protection import (
    build_protection_day,
    first_trigger,
    oracle_trigger,
    protection_value,
)
from ..research.paired_tests import paired_test
from ..research.race_replay import (
    DISPERSIONS,
    DRAWS,
    HORIZON_NS,
    LATENCY_GRID_NS,
    MIN_SYMBOL_TRIGGERS,
    RACE_TYPES,
    average_cells,
    bootstrap_means,
    dispersion_multipliers,
    draw_latencies,
    minimum_sufficient_latency,
    msl_band,
    orders_in_window,
    pooled_p_win,
    race_cell,
    shuffled_requests,
    subset_orders,
    synthetic_recovery,
)
from ..research.race_timing import TIME_BUCKETS
from ..research.simulator_mode import simulator_record
from ._frozen_protection import load_frozen_protection
from ._run_info import json_safe, read_json, write_csv

POLICIES = ("tree_int8_cancel", "oracle_cancel", "placebo_tree")
MODES = ("env_opt", "env_pess", "exact_opt", "exact_pess") + tuple(f"disp_{s}" for s in DISPERSIONS)
KERNEL = "touch_cancel_same_side/jitter"
TOLERANCES = (0.05, 0.01)
PAIRS = ((1_000, 10_000), (10_000, 50_000), (50_000, 200_000), (200_000, 1_000_000),
         (1_000, 1_000_000), (0, 1_000))
SYNTH_TOLERANCE = {"upper": 0.04, "upper_conditional": 0.1}
SYNTH_SCENARIOS = ({"seed": 7}, {"seed": 11, "probability": 0.5, "floor_ns": 8_000,
                                 "shape": 3.0, "scale_ns": 4_000})


def load_timing(root):
    """Entries ``(day, symbol, reactions)`` of the per-symbol-day race-timing reports."""
    out = []
    for path in sorted(Path(root).glob("*/*.json")):
        report = read_json(path)
        if "reactions" in report:
            out.append((path.parent.name, path.stem, report["reactions"]))
    return out


def timing_entry(reactions, name):
    entry = reactions.get(name)
    if entry is None or "bins" not in entry:
        return None
    return {**entry, **entry["bins"]}


def kernel_density(timing, symbol, exclude_day):
    """Same-side-cancel excess density for ``symbol`` from days other than ``exclude_day``."""
    def pool(rows):
        entries = [timing_entry(r, KERNEL) for _, _, r in rows]
        entries = [e for e in entries if e and e["triggers"] > 0]
        if not entries:
            return None, 0
        weights = np.array([e["triggers"] for e in entries], dtype=np.float64)
        density = (np.array([e["excess_density"] for e in entries]) * weights[:, None]).sum(
            axis=0) / weights.sum()
        return (entries[0]["edges_ns"], density), int(weights.sum())

    rows = [t for t in timing if t[0] != exclude_day]
    own, triggers = pool([t for t in rows if t[1] == symbol])
    if own is not None and triggers >= MIN_SYMBOL_TRIGGERS:
        return own, "symbol", triggers
    shared, triggers = pool(rows)
    return shared, "pooled", triggers


# ----------------------------------------------------------------------- replay

def replay_stage(args):
    split = read_json(args.split)
    shifts, artifact, threshold = load_frozen_protection(args.policy, args.protection)
    timing = load_timing(args.race_timing)
    day = split["days"]["test"][0]
    held_out = set(split["held_out_symbols"])
    wanted = args.symbols.split(",") if args.symbols else split["universe"]
    out_dir = args.output_dir / "per-symbol-day"
    out_dir.mkdir(parents=True, exist_ok=True)
    for symbol in wanted:
        path = args.derived / day / f"{symbol}.npz"
        if not path.exists():
            continue
        data = build_protection_day(load_events(path), shifts, symbol=symbol, day=day)
        tree = tree_student_batch(artifact, data["row_features"])[:, 0]
        tree_trigger = first_trigger(data, tree, threshold)
        oracle = oracle_trigger(data)
        if args.window:
            # Orders decided inside the time-of-day window only; triggers were computed on
            # the whole day (their values index rows) and are cut with the same mask.
            mask = orders_in_window(data, TIME_BUCKETS[args.window])
            data = subset_orders(data, mask)
            tree_trigger, oracle = tree_trigger[mask], oracle[mask]
        none = np.full(data["order_decision"].size, -1, dtype=np.int64)
        triggers = {"tree_int8_cancel": tree_trigger, "oracle_cancel": oracle,
                    "placebo_tree": shuffled_requests(data, tree_trigger, seed=args.seed)}
        (density_edges, density), source, n_trig = kernel_density(timing, symbol, day)
        z = dispersion_multipliers(density_edges, density, DRAWS)
        cells = {name: {mode: {} for mode in MODES} for name in triggers}
        for latency in LATENCY_GRID_NS:
            for bound, tag in ((0, "opt"), (1, "pess")):
                exact = race_cell(data, triggers, latency_ns=latency, bound=bound)
                keep_value = None
                for name, trigger in triggers.items():
                    cells[name][f"exact_{tag}"][str(latency)] = {
                        **exact[name], "keep": exact["_keep"]["value"],
                        "orders": exact["_keep"]["orders"]}
                for name, trigger in triggers.items():
                    if name == "placebo_tree":
                        continue
                    value = protection_value(data, trigger, latency_ns=latency, bound=bound)
                    if keep_value is None:
                        keep_value = protection_value(data, none, latency_ns=latency,
                                                      bound=bound)["value"]
                    cells[name][f"env_{tag}"][str(latency)] = {
                        "value": float(value["value"]), "keep": float(keep_value),
                        "orders": value["orders"], "triggered": value["triggered"]}
            for exponent in DISPERSIONS:
                runs = [race_cell(data, triggers, latency_ns=int(lam), bound=1)
                        for lam in draw_latencies(latency, z, exponent)]
                mean = average_cells(runs)
                for name in triggers:
                    cells[name][f"disp_{exponent}"][str(latency)] = {
                        **mean[name], "keep": mean["_keep"]["value"],
                        "orders": int(mean["_keep"]["orders"])}
        record = {"symbol": symbol, "day": day, "held_out": symbol in held_out,
                  "window": args.window or None,
                  "kernel": {"source": source, "triggers": n_trig, "multipliers": z},
                  "orders": int(none.size), "cells": cells}
        (out_dir / f"{day}_{symbol}.json").write_text(json.dumps(record) + "\n")
        print(json.dumps({"done": [day, symbol], "kernel": source}), flush=True)


# --------------------------------------------------------------------- validate

def validate_stage(args):
    from src.data.synthetic_itch import synthetic_day

    from ..data.l3_book import FEATURE_NAMES, BookConfig

    scenarios = []
    for options in SYNTH_SCENARIOS:
        result = synthetic_recovery(**options)
        passed = all(result["max_abs_error"][k] <= tol for k, tol in SYNTH_TOLERANCE.items())
        passed &= abs(result["null_mass_below_200us"]) <= 0.03 and result["lower_below_upper"]
        passed &= abs(result["background_survival"] - result["background_survival_true"]) <= 0.03
        scenarios.append({"options": options, "passed": bool(passed), **result})
    config = BookConfig(open_exclusion_ns=0, close_exclusion_ns=0,
                        decision_spacing_ns=20_000_000)
    data = build_protection_day(synthetic_day(seed=17, events=6000),
                                (0,) * len(FEATURE_NAMES), symbol="SYN", day="t", config=config)
    trigger = first_trigger(data, np.ones(data["row_order"].size), 0.0)
    fill = data["order_first_fill"]
    ok = (trigger >= 0) & (fill >= 0)
    gaps = fill[ok] - data["row_ts"][trigger[ok]]
    cell = race_cell(data, {"t": trigger}, latency_ns=1_000, bound=1)["t"]
    replay = {"races": cell["race"], "races_expected": int((gaps > 0).sum()),
              "won": cell["won"], "won_expected": int((gaps > 1_000).sum())}
    replay["passed"] = (replay["races"] == replay["races_expected"]
                        and replay["won"] == replay["won_expected"] and replay["races"] > 20)
    out = {"synthetic_recovery": scenarios, "replay_known_answer": replay,
           "passed": bool(all(s["passed"] for s in scenarios) and replay["passed"])}
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "validation.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({"validation_passed": out["passed"]}))


# ----------------------------------------------------------------------- report

def _band_cols(band, i):
    return [band[i][0], band[i][1]]


def population(timing, split):
    held_out = set(split["held_out_symbols"])
    out, rows = {}, []
    for race, response in RACE_TYPES.items():
        entries = []
        for day, symbol, reactions in timing:
            entry = timing_entry(reactions, f"{response}/jitter")
            if entry:
                entries.append({**entry, "symbol": symbol, "day": day})
        groups = {"pooled": entries,
                  "seen": [e for e in entries if e["symbol"] not in held_out],
                  "held_out": [e for e in entries if e["symbol"] in held_out]}
        for symbol in sorted({e["symbol"] for e in entries}):
            mine = [e for e in entries if e["symbol"] == symbol]
            if sum(e["triggers"] for e in mine) >= MIN_SYMBOL_TRIGGERS:
                groups[f"symbol:{symbol}"] = mine
        out[race] = {}
        for scope, members in groups.items():
            if not members:
                continue
            curves = pooled_p_win(members, bootstrap=500, seed=0)
            out[race][scope] = curves
            for i, latency in enumerate(curves["latencies_ns"]):
                rows.append([race, scope, latency, curves["symbol_days"], curves["triggers"],
                             curves["excess_mass"], curves["excess_mass_unclipped"],
                             curves["upper_conditional_unclipped"][i], curves["upper_unclipped"][i]]
                            + [x for key in ("upper_conditional", "upper", "lower")
                               for x in (curves[key][i], *_band_cols(curves[f"{key}_band"], i))])
    header = ["race", "scope", "latency_ns", "symbol_days", "triggers", "excess_mass",
              "excess_mass_unclipped", "upper_conditional_unclipped", "upper_unclipped"] + [
        f"{key}{suffix}" for key in ("upper_conditional", "upper", "lower")
        for suffix in ("", "_lo", "_hi")]
    return out, header, rows


def _stack(records, policy, mode, key):
    return np.array([[r["cells"][policy][mode][str(lat)].get(key, np.nan)
                      for lat in LATENCY_GRID_NS] for r in records], dtype=np.float64)


def value_tables(records, split_name, resamples=2000):
    """Value, benefit, win-rate, MSL and paired-test tables for one symbol group."""
    summary, curve_rows, msl_rows, pair_rows = {}, [], [], []
    lat = list(LATENCY_GRID_NS)
    for policy in POLICIES:
        for mode in MODES:
            if mode.startswith("env") and policy == "placebo_tree":
                continue
            orders = _stack(records, policy, mode, "orders")
            value = _stack(records, policy, mode, "value") / orders
            keep = _stack(records, policy, mode, "keep") / orders
            benefit = value - keep
            n = len(records)
            base = bootstrap_means(np.hstack([value, keep]), resamples=resamples, seed=1)
            v_draw, k_draw = base[:, :len(lat)], base[:, len(lat):]
            b_draw = v_draw - k_draw
            race = _stack(records, policy, mode, "race")
            has_race = not np.isnan(race).all()
            if has_race:
                won, toxic_won = _stack(records, policy, mode, "won"), _stack(
                    records, policy, mode, "toxic_won")
                toxic = _stack(records, policy, mode, "toxic_race")
                contested = _stack(records, policy, mode, "contested")
                trig = _stack(records, policy, mode, "triggered")
                rd = bootstrap_means(np.hstack([won, race]), resamples=resamples, seed=2)
                p_draw = rd[:, :len(lat)] / np.maximum(rd[:, len(lat):], 1e-12)
                p_win = won.sum(0) / np.maximum(race.sum(0), 1)
                p_toxic = toxic_won.sum(0) / np.maximum(toxic.sum(0), 1)
                p_band = np.quantile(p_draw, (0.025, 0.975), axis=0)
                share = contested.sum(0) / np.maximum(race.sum(0), 1)
            for i, latency in enumerate(lat):
                row = [split_name, policy, mode, latency, n, value[:, i].mean(),
                       *np.quantile(v_draw[:, i], (0.025, 0.975)), keep[:, i].mean(),
                       benefit[:, i].mean(), *np.quantile(b_draw[:, i], (0.025, 0.975))]
                row += ([p_win[i], p_band[0, i], p_band[1, i], p_toxic[i], share[i],
                         race[:, i].sum(), trig[:, i].sum()] if has_race else [None] * 7)
                curve_rows.append(row)
            for kind, centre, draws in (("value", value.mean(0), v_draw),
                                        ("benefit", benefit.mean(0), b_draw)):
                for tol in TOLERANCES:
                    msl = minimum_sufficient_latency(lat, centre, tol)
                    band = msl_band(lat, draws, tol)
                    msl_rows.append([split_name, policy, mode, kind, tol, msl, *band])
                    summary.setdefault(policy, {}).setdefault(mode, {})[
                        f"msl_{kind}_{tol}"] = {"msl_ns": msl, "band_ns": band}
            if mode in ("exact_pess", "disp_1.0") and policy != "oracle_cancel":
                for l1, l2 in PAIRS:
                    test = paired_test(value[:, lat.index(l1)], value[:, lat.index(l2)])
                    pair_rows.append([split_name, policy, mode, l1, l2, test["n"],
                                      test["mean_diff"], test["ci95_low"], test["ci95_high"],
                                      test["p_bootstrap"], test["p_sign_flip"],
                                      test["min_attainable_p"], test["positive_pairs"],
                                      test["negative_pairs"]])
    return summary, curve_rows, msl_rows, pair_rows


CURVE_HEADER = ["split", "policy", "mode", "latency_ns", "symbol_days", "value_per_order",
                "value_lo", "value_hi", "keep_value_per_order", "benefit_per_order",
                "benefit_lo", "benefit_hi", "p_win", "p_win_lo", "p_win_hi", "p_win_toxic",
                "contested_share", "races", "triggered"]
MSL_HEADER = ["split", "policy", "mode", "kind", "tolerance", "msl_ns", "msl_lo_ns", "msl_hi_ns"]
PAIR_HEADER = ["split", "policy", "mode", "latency_a_ns", "latency_b_ns", "n",
               "mean_diff_a_minus_b", "ci95_low", "ci95_high", "p_bootstrap",
               "p_sign_flip", "min_attainable_p",
               "positive_pairs", "negative_pairs"]


def placebo_gate(curve_rows):
    """Shuffled triggers must show no latency sensitivity between 1 us and 30 us."""
    out = {}
    for split in sorted({r[0] for r in curve_rows}):
        def benefit(policy, latency):
            return next(r[9] for r in curve_rows if r[:4] == [split, policy, "exact_pess", latency])
        b0 = benefit("placebo_tree", 0)
        drop = benefit("placebo_tree", 1_000) - benefit("placebo_tree", 30_000)
        real = benefit("tree_int8_cancel", 1_000) - benefit("tree_int8_cancel", 30_000)
        flat = bool(abs(drop) <= 0.01 * abs(b0))
        more_sensitive = bool(real > drop)
        out[split] = {"placebo_benefit_at_0": b0, "placebo_drop_1_to_30us": drop,
                      "real_drop_1_to_30us": real, "placebo_flat": flat,
                      "real_more_sensitive_than_placebo": more_sensitive,
                      "passed": flat and more_sensitive}
    return out


def envelope_check(curve_rows):
    """Do the disp_* benefit curves lie between env_pess and env_opt at every latency?

    Reported for the tree policy per split (``within`` is the share of
    (mode, latency) points inside the closed interval, with 1% of |benefit at 0|
    slack). Not part of the gate: disp_* use the pessimistic tie bound, so the
    claim is a diagnostic.
    """
    out = {}
    for split in sorted({r[0] for r in curve_rows}):
        def benefit(mode, latency, split=split):
            return next(r[9] for r in curve_rows
                        if r[:4] == [split, "tree_int8_cancel", mode, latency])
        slack = 0.01 * abs(benefit("env_opt", 0))
        points = []
        for mode in (f"disp_{s}" for s in DISPERSIONS):
            for latency in LATENCY_GRID_NS:
                lo, hi = sorted((benefit("env_pess", latency), benefit("env_opt", latency)))
                points.append(lo - slack <= benefit(mode, latency) <= hi + slack)
        out[split] = {"within": float(np.mean(points)), "all_within": bool(all(points))}
    return out


def population_placebo(timing):
    """Pooled real placebo-gate excess (20-50 us, same-side cancels) from the timing reports."""
    values = []
    for _, _, reactions in timing:
        entry = reactions.get("touch_cancel_same_side/placebo_gate")
        if entry and entry["triggers"]:
            values.append((entry["triggers"], entry["excess_mass_by_window_ns"]["20000-50000"]))
    if not values:
        return {"passed": False, "reason": "no placebo_gate entries"}
    mean = sum(t * v for t, v in values) / sum(t for t, _ in values)
    return {"excess_20_50us": mean, "passed": bool(abs(mean) <= 0.02)}


def plots(population_data, tables, path_prefix):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, axes = plt.subplots(1, 3, figsize=(13, 3.8), sharey=True)
    for axis, race in zip(axes, RACE_TYPES):
        curves = population_data[race].get("pooled")
        if not curves:
            continue
        x = np.array(curves["latencies_ns"][1:]) / 1e3
        for key, style in (("upper_conditional", "-"), ("upper", "--"), ("lower", ":")):
            axis.plot(x, np.array(curves[key])[1:], style, label=key)
            if key == "upper_conditional":
                band = np.array(curves[f"{key}_band"])[1:]
                axis.fill_between(x, band[:, 0], band[:, 1], alpha=0.2)
        axis.set_xscale("log")
        axis.set_title(race)
        axis.set_xlabel("our latency L (us)")
    axes[0].set_ylabel("P(win | L)")
    axes[0].legend(fontsize=7)
    figure.tight_layout()
    figure.savefig(f"{path_prefix}-pwin.png", dpi=140)
    plt.close(figure)
    figure, axes = plt.subplots(1, 2, figsize=(11, 4))
    for axis, (split, rows) in zip(axes, tables.items()):
        for mode, style in (("env_pess", ":"), ("env_opt", ":"), ("exact_pess", "-"),
                            ("disp_0.5", "--"), ("disp_1.0", "-.")):
            sel = [r for r in rows if r[1] == "tree_int8_cancel" and r[2] == mode and r[3] > 0]
            if not sel:
                continue
            x = [r[3] / 1e3 for r in sel]
            axis.plot(x, [r[9] for r in sel], style, label=mode)
            if mode == "disp_1.0":
                axis.fill_between(x, [r[10] for r in sel], [r[11] for r in sel], alpha=0.2)
        axis.set_xscale("log")
        axis.set_title(f"INT8 tree cancel, {split}")
        axis.set_xlabel("L (us)")
        axis.set_ylabel("benefit over keep (half price(4) x shares / order)")
    axes[0].legend(fontsize=7)
    figure.tight_layout()
    figure.savefig(f"{path_prefix}-value.png", dpi=140)
    plt.close(figure)


def git(*cmd):
    return subprocess.run(["git", *cmd], capture_output=True, text=True, check=False).stdout.strip()


def write_run_info(out, args, passed):
    info = {
        "name": "race-replay",
        "title": "Probabilistic race replay: P(win | L), protection value curve and MSL",
        "command": " ".join([sys.executable.split("/")[-1], "-m", "src.commands.itch_race_replay",
                             *sys.argv[1:]]),
        "stages": ["replay (sharded by --symbols)", "validate", "report"],
        "git_commit": git("rev-parse", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain")),
        "date": datetime.date.today().isoformat(),
        "machine": socket.gethostname(),
        "inputs": [str(args.split), str(args.race_timing) + "/*/*.json",
                   "data/itch/derived/<test day>/*.npz",
                   "results/itch-protection/{report,protection-tree-int8}.json",
                   "results/itch-models/policy.json"],
        "hypothesis": ("Replacing the +-30 us optimistic/pessimistic bracket by the measured "
                       "competitor reaction-time distribution gives a P(win | L) and a "
                       "protection-value curve whose minimum sufficient latency (MSL) can be "
                       "read off with bootstrap bands. Valid only if the validation gate passes "
                       f"(this run: {'passed' if passed else 'FAILED'})."),
        "how_to_analyse": {
            "tables": {
                "p_win.csv": "one row per race type, scope (pooled/seen/held_out/symbol:X) and "
                             "latency; key columns upper_conditional, upper, lower with 95% "
                             "bootstrap bands over symbol-days. These clip negative density "
                             "bins, which biases the excess mass up and P(win) down (synthetic "
                             "gate: mass 0.334 vs true 0.3), so 'upper' is an estimate, not a "
                             "strict bound; *_unclipped columns keep the negative bins",
                "value_curve.csv": "one row per split, policy, mode and latency; key columns "
                                   "value_per_order, benefit_per_order (over keep), p_win "
                                   "(replay races won), contested_share",
                "msl.csv": "one row per split, policy, mode, kind (value|benefit) and "
                           "tolerance; msl_ns (log-linearly interpolated first crossing) with "
                           "bootstrap band (0 = below 1 us, inf = beyond "
                           "1 ms)",
                "paired_tests.csv": "one row per latency pair: value(L_a) - value(L_b) over "
                                    "symbol-days with bootstrap and sign-flip p-values",
                "validation.csv": "one row per gate component with pass flag"},
            "plots": ["p_win.csv: latency_ns (log) vs upper_conditional, grouped by race, "
                      "bands lo/hi", "value_curve.csv: latency_ns (log) vs benefit_per_order, "
                      "grouped by mode, split by split"],
            "confirms_if": "the gate passes (synthetic recovery, replay known answer, "
                           "population placebo, and per split the shuffled-trigger benefit is "
                           "flat from 1 to 30 us while the real-trigger benefit drops more "
                           "over 1 to 30 us than the placebo). The disp_* versus env_* "
                           "envelope is a reported diagnostic (report.json gate."
                           "envelope_diagnostic), not a gate condition; disp_* use the "
                           "pessimistic tie bound only",
            "refutes_if": "the gate fails, or the real-trigger benefit drop over 1 to 30 us is "
                          "not larger than the shuffled-trigger placebo's"},
        "evidence_label": "research result on public sample data (not a policy)",
        "caveats": [
            "No market impact: outcomes at exact L are fixed by the observed event stream; the "
            "dispersion modes assume our latency spread equals the market's relative reaction "
            "spread (s=1) or its square root (s=0.5)",
            "Reaction mass beyond 200 us is dropped (placebos disagree there)",
            "P(win) curves clip negative density bins: biased estimates (excess mass too high, "
            "'upper' too low), measured on the synthetic gate; unclipped variants are reported",
            "MSL is the log-linearly interpolated first crossing of a two-sided band of "
            "relative width p around the L=0 value (scan from the left; 0 if the first "
            "positive grid point fails); bootstrap curves that re-enter the band are not "
            "counted",
            "Population P(win) curves pool all 80 symbol-days including the sealed test day; "
            "nothing is tuned on it and the dispersion kernel excludes the test day",
            "Paired tests are unadjusted for multiplicity (see SUMMARY.md)",
            "L is an exchange-to-exchange latency; on-chip 0.44-0.54 us is not such an L",
            "One sealed test day; held-out set is 4 symbols, so sign-flip tests cannot reach "
            "small p"],
        "simulator": simulator_record(),
        "arguments": json_safe(vars(args))}
    (out / "run_info.json").write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")


def report_stage(args):
    split = read_json(args.split)
    out = args.output_dir
    timing = load_timing(args.race_timing)
    records = [read_json(p) for p in sorted((out / "per-symbol-day").glob("*.json"))]
    validation = read_json(out / "validation.json")
    pop, pop_header, pop_rows = population(timing, split)
    write_csv(out / "p_win.csv", pop_header, pop_rows)
    report = {"label": "research result on public sample data (not a policy)",
              "horizon_ns": HORIZON_NS, "population": pop, "value": {}}
    tables, all_msl, all_pairs, all_curves = {}, [], [], []
    for name, members in (("seen", [r for r in records if not r["held_out"]]),
                          ("held_out", [r for r in records if r["held_out"]])):
        if not members:
            continue
        summary, curve_rows, msl_rows, pair_rows = value_tables(members, name)
        report["value"][name] = {"symbol_days": len(members), "summary": summary,
                                 "kernels": {r["symbol"]: r["kernel"]["source"]
                                             for r in members}}
        tables[name] = curve_rows
        all_curves += curve_rows
        all_msl += msl_rows
        all_pairs += pair_rows
    write_csv(out / "value_curve.csv", CURVE_HEADER, all_curves)
    write_csv(out / "msl.csv", MSL_HEADER, all_msl)
    write_csv(out / "paired_tests.csv", PAIR_HEADER, all_pairs)
    value_gate = placebo_gate(all_curves)
    pop_gate = population_placebo(timing)
    envelope = envelope_check(all_curves)
    gate_rows = [["synthetic_recovery_" + str(i), s["passed"]]
                 for i, s in enumerate(validation["synthetic_recovery"])]
    gate_rows += [["replay_known_answer", validation["replay_known_answer"]["passed"]],
                  ["population_placebo_gate", pop_gate["passed"]]]
    gate_rows += [[f"value_placebo_{k}", v["passed"]] for k, v in value_gate.items()]
    passed = all(row[1] for row in gate_rows)
    write_csv(out / "validation.csv", ["component", "passed"], gate_rows)
    report["gate"] = {"passed": passed, "validation": validation,
                      "population_placebo": pop_gate, "value_placebo": value_gate,
                      "envelope_diagnostic": envelope,
                      "rule": "if not passed, the curves are not findings"}
    (out / "report.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    plots(pop, tables, str(out / "curve"))
    write_run_info(out, args, passed)
    print(json.dumps({"gate_passed": passed, "symbol_days": len(records)}))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="stage", required=True)
    replay = sub.add_parser("replay")
    replay.add_argument("derived", type=Path)
    replay.add_argument("--split", type=Path, required=True)
    replay.add_argument("--policy", type=Path, required=True)
    replay.add_argument("--protection", type=Path, required=True)
    replay.add_argument("--race-timing", type=Path, required=True)
    replay.add_argument("--symbols", default="")
    replay.add_argument("--seed", type=int, default=5)
    replay.add_argument("--window", choices=sorted(TIME_BUCKETS), default="",
                        help="only orders decided inside this time-of-day bucket")
    validate = sub.add_parser("validate")
    report = sub.add_parser("report")
    report.add_argument("--split", type=Path, required=True)
    report.add_argument("--race-timing", type=Path, required=True)
    for p in (replay, validate, report):
        p.add_argument("--output-dir", type=Path, default=Path("results/race-replay"))
    args = parser.parse_args(argv)
    {"replay": replay_stage, "validate": validate_stage, "report": report_stage}[args.stage](args)


if __name__ == "__main__":
    main()

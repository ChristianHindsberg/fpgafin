"""Train and evaluate event-driven quote protection (Pivot 1).

Usage::

    python -m src.commands.itch_protection data/itch/derived \
        --split manifests/itch-split-v1.json --policy results/itch-models/policy.json \
        --output-dir results/itch-protection

The protection model shares the posting model's 20 INT8 features and shifts,
so the on-chip book and tree serve both decisions. The validation day
chooses the cancel threshold; the sealed test day is read once at the end.
Writes ``report.json``, ``protection-tree-int8.json``, and ``curve.png``.

Frozen evaluation on further days (never refits, never writes the stored report)::

    python -m src.commands.itch_protection data/itch/derived \
        --split manifests/itch-split-v2-oot.json --policy results/itch-models/policy.json \
        --evaluate-days 2026-05-15 2026-05-18 2026-06-12 --output-dir results/protection-oot2026

uses ``protection-tree-int8.json`` and the tree threshold from ``--frozen-dir``
(default ``results/itch-protection``, read only) and writes ``per_symbol_day.csv``,
``summary.json``, ``summary.csv`` and ``run_info.json`` to ``--output-dir``.
"""

import argparse
import csv
import json
import socket
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.metrics import brier_score_loss, roc_auc_score

from ..data.files import load_events
from ..data.l3_book import FEATURE_NAMES
from ..deployment.tree import export_tree_student, tree_student_batch
from ..research.contract_itch import LATENCY_GRID_NS, contract
from ..research.itch_protection import (
    IMMINENT_NS,
    build_protection_day,
    first_trigger,
    oracle_trigger,
    participant_cancel_gaps,
    protection_value,
    trigger_gaps,
)
from ..research.paired_tests import paired_test, require_unchanged
from ..research.simulator_mode import simulator_record
from ._frozen_protection import load_frozen_protection
from ._run_info import command_line, read_json, write_run_info

NEGATIVE_SAMPLE = 0.05
QUANTILES = (0.5, 0.9, 0.95, 0.98, 0.99, 0.995, 0.999)


def iter_days(root, days, symbols, shifts):
    for day in days:
        for symbol in symbols:
            path = Path(root) / day / f"{symbol}.npz"
            if path.exists():
                yield build_protection_day(load_events(path), shifts, symbol=symbol, day=day)


def _training_rows(datasets, seed):
    rng = np.random.default_rng(seed)
    xs, ys, toxic = [], [], []
    for data in datasets:
        label = data["row_label"]
        keep = label | (rng.random(label.size) < NEGATIVE_SAMPLE)
        xs.append(data["row_features"][keep])
        ys.append(label[keep])
        toxic.append(data["order_toxic"][data["row_order"][keep]])
    return np.concatenate(xs), np.concatenate(ys), np.concatenate(toxic)


def _scores(model, features):
    return model.predict_proba(features.astype(np.float64))[:, 1]


def _cells(data, trigger, *, latencies, action):
    """Value per order for one symbol-day at every latency and bound."""
    out = {}
    for latency in latencies:
        for bound, name in enumerate(("optimistic", "pessimistic")):
            result = protection_value(data, trigger, latency_ns=latency, bound=bound,
                                      action=action)
            out[(str(latency), name)] = result
    return out


def aggregate_cells(per_day, keys):
    """Combine per-symbol-day results into means and 95% intervals.

    ``keys`` lists ``[symbol, day]`` in ``per_day`` order; each cell also stores
    the per-symbol-day values it averages as ``per_symbol_day`` (paired-test input).
    """
    cells = {}
    for key in per_day[0]:
        latency, bound = key
        results = [day[key] for day in per_day]
        values = np.asarray([r["value"] / max(r["orders"], 1) for r in results])
        cells.setdefault(latency, {})[bound] = {
            "value_per_order_mean": float(values.mean()),
            "value_per_order_ci95": float(1.96 * values.std(ddof=1) / np.sqrt(len(values)))
            if len(values) > 1 else float("nan"),
            "triggered": int(sum(r["triggered"] for r in results)),
            "orders": int(sum(r["orders"] for r in results)),
            "fills": int(sum(r["fills"] for r in results)),
            "per_symbol_day": {"keys": keys, "value_per_order": [float(v) for v in values]}}
    return cells




def _quantiles(values):
    values = np.asarray(values, dtype=np.float64)
    if not values.size:
        return {}
    return {str(q): float(np.quantile(values, q)) for q in (0.05, 0.25, 0.5, 0.75, 0.95)}


def _fit_models(root, split, seen, shifts):
    """Fit the teacher and the INT8 tree student; returns (teacher, artifact, labels)."""
    train_x, train_y, train_toxic = [], [], []
    for data in iter_days(root, split["days"]["train"], seen, shifts):
        x, y, toxic = _training_rows([data], seed=len(train_x))
        train_x.append(x)
        train_y.append(y)
        train_toxic.append(toxic)
        print(json.dumps({"train": [data["symbol"], data["day"]], "rows": int(len(x))}),
              flush=True)
    x = np.concatenate(train_x).astype(np.float64)
    y = np.concatenate(train_y)
    toxic = np.concatenate(train_toxic)
    teacher = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.08,
                                             max_leaf_nodes=31, random_state=31).fit(x, y)
    # INT8 tree student: head 0 imminent-toxic probability, head 1 eventual-toxic.
    target = teacher.predict_proba(x)[:, 1]
    options = {"max_iter": 32, "max_depth": 4, "max_leaf_nodes": 16, "learning_rate": 0.2,
               "random_state": 37}
    head_imminent = HistGradientBoostingRegressor(**options).fit(x, target)
    head_toxic = HistGradientBoostingRegressor(**options).fit(x, toxic.astype(np.float64))
    artifact = export_tree_student(head_imminent, head_toxic, FEATURE_NAMES,
                                   fill_scale=1 / 127, markout_scale=1 / 127,
                                   status="protection_research_model")
    return teacher, artifact, y


def _model_scores(teacher, artifact, data):
    teacher_scores = _scores(teacher, data["row_features"])
    tree_scores = tree_student_batch(artifact, data["row_features"])[:, 0]
    return {"teacher": teacher_scores, "tree_int8": tree_scores}


def _select_thresholds(root, split, seen, shifts, teacher, artifact):
    """Threshold per model on validation value at the 1 us reference cell.

    Pass 1 scores every validation symbol-day; pass 2 rebuilds each day to value
    candidate thresholds, so only one day's replay is in memory at a time. Returns
    (thresholds, value per candidate threshold, pooled scores, pooled labels).
    """
    val_days = split["days"]["validation"]
    pooled = {"teacher": [], "tree_int8": []}
    labels = []
    for data in iter_days(root, val_days, seen, shifts):
        scores = _model_scores(teacher, artifact, data)
        for name in pooled:
            pooled[name].append(scores[name])
        labels.append(data["row_label"])
    labels = np.concatenate(labels)
    candidates = {name: sorted({float(np.quantile(np.concatenate(values), q))
                                for q in QUANTILES}) for name, values in pooled.items()}
    totals = {name: {t: 0 for t in candidates[name]} for name in candidates}
    for data in iter_days(root, val_days, seen, shifts):
        scores = _model_scores(teacher, artifact, data)
        for name in candidates:
            for threshold in candidates[name]:
                totals[name][threshold] += protection_value(
                    data, first_trigger(data, scores[name], threshold), latency_ns=1_000,
                    bound=1)["value"]
    thresholds = {name: max(totals[name], key=lambda t: (totals[name][t], t))
                  for name in totals}
    return thresholds, totals, pooled, labels


def _validation_metrics(pooled, labels):
    metrics = {}
    for name, values in pooled.items():
        values = np.concatenate(values)
        probability = values / 127.0 if name == "tree_int8" else values
        metrics[name] = {
            "auc": float(roc_auc_score(labels, values)) if labels.any() else None,
            "brier": float(brier_score_loss(labels, np.clip(probability, 0, 1))),
            "positive_rate": float(labels.mean())}
    return metrics


def _sealed_section(root, split, label, symbols, shifts, teacher, artifact, thresholds,
                    latencies):
    """Sealed test day, one symbol-day at a time, for one symbol group."""
    policies = ("keep_all", "oracle_cancel", "teacher_cancel", "teacher_move",
                "tree_int8_cancel", "tree_int8_move")
    per_policy = {name: [] for name in policies}
    gaps = {"teacher": [], "tree_int8": [], "oracle": []}
    participant_gaps, sweeps, days, keys = [], 0, 0, []
    for data in iter_days(root, split["days"]["test"], symbols, shifts):
        days += 1
        keys.append([data["symbol"], data["day"]])
        scores = _model_scores(teacher, artifact, data)
        none = np.full(data["order_decision"].size, -1, dtype=np.int64)
        oracle = oracle_trigger(data)
        per_policy["keep_all"].append(_cells(data, none, latencies=latencies,
                                             action="cancel"))
        per_policy["oracle_cancel"].append(_cells(data, oracle, latencies=latencies,
                                                  action="cancel"))
        gaps["oracle"].append(trigger_gaps(data, oracle))
        for name in ("teacher", "tree_int8"):
            trigger = first_trigger(data, scores[name], thresholds[name])
            for action in ("cancel", "move"):
                per_policy[f"{name}_{action}"].append(
                    _cells(data, trigger, latencies=latencies, action=action))
            gaps[name].append(trigger_gaps(data, trigger))
        participants = participant_cancel_gaps(data["_replay"])
        participant_gaps.append(participants["gaps_ns"])
        sweeps += participants["sweeps"]
        print(json.dumps({label: [data["symbol"], data["day"]]}), flush=True)
    section = {"symbol_days": days}
    for name in policies:
        section[name] = aggregate_cells(per_policy[name], keys)
    for name, values in gaps.items():
        section[f"{name}_signal_to_fill_gap_ns"] = _quantiles(np.concatenate(values))
    all_gaps = np.concatenate(participant_gaps)
    section["participant_cancels_before_sweeps"] = {
        "sweeps": int(sweeps), "cancels_within_10ms": int(all_gaps.size),
        "gap_ns_quantiles": _quantiles(all_gaps),
        "fraction_within": {str(w): float(np.mean(all_gaps <= w)) if all_gaps.size else 0.0
                            for w in (1_000, 10_000, 30_000, 100_000, 1_000_000)}}
    return section


def run(root, split_path, policy_path, output_dir, *, latencies=LATENCY_GRID_NS):
    split = read_json(Path(split_path))
    policy = read_json(Path(policy_path))
    shifts = policy["feature_shifts"]
    held_out = set(split["held_out_symbols"])
    seen = [symbol for symbol in split["universe"] if symbol not in held_out]
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)

    teacher, artifact, y = _fit_models(root, split, seen, shifts)
    (output / "protection-tree-int8.json").write_text(json.dumps(artifact) + "\n")
    thresholds, totals, pooled, labels = _select_thresholds(
        root, split, seen, shifts, teacher, artifact)
    report = {"contract": contract(), "imminent_ns": IMMINENT_NS,
              "training_rows": int(len(y)), "training_positive_rate": float(y.mean()),
              "thresholds": thresholds,
              "threshold_selection": {name: [{"threshold": t, "value": v}
                                             for t, v in totals[name].items()]
                                      for name in totals},
              "validation_metrics": _validation_metrics(pooled, labels)}
    for label, symbols in (("test_seen", seen), ("test_held_out", sorted(held_out))):
        report[label] = _sealed_section(root, split, label, symbols, shifts, teacher,
                                        artifact, thresholds, latencies)
    (output / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    plot(report, output / "curve.png")
    return report


EVALUATED_POLICIES = ("keep_all", "oracle_cancel", "tree_int8_cancel", "tree_int8_move")


def evaluate_saved(root, split_path, policy_path, output_dir, *, latencies=LATENCY_GRID_NS):
    """Add per-symbol-day values to ``report.json`` without refitting anything.

    Uses the saved ``protection-tree-int8.json``, the posting policy's feature
    shifts, and the thresholds in the report; reads only the sealed test day.
    The teacher was not saved, so teacher policies keep their old aggregates and
    get no per-symbol-day list. Each recomputed aggregate must equal the stored
    one exactly, otherwise this raises and leaves ``report.json`` untouched.
    """
    split = read_json(Path(split_path))
    shifts = read_json(Path(policy_path))["feature_shifts"]
    held_out = set(split["held_out_symbols"])
    seen = [symbol for symbol in split["universe"] if symbol not in held_out]
    output = Path(output_dir)
    report = read_json(output / "report.json")
    artifact = read_json(output / "protection-tree-int8.json")
    threshold = report["thresholds"]["tree_int8"]
    fresh = {}
    for label, symbols in (("test_seen", seen), ("test_held_out", sorted(held_out))):
        per_policy = {name: [] for name in EVALUATED_POLICIES}
        keys = []
        for data in iter_days(root, split["days"]["test"], symbols, shifts):
            keys.append([data["symbol"], data["day"]])
            tree = tree_student_batch(artifact, data["row_features"])[:, 0]
            none = np.full(data["order_decision"].size, -1, dtype=np.int64)
            triggers = {"keep_all": none, "oracle_cancel": oracle_trigger(data),
                        "tree_int8_cancel": first_trigger(data, tree, threshold),
                        "tree_int8_move": first_trigger(data, tree, threshold)}
            for name in EVALUATED_POLICIES:
                action = "move" if name.endswith("move") else "cancel"
                per_policy[name].append(_cells(data, triggers[name], latencies=latencies,
                                               action=action))
            print(json.dumps({label: keys[-1]}), flush=True)
        fresh[label] = {name: aggregate_cells(cells, keys) for name, cells in per_policy.items()}
    for label, policies in fresh.items():
        for name, cells in policies.items():
            require_unchanged(cells, report[label][name], f"{label} {name}")
    for label, policies in fresh.items():
        report[label].update(json.loads(json.dumps(policies)))
    (output / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    return report


ROW_HEADER = ["day", "symbol", "held_out", "rule_pass", "policy", "latency_ns", "bound",
              "value_per_order", "orders", "triggered", "fills"]
SUMMARY_HEADER = [
    "scope", "day", "group", "latency_ns", "bound", "n_symbol_days", "keep_value_per_order",
    "tree_cancel_value_per_order", "oracle_cancel_value_per_order", "benefit_tree_minus_keep",
    "ci95_low", "ci95_high", "p_bootstrap", "p_sign_flip", "min_attainable_p",
    "positive_pairs", "negative_pairs"]
BOUNDS = ("optimistic", "pessimistic")


def rule_pass_pairs(split):
    """(symbol, day) pairs passing the universe rule (``universe_rule_2026``); None if absent."""
    rule = split.get("universe_rule_2026")
    if rule is None:
        return None
    days = split["days"]["out_of_time_test"]
    pairs = {(symbol, day) for symbol in rule["passing_on_all_three_days"] for day in days}
    for symbol, some in rule["passing_on_some_days"].items():
        pairs.update((symbol, day) for day in some)
    return pairs


def evaluate_days(root, split_path, policy_path, frozen_dir, output_dir, days, *,
                  latencies=LATENCY_GRID_NS):
    """Value per order of the frozen tree on ``days`` of the split's out-of-time set.

    Reads only ``protection-tree-int8.json`` and the tree threshold of ``report.json`` in
    ``frozen_dir``; nothing is refitted, and ``output_dir`` may not be ``frozen_dir``.
    Returns the symbol-day rows (``ROW_HEADER`` order) after writing the output files.
    """
    split = read_json(Path(split_path))
    fitted = set(split["days"]["train"]) | set(split["days"]["validation"])
    allowed = set(split["days"].get("out_of_time_test", ()))
    for day in days:
        if day in fitted or day not in allowed:
            raise SystemExit(f"{day} is not an out-of-time day of {split_path}")
    frozen, output = Path(frozen_dir), Path(output_dir)
    if frozen.resolve() == output.resolve():
        raise SystemExit("--output-dir must differ from --frozen-dir (frozen artifacts)")
    shifts, artifact, threshold = load_frozen_protection(policy_path, frozen)
    held_out = set(split["held_out_symbols"])
    passing = rule_pass_pairs(split)
    rows = []
    for day in days:
        for data in iter_days(root, [day], split["universe"], shifts):
            symbol = data["symbol"]
            tree = tree_student_batch(artifact, data["row_features"])[:, 0]
            none = np.full(data["order_decision"].size, -1, dtype=np.int64)
            triggers = {"keep_all": none, "oracle_cancel": oracle_trigger(data),
                        "tree_int8_cancel": first_trigger(data, tree, threshold),
                        "tree_int8_move": first_trigger(data, tree, threshold)}
            for name in EVALUATED_POLICIES:
                action = "move" if name.endswith("move") else "cancel"
                cells = _cells(data, triggers[name], latencies=latencies, action=action)
                for (latency, bound), r in cells.items():
                    rows.append([day, symbol, symbol in held_out,
                                 passing is None or (symbol, day) in passing, name, int(latency),
                                 bound, r["value"] / max(r["orders"], 1), r["orders"],
                                 r["triggered"], r["fills"]])
            print(json.dumps({"done": [day, symbol]}), flush=True)
    output.mkdir(parents=True, exist_ok=True)
    with (output / "per_symbol_day.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(ROW_HEADER)
        writer.writerows(rows)
    out_rows = oot_summary(rows, list(days), latencies, passing is not None)
    with (output / "summary.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(SUMMARY_HEADER)
        writer.writerows(out_rows)
    (output / "summary.json").write_text(json.dumps(
        {"threshold_tree_int8": threshold, "machine": socket.gethostname(),
         "columns": SUMMARY_HEADER, "rows": out_rows}) + "\n", encoding="utf-8")
    return rows


def oot_summary(rows, days, latencies, has_rule):
    """Paired tests (tree cancel vs keep) per scope, day view, group, latency and bound."""
    index = {}
    for r in rows:
        index.setdefault((r[4], r[5], r[6]), {})[(r[0], r[1])] = r
    out = []
    for scope in ("all16", "rule_pass") if has_rule else ("all16",):
        for day in ["pooled", *days]:
            for seen, group in ((None, "all"), (True, "seen"), (False, "held_out")):
                for latency in latencies:
                    for bound in BOUNDS:
                        def vec(policy):
                            cell = index.get((policy, latency, bound), {})
                            return {k: r[7] for k, r in cell.items()
                                    if (scope == "all16" or r[3])
                                    and (day == "pooled" or r[0] == day)
                                    and (seen is None or r[2] == (not seen))}
                        keep, tree, oracle = (vec("keep_all"), vec("tree_int8_cancel"),
                                              vec("oracle_cancel"))
                        keys = sorted(keep)
                        if len(keys) < 2:
                            continue
                        k = np.array([keep[x] for x in keys])
                        t = np.array([tree[x] for x in keys])
                        o = np.array([oracle[x] for x in keys])
                        test = paired_test(t, k)
                        out.append([scope, day, group, latency, bound, len(keys), k.mean(),
                                    t.mean(), o.mean(), test["mean_diff"], test["ci95_low"],
                                    test["ci95_high"], test["p_bootstrap"], test["p_sign_flip"],
                                    test["min_attainable_p"], test["positive_pairs"],
                                    test["negative_pairs"]])
    return out


def plot(report, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    figure, axes = plt.subplots(1, 2, figsize=(11, 4.2), sharey=False)
    for axis, label in zip(axes, ("test_seen", "test_held_out")):
        section = report[label]
        latencies = sorted(int(key) for key in section["keep_all"])
        for name, style in (("keep_all", ":"), ("tree_int8_cancel", "-"),
                            ("tree_int8_move", "-."), ("teacher_cancel", "--"),
                            ("oracle_cancel", "-")):
            for bound, alpha in (("pessimistic", 1.0), ("optimistic", 0.35)):
                axis.plot(latencies, [section[name][str(lat)][bound]["value_per_order_mean"]
                                      for lat in latencies], style, alpha=alpha,
                          label=f"{name} ({bound})" if bound == "pessimistic" else None)
        axis.axvspan(latencies[0], 30_000, color="#999999", alpha=0.15)
        axis.set_xscale("log")
        axis.set_title(f"Quote protection, {label}")
        axis.set_xlabel("decision + order latency (ns)")
        axis.set_ylabel("value per order (half price(4) x shares)")
    axes[0].legend(fontsize=7)
    figure.tight_layout()
    figure.savefig(path, dpi=150)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("derived", type=Path, help="directory of <day>/<symbol>.npz events")
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--evaluate-only", action="store_true",
                        help="add per-symbol-day values from the saved tree artifact; no refit")
    parser.add_argument("--evaluate-days", nargs="+", metavar="DAY",
                        help="evaluate the frozen tree on these out-of-time days of --split "
                             "into --output-dir; no refit, the stored report is not touched")
    parser.add_argument("--frozen-dir", type=Path, default=Path("results/itch-protection"),
                        help="read-only dir with protection-tree-int8.json and report.json")
    return parser


def write_evaluate_days_run_info(args, argv):
    write_run_info(
        args.output_dir, command=command_line("src.commands.itch_protection", argv),
        simulator=simulator_record(), args=vars(args),
        name=f"protection-{args.output_dir.name}",
        title="Frozen INT8 protection tree (learned cancel vs keep) on out-of-time days",
        hypothesis="The frozen tree's cancel beats keep-all at every latency and bound on "
                   "days it was not fitted or tuned on.",
        how_to_analyse={
            "tables": {"summary.csv": "scope (all16/rule_pass), day, group, latency, bound; "
                                      "benefit_tree_minus_keep with paired bootstrap CI and "
                                      "sign-flip p (src/research/paired_tests.py)",
                       "per_symbol_day.csv": "value per order per symbol-day, policy, "
                                             "latency, bound"},
            "confirms_if": "benefit positive with the CI above 0 and nearly all "
                           "symbol-days positive",
            "refutes_if": "the benefit is not positive or the tree loses to keep on many "
                          "symbol-days"},
        evidence_label="out-of-time replication on public sample data (research result, "
                       "not a policy); frozen artifacts, no refit",
        inputs=[f"{args.derived}/{{{','.join(args.evaluate_days)}}}/*.npz", str(args.split),
                str(args.policy), f"{args.frozen_dir}/protection-tree-int8.json",
                f"{args.frozen_dir}/report.json (threshold only)"],
        caveats=["Day labels come from file names, not message content.",
                 "No model, shift, threshold, kernel or bundle was refit.",
                 "Not a market policy; no latency claim for our hardware."])


def print_report(report):
    for label in ("test_seen", "test_held_out"):
        section = report[label]
        print(label)
        for name in ("keep_all", "tree_int8_cancel", "tree_int8_move", "oracle_cancel"):
            print(f"  {name:18s}", " ".join(
                f"{section[name][lat]['pessimistic']['value_per_order_mean']:8.1f}"
                for lat in sorted(section[name], key=int)))


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.evaluate_days:
        if args.evaluate_only:
            parser.error("--evaluate-days and --evaluate-only are exclusive")
        evaluate_days(args.derived, args.split, args.policy, args.frozen_dir, args.output_dir,
                      args.evaluate_days)
        write_evaluate_days_run_info(args, argv)
        return
    if args.evaluate_only:
        evaluate_saved(args.derived, args.split, args.policy, args.output_dir)
        return
    print_report(run(args.derived, args.split, args.policy, args.output_dir))


if __name__ == "__main__":
    main()

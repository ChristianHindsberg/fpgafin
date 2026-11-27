"""Fit, select, export, and evaluate the `itch-v1` models; write the curve.

Usage::

    python -m src.commands.itch_train data/itch/datasets \
        --split manifests/itch-split-v1.json --output-dir results/itch-models

Steps (the test day is read only in step 6):

1. feature shifts from training rows;
2. teacher (gradient boosting) and logistic baseline on training rows;
3. INT8 MLP and INT8 tree students distilled from the teacher;
4. validation metrics and one posting threshold per policy;
5. MLP and tree deployment bundles and resource counts;
6. sealed test evaluation: prediction metrics and the latency-to-value curve
   for every policy, on seen symbols and on held-out symbols.

With ``--value-teachers`` step 2 also fits two single-head research teachers on
the reference-cell realized value (``value_classifier``: value > 0;
``value_regressor``: the value itself). They get validation thresholds, curves
and ranking rows like every policy, and each test section gains
``ranking_differences``: per ranking fraction, their per-symbol-day value minus
the two-head teacher's with a paired bootstrap interval. The students still
distill the two-head teacher; nothing exported changes.

Gate A (docs/RESEARCH_CONTRACT.md) is read from ``report.json``: does a model policy beat
always-post under the pessimistic bound, and does its value decay with
latency?
"""

import argparse
import json
import subprocess
from pathlib import Path

import joblib
import numpy as np

from ..data.files import load_dataset, load_sets  # noqa: F401
from ..deployment.bundle import export_bundle
from ..deployment.mlp import int8_resource_estimate
from ..deployment.tree import export_tree_bundle, tree_resource_estimate
from ..research.contract_itch import REFERENCE_BOUND, contract, fit_shifts
from ..research.itch_dataset import realized_value_half
from ..research.itch_models import (
    RANKING_FRACTIONS,
    REFERENCE_LATENCY_NS,
    choose_threshold,
    curve,
    distill_mlp,
    distill_tree,
    fit_logistic,
    fit_teacher,
    fit_value_teacher,
    head_scales,
    integer_score,
    logistic_predict,
    mlp_heads,
    per_symbol_day_prediction,
    per_symbol_day_ranking,
    prediction_metrics,
    ranking_differences,
    real_score,
    split_arrays,
    teacher_predict,
    tree_heads,
    value_teacher_score,
)
from ..research.paired_tests import require_unchanged
from ..research.simulator_mode import simulator_record
from ._run_info import command_line, read_json, write_run_info

QUEUE_RULE_FEATURE = 7   # touch_imbalance_shares: near minus far touch size
VALUE_TEACHERS = {"value_classifier": "classifier", "value_regressor": "regressor"}


def _reference_value(datasets, reference_index):
    return np.concatenate([realized_value_half(d, reference_index, REFERENCE_BOUND)
                           for d in datasets])


def _ranking(datasets, scores, reference_index=None):
    """Value of posting only each model's top fraction by score.

    Compared with the same fraction posted at random (expected value equals
    the fraction times always-post), this separates ranking skill from
    abstention. Ties at the cut are all posted, so the realized fraction is
    reported. With ``reference_index`` each cell also stores the per-symbol-day
    value at that latency and the pessimistic reference bound, next to a random
    post at the same rate, as ``per_symbol_day`` (the paired-test input).
    """
    everything = curve(datasets, np.ones(len(next(iter(scores.values()))), dtype=bool))
    out = {"random_expectation_per_unit_fraction": {
        latency: {bound: cell[bound]["value_per_candidate_mean"] for bound in cell}
        for latency, cell in everything.items()}}
    for name, score in scores.items():
        rows = {}
        for fraction in RANKING_FRACTIONS:
            cut = np.quantile(score, 1 - fraction)
            mask = score >= cut
            values = curve(datasets, mask)
            rows[str(fraction)] = {
                "posted_fraction": float(mask.mean()),
                "value": {latency: {bound: cell[bound]["value_per_candidate_mean"]
                                    for bound in cell} for latency, cell in values.items()},
                "ci95": {latency: {bound: cell[bound]["value_per_candidate_ci95"]
                                   for bound in cell} for latency, cell in values.items()}}
            if reference_index is not None:
                rows[str(fraction)]["per_symbol_day"] = per_symbol_day_ranking(
                    datasets, mask, reference_index, REFERENCE_BOUND)
        out[name] = rows
    return out


def _scorer(teacher, logistic, mlp_artifact, tree_artifact, value_teachers=None):
    """Return ``scores(x)`` giving (policy scores, (fill, markout) predictions, int rebates).

    ``value_teachers`` (``{name: fit_value_teacher(...)}``) add policy scores only:
    they have no fill or markout head, so no prediction metrics.
    """
    value_teachers = value_teachers or {}

    def scores(x):
        fill_t, markout_t = teacher_predict(teacher, x)
        fill_l, markout_l = logistic_predict(logistic, x)
        mlp_out = mlp_heads(mlp_artifact, x)
        tree_out = tree_heads(tree_artifact, x)
        mlp_score, mlp_rebate = integer_score(mlp_out, head_scales(mlp_artifact))
        tree_score, tree_rebate = integer_score(tree_out, head_scales(tree_artifact))
        policy_scores = {"teacher": real_score(fill_t, markout_t),
                         "logistic": real_score(fill_l, markout_l),
                         "mlp_int8": mlp_score, "tree_int8": tree_score,
                         "queue_imbalance_rule": np.asarray(x[:, QUEUE_RULE_FEATURE],
                                                            np.int64)}
        for name, model in value_teachers.items():
            policy_scores[name] = value_teacher_score(model, x)
        return (policy_scores,
                {"teacher": (fill_t, markout_t), "logistic": (fill_l, markout_l),
                 "mlp_int8": (mlp_out[:, 0] * head_scales(mlp_artifact)[0],
                              mlp_out[:, 1] * head_scales(mlp_artifact)[1]),
                 "tree_int8": (tree_out[:, 0] * head_scales(tree_artifact)[0],
                               tree_out[:, 1] * head_scales(tree_artifact)[1])},
                {"mlp_int8": mlp_rebate, "tree_int8": tree_rebate})
    return scores


def _metrics(datasets, predictions, split):
    """Prediction metrics per model, plus the per-symbol-day Brier lists."""
    return {name: {**prediction_metrics(*prediction, split),
                   "per_symbol_day": per_symbol_day_prediction(datasets, *prediction, split)}
            for name, prediction in predictions.items()}


def _test_section(test_sets, symbols, scores, thresholds, shifts, reference_index,
                  with_masks=False):
    """One sealed-test report section (``test_seen`` or ``test_held_out``).

    ``with_masks`` also returns the posting masks and the policy scores.
    """
    test = split_arrays(test_sets, shifts)
    test_scores, test_predictions, _ = scores(test["x"])
    policies = {name: score > thresholds[name] for name, score in test_scores.items()}
    policies["always_post"] = np.ones(len(test["x"]), dtype=bool)
    policies["oracle_reference_cell"] = _reference_value(test_sets, reference_index) > 0
    ranking = _ranking(test_sets, test_scores, reference_index)
    section = {
        "rows": int(len(test["x"])),
        "symbols": symbols,
        "prediction_metrics": _metrics(test_sets, test_predictions, test),
        "posted_fraction": {name: float(mask.mean()) for name, mask in policies.items()},
        "curve": {name: curve(test_sets, mask) for name, mask in policies.items()},
        "agreement_mlp_vs_tree": float(np.mean(policies["mlp_int8"] == policies["tree_int8"])),
        "ranking": ranking,
    }
    value_models = [name for name in VALUE_TEACHERS if name in test_scores]
    if value_models:
        section["ranking_differences"] = ranking_differences(ranking, value_models)
    if with_masks:
        return section, policies, test_scores
    return section


def _git():
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], text=True))
    except (OSError, subprocess.CalledProcessError):
        commit, dirty = "0" * 40, True
    return commit, dirty


def _fit(train_sets, validation_sets, reference_index, *, teacher_iterations, value_teachers):
    """Steps 1-4: shifts, teacher, logistic, students, validation thresholds.

    Returns ``(fitted, models)``: the report fields in report order, and the
    fitted objects (``shifts``, ``teacher``, ..., ``scores``, raw ``thresholds``).
    """
    shifts = fit_shifts(np.concatenate([d["raw_features"] for d in train_sets]))
    train = split_arrays(train_sets, shifts)
    validation = split_arrays(validation_sets, shifts)
    teacher = fit_teacher(train, max_iter=teacher_iterations)
    logistic = fit_logistic(train)
    mlp_student, mlp_artifact = distill_mlp(teacher, train)
    tree_models, tree_artifact = distill_tree(teacher, train)
    value_models = {}
    if value_teachers:
        valued = {**train, "value": _reference_value(train_sets, reference_index)}
        value_models = {name: fit_value_teacher(valued, kind=kind, max_iter=teacher_iterations)
                        for name, kind in VALUE_TEACHERS.items()}

    scores = _scorer(teacher, logistic, mlp_artifact, tree_artifact, value_models)

    validation_scores, validation_predictions, rebates = scores(validation["x"])
    validation_value = _reference_value(validation_sets, reference_index)
    thresholds = {name: choose_threshold(score, validation_value)
                  for name, score in validation_scores.items()}
    thresholds["queue_imbalance_rule"] = 0   # fixed rule: post when near > far
    fitted = {
        "feature_shifts": list(shifts),
        "training_rows": int(len(train["x"])),
        "validation_rows": int(len(validation["x"])),
        "thresholds": {key: float(value) for key, value in thresholds.items()},
        "integer_rebate_q": rebates,
        "validation_metrics": _metrics(validation_sets, validation_predictions, validation),
        "resources": {"mlp_int8": int8_resource_estimate(mlp_artifact),
                      "tree_int8": tree_resource_estimate(tree_artifact)},
    }
    models = {"shifts": shifts, "teacher": teacher, "logistic": logistic,
              "mlp_student": mlp_student, "mlp_artifact": mlp_artifact,
              "tree_models": tree_models, "tree_artifact": tree_artifact,
              "value_models": value_models, "scores": scores, "thresholds": thresholds,
              "rebates": rebates}
    return fitted, models


def run(root, split_path, output_dir, *, teacher_iterations=200, value_teachers=False):
    split = read_json(Path(split_path))
    held_out = set(split["held_out_symbols"])
    seen = [symbol for symbol in split["universe"] if symbol not in held_out]
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    train_sets = load_sets(root, split["days"]["train"], seen)
    validation_sets = load_sets(root, split["days"]["validation"], seen)
    latencies = [int(value) for value in train_sets[0]["latencies_ns"]]
    reference_index = latencies.index(REFERENCE_LATENCY_NS)

    fitted, models = _fit(train_sets, validation_sets, reference_index,
                          teacher_iterations=teacher_iterations, value_teachers=value_teachers)
    report = {"contract": contract(), "split": split, **fitted}
    shifts, scores, thresholds = models["shifts"], models["scores"], models["thresholds"]
    teacher, logistic = models["teacher"], models["logistic"]
    mlp_student, mlp_artifact = models["mlp_student"], models["mlp_artifact"]
    tree_models, tree_artifact = models["tree_models"], models["tree_artifact"]
    value_models, rebates = models["value_models"], models["rebates"]

    # Exports happen before the test day is opened.
    commit, dirty = _git()
    provenance = {"model_version": "itch-v1-gate-a", "feature_schema_version": "itch-v1",
                  "dataset_version": "nasdaq-itch-2025-12-08..12",
                  "git_commit": commit, "git_dirty": dirty}
    (output / "mlp-int8.json").write_text(json.dumps(mlp_artifact) + "\n")
    (output / "tree-int8.json").write_text(json.dumps(tree_artifact) + "\n")
    (output / "policy.json").write_text(json.dumps({
        "feature_names": mlp_artifact["feature_names"], "feature_shifts": list(shifts),
        "thresholds": report["thresholds"], "integer_rebate_q": rebates}, indent=1) + "\n")
    for name, artifact, exporter in (("mlp", mlp_artifact, export_bundle),
                                     ("tree", tree_artifact, export_tree_bundle)):
        target = output / f"bundle-{name}"
        if not target.exists():
            exporter(artifact, target, provenance={**provenance, "candidate_id": name})
    saved = {"teacher": teacher, "logistic": logistic, "mlp_student": mlp_student,
             "tree_models": tree_models}
    if value_models:
        saved["value_teachers"] = value_models
    joblib.dump(saved, output / "models.joblib")

    # Sealed test evaluation.
    test_days = split["days"]["test"]
    for label, symbols in (("test_seen", seen), ("test_held_out", sorted(held_out))):
        report[label] = _test_section(load_sets(root, test_days, symbols), symbols, scores,
                                      thresholds, shifts, reference_index)
    (output / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    return report


def evaluate_saved(root, split_path, output_dir):
    """Re-evaluate the frozen models and add per-symbol-day values to ``report.json``.

    Loads ``models.joblib``, ``policy.json`` and the exported artifacts from
    ``output_dir``; nothing is refitted and no threshold is chosen again. Every
    pre-existing number is recomputed and must equal the stored one exactly,
    otherwise this raises and leaves ``report.json`` untouched.
    """
    split = read_json(Path(split_path))
    held_out = set(split["held_out_symbols"])
    seen = [symbol for symbol in split["universe"] if symbol not in held_out]
    output = Path(output_dir)
    report = read_json(output / "report.json")
    policy = read_json(output / "policy.json")
    saved = joblib.load(output / "models.joblib")
    mlp_artifact = read_json(output / "mlp-int8.json")
    tree_artifact = read_json(output / "tree-int8.json")
    shifts = policy["feature_shifts"]
    thresholds = report["thresholds"]
    scores = _scorer(saved["teacher"], saved["logistic"], mlp_artifact, tree_artifact,
                     saved.get("value_teachers"))
    validation_sets = load_sets(root, split["days"]["validation"], seen)
    latencies = [int(v) for v in validation_sets[0]["latencies_ns"]]
    reference_index = latencies.index(REFERENCE_LATENCY_NS)
    validation = split_arrays(validation_sets, shifts)
    fresh = {"validation_metrics": _metrics(validation_sets, scores(validation["x"])[1],
                                            validation)}
    for label, symbols in (("test_seen", seen), ("test_held_out", sorted(held_out))):
        fresh[label] = _test_section(load_sets(root, split["days"]["test"], symbols), symbols,
                                     scores, thresholds, shifts, reference_index)
    for key, value in fresh.items():
        require_unchanged(value, report[key], key)
    report.update(json.loads(json.dumps(fresh)))
    (output / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    return report


def evaluate_days(root, split_path, models_dir, days, output_path):
    """Gate A sections of the frozen models on extra sealed ``days``; nothing is refitted.

    Loads the saved models, shifts and thresholds from ``models_dir`` (read only; its
    ``report.json`` is not touched) and writes ``test_seen`` and ``test_held_out``
    sections, pooled over ``days`` and per day, to ``output_path``. A day that the
    split trains or validates on is refused. Symbols without a dataset are skipped.
    """
    split = read_json(Path(split_path))
    fitted = set(split["days"]["train"]) | set(split["days"]["validation"])
    if fitted & set(days):
        raise SystemExit(f"{sorted(fitted & set(days))} are fitted days of {split_path}")
    models = Path(models_dir)
    output = Path(output_path)
    if output.resolve() == (models / "report.json").resolve():
        raise SystemExit("the evaluation output may not overwrite the frozen report.json")
    held_out = set(split["held_out_symbols"])
    seen = [symbol for symbol in split["universe"] if symbol not in held_out]
    report = read_json(models / "report.json")
    policy = read_json(models / "policy.json")
    saved = joblib.load(models / "models.joblib")
    mlp_artifact = read_json(models / "mlp-int8.json")
    tree_artifact = read_json(models / "tree-int8.json")
    shifts, thresholds = policy["feature_shifts"], report["thresholds"]
    scores = _scorer(saved["teacher"], saved["logistic"], mlp_artifact, tree_artifact,
                     saved.get("value_teachers"))

    def sections(day_list):
        out = {}
        for label, symbols in (("test_seen", seen), ("test_held_out", sorted(held_out))):
            present = [s for s in symbols
                       if any((Path(root) / d / f"{s}.npz").exists() for d in day_list)]
            if not present:
                continue
            sets = load_sets(root, day_list, present)
            latencies = [int(v) for v in sets[0]["latencies_ns"]]
            out[label] = _test_section(sets, present, scores, thresholds, shifts,
                                       latencies.index(REFERENCE_LATENCY_NS))
        return out

    commit, dirty = _git()
    result = {"label": "evaluation only: frozen itch-v1 models, shifts and thresholds; "
                       "no refit and no threshold choice on these days",
              "models_dir": str(models), "split": str(split_path), "days": list(days),
              "git_commit": commit, "git_dirty": dirty,
              "pooled": sections(list(days)),
              "per_day": {day: sections([day]) for day in days} if len(days) > 1 else {}}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=1) + "\n")
    return result


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("datasets", type=Path,
                        help="directory of <day>/<symbol>.npz (itch-v1)")
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--teacher-iterations", type=int, default=200)
    parser.add_argument("--value-teachers", action="store_true",
                        help="also fit the direct net-value teachers (value_classifier, "
                             "value_regressor) and report ranking_differences")
    parser.add_argument("--evaluate-only", action="store_true",
                        help="load the saved models in --output-dir, do not refit")
    parser.add_argument("--days", nargs="+", metavar="DAY",
                        help="with --evaluate-only: evaluate the frozen models on these extra "
                             "sealed days into --evaluation-output (report.json untouched)")
    parser.add_argument("--evaluation-output", type=Path,
                        help="JSON written by --evaluate-only --days")
    return parser


def write_gate_a_run_info(args, argv):
    write_run_info(
        args.evaluation_output.parent, command=command_line("src.commands.itch_train", argv),
        simulator=simulator_record(), args=vars(args),
        name=f"gate-a-{'-'.join(args.days)}",
        title="Gate A metrics of the frozen itch-v1 models on extra sealed days",
        hypothesis="The frozen tree and MLP keep a positive Brier skill on test_seen and "
                   "test_held_out on a sealed day they were not fitted or tuned on.",
        how_to_analyse={
            "tables": {args.evaluation_output.name:
                       "pooled and per_day test_seen / test_held_out sections, same "
                       "layout as report.json of itch_train (prediction_metrics, curve, "
                       "ranking)"},
            "confirms_if": "1 - brier / brier_climatology > 0 for tree_int8 and mlp_int8 "
                           "in both sections",
            "refutes_if": "the Brier skill is not positive on the held-out symbols"},
        evidence_label="sealed-day evaluation on public sample data (research result, "
                       "not a policy); frozen models, no refit",
        inputs=[f"{args.datasets}/{{{','.join(args.days)}}}/*.npz", str(args.split),
                f"{args.output_dir}/{{models.joblib,policy.json,report.json,"
                "mlp-int8.json,tree-int8.json}"],
        caveats=["Day labels come from file names, confirmed only by closing prices.",
                 "No model, shift or threshold was refit.",
                 "Not a market policy; no latency claim for our hardware."])


def brier_skill_summary(result):
    return {label: {name: 1 - m["brier"] / m["brier_climatology"]
                    for name, m in section["prediction_metrics"].items()
                    if "brier" in m}
            for label, section in result["pooled"].items()}


def curve_summary(report):
    return {label: {name: {lat: cell["pessimistic"]["value_per_candidate_mean"]
                           for lat, cell in values.items()}
                    for name, values in report[label]["curve"].items()}
            for label in ("test_seen", "test_held_out")}


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.days:
        if not args.evaluate_only or args.evaluation_output is None:
            parser.error("--days needs --evaluate-only and --evaluation-output")
        result = evaluate_days(args.datasets, args.split, args.output_dir, args.days,
                               args.evaluation_output)
        write_gate_a_run_info(args, argv)
        print(json.dumps(brier_skill_summary(result), indent=1))
        return
    if args.evaluate_only:
        evaluate_saved(args.datasets, args.split, args.output_dir)
        return
    report = run(args.datasets, args.split, args.output_dir,
                 teacher_iterations=args.teacher_iterations,
                 value_teachers=args.value_teachers)
    print(json.dumps(curve_summary(report), indent=1))


if __name__ == "__main__":
    main()

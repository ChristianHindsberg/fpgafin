"""Must-complete parent framing: saving of posting then taking, against taking now.

Usage (two stages; the first is heavy, one process per symbol-day)::

    python -m src.commands.itch_must_complete day data/itch/derived \
        --split manifests/itch-split-v1.json --models results/itch-models \
        --symbol QBTS --output-dir results/itch-must-complete
    python -m src.commands.itch_must_complete report --split manifests/itch-split-v1.json \
        --models results/itch-models --output-dir results/itch-must-complete

``day`` replays one symbol-day of events (the sealed test day by default; every
universe symbol when ``--symbol`` is omitted), simulates every candidate on the
latency grid and both race bounds (``src/research/must_complete.py``), scores it
with the frozen models (teacher from ``models.joblib``, INT8 MLP and tree from
their artifacts, the helpers ``integer_score`` and ``posting_masks``), and
writes ``components/<day>/<symbol>.npz``. Each process holds one day's events
and the 7 x 2 grid of outcomes (3+ GB for the busiest symbols).

``report`` pools the components of the seen and held-out symbols and writes
``report.json``, ``saving.csv``, ``curve.png`` and ``run_info.json``: the saving
per candidate of always-post, never-post (zero), the oracle (post iff the saving
at the reference cell is positive) and each model's top 5/10/25% by score (and
its frozen Gate A threshold), with 95% bootstrap bands over symbol-days and the
Gate A value of the same orders side by side. Nothing is refitted; this does
not change the `itch-v1` labels.

T62 adds a model trained on the saving label (``src/research/must_complete_saving.py``)::

    python -m src.commands.itch_must_complete day data/itch/derived --day 2025-12-08 \
        --split manifests/itch-split-v1.json --symbol QBTS   # each train/validation day
    python -m src.commands.itch_must_complete train-saving --split manifests/itch-split-v1.json
    python -m src.commands.itch_must_complete report-saving --split manifests/itch-split-v1.json

``day`` also runs on train and validation days, for seen symbols only (a
held-out symbol there is an error). ``train-saving`` reads those components,
fits the saving teacher and its INT8 tree student on the train days, picks each
threshold on the validation day, and writes ``saving-policy.json``,
``saving-tree-int8.json``, ``saving-model.joblib`` and ``run_info.json`` under
``--saving-dir``. ``report-saving`` scores the sealed day's components and
writes ``report.json`` (with the pre-registered ``h1`` verdict), ``saving.csv``,
``curve.png`` and ``run_info.json`` there. Neither touches the must-complete report outputs.
"""

import argparse
import csv
import json
from pathlib import Path

import numpy as np

from ..data.files import load_events
from ..research.contract_itch import (
    ORDER_SHARES,
    REFERENCE_BOUND,
    REFERENCE_LATENCY_NS,
    contract,
    quantize_features,
)
from ..research.itch_models import (
    choose_threshold,
    head_scales,
    integer_score,
    mlp_heads,
    posting_masks,
    real_score,
    teacher_predict,
    tree_heads,
)
from ..research.must_complete import build_must_complete_day, symbol_day_cell, take_cost_half
from ..research.must_complete_saving import (
    SAVING_FRACTIONS,
    STUDENT,
    TEACHER,
    distill_saving_tree,
    fit_saving_teacher,
    gain_tests,
    h1_verdict,
    reference_cell,
    saving_policy_masks,
    saving_teacher_score,
    saving_tree_score,
    training_arrays,
)
from ..research.must_complete_saving import SCHEMA as SAVING_SCHEMA
from ..research.paired_tests import paired_bootstrap, paired_test
from ..research.simulator_mode import simulator_record
from ._run_info import command_line, read_json, write_csv, write_json, write_run_info

BOUNDS = ("optimistic", "pessimistic")
FRACTIONS = (0.05, 0.10, 0.25)
GROUPS = (("test_seen", "seen"), ("test_held_out", "held_out"))
COMPONENT_KEYS = ("latencies_ns", "side", "offset", "price", "decision_ns", "mid2_0", "far0",
                  "raw_features", "status", "filled", "rejected", "uncovered", "far_deadline",
                  "saving_half", "gate_a_value_half")
CSV_HEADER = ["group", "policy", "latency_ns", "bound", "symbol_days", "candidates",
              "uncovered", "posted_fraction", "saving_per_candidate_mean", "ci95_low",
              "ci95_high", "saving_per_share_mean", "gate_a_value_per_candidate_mean",
              "unit"]


# -------------------------------------------------------------------------- day

def load_models(models_dir):
    """Frozen scorers: INT8 artifacts, the shifts and thresholds, and the teacher if saved."""
    models = Path(models_dir)
    policy = read_json(models / "policy.json")
    out = {"shifts": policy["feature_shifts"], "thresholds": policy["thresholds"],
           "mlp_int8": read_json(models / "mlp-int8.json"),
           "tree_int8": read_json(models / "tree-int8.json"),
           "teacher": None}
    if (models / "models.joblib").exists():
        import joblib
        out["teacher"] = joblib.load(models / "models.joblib")["teacher"]
    return out


def model_scores(models, raw_features):
    """Posting scores per model (the Gate A policy scores, ``itch_train._scorer``)."""
    x = quantize_features(raw_features, models["shifts"])
    scores = {}
    if models["teacher"] is not None:
        scores["teacher"] = real_score(*teacher_predict(models["teacher"], x))
    for name, heads in (("mlp_int8", mlp_heads), ("tree_int8", tree_heads)):
        artifact = models[name]
        scores[name] = integer_score(heads(artifact, x), head_scales(artifact))[0]
    return scores


def day_symbols(split, day, requested=None):
    """Symbols the ``day`` stage may replay on ``day``.

    Test days (sealed and out-of-time) take every universe symbol. Train and
    validation days (T62, the saving model's fitting and threshold data) take
    the seen symbols only: held-out symbols are never used for fitting or
    thresholds (``manifests/itch-split-v1.json``), so asking for one is an error.
    """
    days = split["days"]
    test = set(days["test"]) | set(days.get("out_of_time_test", ()))
    fitting = set(days.get("train", ())) | set(days.get("validation", ()))
    if day in test:
        return list(requested or split["universe"])
    if day not in fitting:
        raise SystemExit(f"{day} is not a train, validation or test day of the split")
    held_out = set(split["held_out_symbols"])
    if requested:
        refused = sorted(set(requested) & held_out)
        if refused:
            raise SystemExit(f"held-out symbols {refused} are test-only; {day} is a fitting day")
        return list(requested)
    return [s for s in split["universe"] if s not in held_out]


def day_stage(args):
    split = read_json(args.split)
    day = args.day or split["days"]["test"][0]
    symbols = day_symbols(split, day, args.symbol)
    models = load_models(args.models)
    target = args.output_dir / "components" / day
    target.mkdir(parents=True, exist_ok=True)
    for symbol in symbols:
        path = args.derived / day / f"{symbol}.npz"
        if not path.exists():
            print(json.dumps({"missing": str(path)}), flush=True)
            continue
        data = build_must_complete_day(load_events(path), symbol=symbol, day=day)
        arrays = {key: data[key] for key in COMPONENT_KEYS}
        for name, score in model_scores(models, data["raw_features"]).items():
            arrays[f"score_{name}"] = np.asarray(score)
        np.savez_compressed(target / f"{symbol}.npz", symbol=np.asarray(symbol),
                            day=np.asarray(day), **arrays)
        print(json.dumps({"done": [day, symbol], "candidates": int(data["side"].size),
                          "uncovered": int(data["uncovered"].sum())}), flush=True)


# ----------------------------------------------------------------------- report

def load_component(path):
    with np.load(path) as data:
        out = {key: data[key] for key in data.files}
    out["symbol"], out["day"] = str(out["symbol"]), str(out["day"])
    return out


def reference_saving(components):
    """Pooled saving at the reference cell, in component order."""
    latencies = [int(v) for v in components[0]["latencies_ns"]]
    reference = latencies.index(REFERENCE_LATENCY_NS)
    return np.concatenate([c["saving_half"][:, reference, REFERENCE_BOUND]
                           for c in components])


def group_section(components, thresholds, *, resamples=10000):
    """Policies, cells and bands of one group of symbol-days (components in a fixed order)."""
    names = sorted(key[len("score_"):] for key in components[0] if key.startswith("score_"))
    scores = {name: np.concatenate([c[f"score_{name}"] for c in components]) for name in names}
    ref_saving = reference_saving(components)
    masks = posting_masks(scores, {name: thresholds[name] for name in names}, ref_saving,
                          fractions=FRACTIONS)
    masks["never_post"] = np.zeros(ref_saving.size, dtype=bool)
    return group_cells(components, masks, resamples=resamples)


def group_cells(components, masks, *, resamples=10000):
    """Saving of every posting mask in every cell, with bands, over one group."""
    latencies = [int(v) for v in components[0]["latencies_ns"]]
    ref_saving = reference_saving(components)
    keys = [[c["symbol"], c["day"]] for c in components]
    spans, start = [], 0
    for c in components:
        spans.append((start, start + c["side"].size))
        start += c["side"].size
    take = [take_cost_half(c["side"], c["mid2_0"], c["far0"]) for c in components]
    section = {"symbol_days": len(components), "keys": keys,
               "candidates": int(ref_saving.size),
               "take_cost_per_share_mean": float(np.mean([t.mean() for t in take])),
               "posted_fraction": {name: float(mask.mean()) for name, mask in masks.items()},
               "uncovered": {}, "rejected": {}, "saving": {}, "latency_effect": {}}
    for li, latency in enumerate(latencies):
        for bi, bound in enumerate(BOUNDS):
            section["uncovered"].setdefault(str(latency), {})[bound] = int(
                sum(c["uncovered"][:, li, bi].sum() for c in components))
            section["rejected"].setdefault(str(latency), {})[bound] = int(
                sum(c["rejected"][:, li, bi].sum() for c in components))
    for name, mask in masks.items():
        cells = {}
        for li, latency in enumerate(latencies):
            for bi, bound in enumerate(BOUNDS):
                saving, gate_a, filled = [], [], 0
                for c, (lo, hi) in zip(components, spans):
                    part = mask[lo:hi]
                    saving.append(symbol_day_cell(c["saving_half"][:, li, bi],
                                                  c["uncovered"][:, li, bi], part))
                    gate_a.append(float(c["gate_a_value_half"][:, li, bi][part].sum())
                                  / max(hi - lo, 1))
                    covered = ~c["uncovered"][:, li, bi]
                    filled += int(c["filled"][:, li, bi][part & covered].sum())
                band = paired_bootstrap(saving, resamples=resamples)
                cells.setdefault(str(latency), {})[bound] = {
                    "saving_per_candidate_mean": float(np.mean(saving)),
                    "ci95_low": band["ci95_low"], "ci95_high": band["ci95_high"],
                    "saving_per_share_mean": float(np.mean(saving)) / ORDER_SHARES,
                    "gate_a_value_per_candidate_mean": float(np.mean(gate_a)),
                    "posted": int(mask.sum()), "filled_shares": filled,
                    "per_symbol_day": {"keys": keys, "saving_per_candidate": saving,
                                       "gate_a_value_per_candidate": gate_a}}
        section["saving"][name] = cells
        fast, slow = str(latencies[0]), str(latencies[-1])
        effect = {}
        for bound in BOUNDS:
            effect[bound] = {}
            for framing, key in (("must_complete", "saving_per_candidate"),
                                 ("gate_a", "gate_a_value_per_candidate")):
                a = cells[fast][bound]["per_symbol_day"][key]
                b = cells[slow][bound]["per_symbol_day"][key]
                test = paired_test(a, b, resamples=resamples)
                effect[bound][framing] = {key_: test[key_] for key_ in (
                    "mean_diff", "ci95_low", "ci95_high", "p_sign_flip", "min_attainable_p",
                    "positive_pairs", "negative_pairs")}
        section["latency_effect"][name] = {"fast_ns": int(fast), "slow_ns": int(slow),
                                           "fast_minus_slow": effect}
    return section


def csv_table(report):
    rows = []
    for label, _ in GROUPS:
        section = report.get(label)
        if not section:
            continue
        for policy, cells in section["saving"].items():
            for latency, bounds in cells.items():
                for bound, cell in bounds.items():
                    rows.append([label, policy, int(latency), bound, section["symbol_days"],
                                 section["candidates"], section["uncovered"][latency][bound],
                                 section["posted_fraction"][policy],
                                 cell["saving_per_candidate_mean"], cell["ci95_low"],
                                 cell["ci95_high"], cell["saving_per_share_mean"],
                                 cell["gate_a_value_per_candidate_mean"],
                                 "half price(4) x shares per candidate"])
    return rows


def report_stage(args):
    split = read_json(args.split)
    day = args.day or split["days"]["test"][0]
    thresholds = read_json(args.models / "policy.json")[
        "thresholds"]
    held_out = set(split["held_out_symbols"])
    folder = args.output_dir / "components" / day
    report = {"schema": "itch-must-complete-report", "contract": contract(), "day": day,
              "split": str(args.split), "models": str(args.models),
              "units": "saving in half price(4) units x shares per covered candidate; "
                       "divide by 2 for price(4), by 20000 for dollars",
              "reference_cell": {"latency_ns": REFERENCE_LATENCY_NS,
                                 "bound": BOUNDS[REFERENCE_BOUND]},
              "fractions": list(FRACTIONS), "resamples": args.bootstrap}
    for label, group in GROUPS:
        symbols = sorted(s for s in split["universe"] if (s in held_out) == (group == "held_out"))
        paths = [folder / f"{s}.npz" for s in symbols if (folder / f"{s}.npz").exists()]
        missing = [s for s in symbols if not (folder / f"{s}.npz").exists()]
        if missing:
            print(json.dumps({"missing_components": [label, missing]}), flush=True)
        if not paths:
            continue
        report[label] = group_section([load_component(p) for p in paths], thresholds,
                                      resamples=args.bootstrap)
        report[label]["missing_symbols"] = missing
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "report.json").write_text(json.dumps(report, indent=1) + "\n",
                                                 encoding="utf-8")
    with (args.output_dir / "saving.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_HEADER)
        writer.writerows(csv_table(report))
    plot(report, args.output_dir / "curve.png")
    write_run_info(
        args.output_dir, command=command_line("src.commands.itch_must_complete", args.argv),
        simulator=simulator_record(), args=vars(args),
        name="itch-must-complete",
        title="Must-complete parent framing: saving of post-then-take against take-now",
        hypothesis=("When the parent order must be done, posting first saves the spread plus "
                    "fee and rebate on filled shares and pays the price drift on unfilled "
                    "ones; a model that ranks candidates by Gate A score posts where the "
                    "saving is larger, and the saving depends on latency less than the "
                    "Gate A value does."),
        how_to_analyse={
            "tables": {"saving.csv": "group, policy, latency, bound: saving per covered "
                                     "candidate with a 95% bootstrap band over symbol-days, "
                                     "and the Gate A value of the same posting decisions",
                       "report.json": "per-symbol-day lists, uncovered and rejected counts, "
                                      "latency_effect (fastest minus slowest latency, paired "
                                      "over symbol-days, both framings)"},
            "plots": ["curve.png: saving per candidate against latency, seen and held-out"],
            "confirms_if": "model top-fraction savings exceed always-post with bands apart, "
                           "and latency_effect is small relative to Gate A's",
            "refutes_if": "always-post matches or beats the model policies, or the saving "
                          "decays with latency as much as the Gate A value"},
        evidence_label="research-model-one-week; secondary analysis of frozen decisions, "
                       "not a policy and not a profitability claim",
        inputs=[f"{args.output_dir}/components/{day}/*.npz", str(args.split),
                f"{args.models}/{{policy,mlp-int8,tree-int8}}.json",
                f"{args.models}/models.joblib"],
        caveats=["The models were trained on the Gate A label, not on the saving; a model "
                 "trained on the saving is a later card.",
                 "Fees are the assumed contract values (TAKER_FEE, MAKER_REBATE), unconfirmed "
                 "for the sample dates.",
                 "Taking at the deadline assumes the far touch has room for 100 shares and no "
                 "market impact; our order never changes other participants' behavior.",
                 "Uncovered orders (deadline past the close, untradable book at the deadline, "
                 "or no arrival) are excluded and counted.",
                 "Latencies inside the 30 us race window are bracketed by the bounds, not "
                 "resolved.",
                 "Bands resample symbol-days; held-out n = 4 on the sealed day."])
    print(json.dumps({label: {name: report[label]["saving"][name][str(REFERENCE_LATENCY_NS)][
        "pessimistic"]["saving_per_candidate_mean"] for name in report[label]["saving"]}
        for label, _ in GROUPS if label in report}, indent=1))


# ------------------------------------------------------------- saving model (T62)

SAVING_HYPOTHESIS = (
    "H1 (pre-registered in docs/preregistrations/T62-must-complete-saving-model.md): a "
    "gradient-boosted model trained on the must-complete saving label at the reference cell "
    "(1 us, pessimistic) on train days 2025-12-08..10 (seen symbols), used as 'post iff "
    "predicted saving > 0', beats always-post on the sealed day 2025-12-12.")
SAVING_CONFIRMS = (
    "h1.status == 'confirmed': saving_teacher_zero minus always_post at 1 us pessimistic is "
    "positive with a 95% symbol-day bootstrap band above zero on seen symbols, positive on at "
    "least 3 of 4 held-out symbol-days, and saving_tree_int8_zero keeps at least 70% of the "
    "teacher's seen gain")
SAVING_REFUTES = ("h1.status == 'refuted': the seen-symbol mean difference saving_teacher_zero "
                  "minus always_post at 1 us pessimistic is <= 0")
SAVING_CAVEATS = [
    "Research model from one week of sample data; not a market policy and not a "
    "profitability claim.",
    "Fees are the assumed contract values (TAKER_FEE, MAKER_REBATE), unconfirmed for the "
    "sample dates.",
    "Taking at the deadline assumes the far touch has room for 100 shares and no market "
    "impact.",
    "Feature shifts are the frozen itch-v1 shifts (fitted on the same training days); the "
    "saving label is a secondary analysis and does not change the itch-v1 contract.",
    "Held-out n = 4 symbol-days: the smallest two-sided sign-flip p is 0.125.",
    "Latencies inside the 30 us race window are bracketed by the bounds, not resolved."]
SAVING_FILES = {"policy": "saving-policy.json", "tree": "saving-tree-int8.json",
                "model": "saving-model.joblib"}


def load_reference_part(path, shifts):
    """Quantized features, reference-cell saving and coverage of one component file."""
    with np.load(path) as data:
        latencies = [int(v) for v in data["latencies_ns"]]
        saving, covered = reference_cell(data["saving_half"], data["uncovered"],
                                         latencies.index(REFERENCE_LATENCY_NS), REFERENCE_BOUND)
        x = quantize_features(data["raw_features"], shifts)
    return {"x": x, "saving": saving, "covered": covered}


def fitting_parts(output_dir, days, symbols, shifts):
    """Every (day, seen symbol) component of the fitting days; all must exist."""
    keys = [[symbol, day] for day in days for symbol in symbols]
    paths = [output_dir / "components" / day / f"{symbol}.npz" for symbol, day in keys]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        raise SystemExit(json.dumps({"missing_components": missing}))
    return [load_reference_part(p, shifts) for p in paths], keys


def validation_summary(scores, thresholds, validation):
    """Pooled validation saving per covered candidate of each rule (threshold choice data)."""
    value = np.where(validation["covered"], validation["saving"], 0)
    covered = max(int(validation["covered"].sum()), 1)
    out = {"always_post": {"posted_fraction": 1.0,
                           "saving_per_covered_candidate": float(value.sum()) / covered}}
    for name, score in scores.items():
        for rule, mask in (("zero", score > 0), ("threshold", score > thresholds[name])):
            out[f"{name}_{rule}"] = {"posted_fraction": float(mask.mean()),
                                     "saving_per_covered_candidate":
                                         float(value[mask].sum()) / covered}
    return out


def saving_run_info(args, *, title, tables, plots, inputs):
    write_run_info(
        args.saving_dir, command=command_line("src.commands.itch_must_complete", args.argv),
        simulator=simulator_record(), args=vars(args),
        name="itch-must-complete-saving", title=title, hypothesis=SAVING_HYPOTHESIS,
        how_to_analyse={"tables": tables, "plots": plots, "confirms_if": SAVING_CONFIRMS,
                        "refutes_if": SAVING_REFUTES},
        evidence_label="research-model-one-week; secondary analysis next to the frozen "
                       "itch-v1 contract, not a policy and not a profitability claim",
        inputs=inputs, caveats=SAVING_CAVEATS)


def train_saving_stage(args):
    import joblib
    split = read_json(args.split)
    shifts = read_json(args.models / "policy.json")["feature_shifts"]
    held_out = set(split["held_out_symbols"])
    seen = [s for s in split["universe"] if s not in held_out]
    train_parts, train_keys = fitting_parts(args.output_dir, split["days"]["train"], seen,
                                            shifts)
    validation_parts, validation_keys = fitting_parts(
        args.output_dir, split["days"]["validation"], seen, shifts)
    train = training_arrays(train_parts)
    validation = training_arrays(validation_parts)
    del train_parts, validation_parts
    teacher = fit_saving_teacher(train, max_iter=args.teacher_iterations)
    student, artifact = distill_saving_tree(teacher, train)
    scores = {TEACHER: saving_teacher_score(teacher, validation["x"]),
              STUDENT: saving_tree_score(artifact, validation["x"])}
    value = np.where(validation["covered"], validation["saving"], 0)
    thresholds = {name: float(choose_threshold(score, value)) for name, score in scores.items()}
    policy = {"schema": SAVING_SCHEMA, "contract": contract(),
              "reference_cell": {"latency_ns": REFERENCE_LATENCY_NS,
                                 "bound": BOUNDS[REFERENCE_BOUND]},
              "label": "must_complete.saving_half at the reference cell, covered rows; "
                       "half price(4) units x shares per candidate",
              "feature_shifts": list(shifts), "thresholds": thresholds,
              "fractions": list(SAVING_FRACTIONS),
              "training_rows": int(train["covered"].sum()),
              "training_uncovered": int((~train["covered"]).sum()),
              "validation_rows": int(validation["covered"].sum()),
              "train_symbol_days": train_keys, "validation_symbol_days": validation_keys,
              "teacher_iterations": args.teacher_iterations,
              "student": {"output_scale": artifact["head"]["output_scale"],
                          "trees": len(artifact["head"]["trees"])},
              "validation": validation_summary(scores, thresholds, validation)}
    args.saving_dir.mkdir(parents=True, exist_ok=True)
    write_json(args.saving_dir / SAVING_FILES["policy"], policy)
    write_json(args.saving_dir / SAVING_FILES["tree"], artifact)
    joblib.dump({"teacher": teacher, "student_tree": student},
                args.saving_dir / SAVING_FILES["model"])
    saving_run_info(
        args, title="Must-complete saving model: fit on train days, threshold on validation",
        tables={SAVING_FILES["policy"]: "shifts, validation thresholds, row counts and the "
                                        "validation saving of each rule (not a test result)"},
        plots=[], inputs=[f"{args.output_dir}/components/<train and validation days>/*.npz",
                          str(args.split), f"{args.models}/policy.json"])
    print(json.dumps({"thresholds": thresholds, "validation": policy["validation"]}, indent=1))


def report_saving_stage(args):
    import joblib
    split = read_json(args.split)
    day = args.day or split["days"]["test"][0]
    policy = read_json(args.saving_dir / SAVING_FILES["policy"])
    artifact = read_json(args.saving_dir / SAVING_FILES["tree"])
    teacher = joblib.load(args.saving_dir / SAVING_FILES["model"])["teacher"]
    held_out = set(split["held_out_symbols"])
    folder = args.output_dir / "components" / day
    report = {"schema": "itch-must-complete-saving-report", "contract": contract(), "day": day,
              "split": str(args.split), "saving_dir": str(args.saving_dir),
              "units": "saving in half price(4) units x shares per covered candidate; "
                       "divide by 2 for price(4), by 20000 for dollars",
              "reference_cell": policy["reference_cell"], "thresholds": policy["thresholds"],
              "fractions": policy["fractions"], "resamples": args.bootstrap}
    reference = {}
    for label, group in GROUPS:
        symbols = sorted(s for s in split["universe"] if (s in held_out) == (group == "held_out"))
        missing = [s for s in symbols if not (folder / f"{s}.npz").exists()]
        if missing:
            print(json.dumps({"missing_components": [label, missing]}), flush=True)
        components = [load_component(folder / f"{s}.npz") for s in symbols if s not in missing]
        if not components:
            continue
        x = np.concatenate([quantize_features(c["raw_features"], policy["feature_shifts"])
                            for c in components])
        scores = {TEACHER: saving_teacher_score(teacher, x),
                  STUDENT: saving_tree_score(artifact, x)}
        masks = saving_policy_masks(scores, policy["thresholds"], reference_saving(components),
                                    fractions=policy["fractions"])
        section = group_cells(components, masks, resamples=args.bootstrap)
        section["missing_symbols"] = missing
        reference[group] = {
            name: cells[str(REFERENCE_LATENCY_NS)][BOUNDS[REFERENCE_BOUND]]["per_symbol_day"][
                "saving_per_candidate"] for name, cells in section["saving"].items()}
        section["gain_vs_always_post"] = gain_tests(
            reference[group], [name for name in masks if name != "always_post"],
            resamples=args.bootstrap)
        report[label] = section
    if "seen" not in reference:
        raise SystemExit(f"no seen-symbol components under {folder}")
    report["h1"] = h1_verdict(reference["seen"], reference.get("held_out", {}),
                              resamples=args.bootstrap)
    write_json(args.saving_dir / "report.json", report)
    write_csv(args.saving_dir / "saving.csv", CSV_HEADER, csv_table(report))
    plot(report, args.saving_dir / "curve.png", suffix="_zero")
    saving_run_info(
        args, title="Must-complete saving model against always-post on the sealed day",
        tables={"report.json": "h1 (pre-registered verdict and criteria), per group the "
                               "saving of every policy in every cell with bands, "
                               "gain_vs_always_post (paired tests at 1 us pessimistic)",
                "saving.csv": "group, policy, latency, bound: saving per covered candidate "
                              "with a 95% bootstrap band over symbol-days"},
        plots=["curve.png: saving per candidate against latency (always-post, oracle, "
               "the zero rules)"],
        inputs=[f"{args.output_dir}/components/{day}/*.npz", str(args.split),
                f"{args.saving_dir}/{{{SAVING_FILES['policy']},{SAVING_FILES['tree']},"
                f"{SAVING_FILES['model']}}}"])
    print(json.dumps({"h1": report["h1"]["status"], "criteria": report["h1"]["criteria"]},
                     indent=1))


def plot(report, path, *, suffix="_top10"):
    """Saving against latency for always-post, the oracle and every ``*<suffix>`` policy."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    labels = [label for label, _ in GROUPS if label in report]
    if not labels:
        return
    figure, axes = plt.subplots(1, len(labels), figsize=(5.5 * len(labels), 4.2), squeeze=False)
    for axis, label in zip(axes[0], labels):
        saving = report[label]["saving"]
        latencies = sorted(int(key) for key in saving["always_post"])
        names = ["always_post", "oracle"] + [n for n in saving if n.endswith(suffix)]
        for name in names:
            for bound, alpha in (("pessimistic", 1.0), ("optimistic", 0.35)):
                axis.plot(latencies, [saving[name][str(lat)][bound]["saving_per_candidate_mean"]
                                      for lat in latencies], "-" if name != "always_post" else ":",
                          alpha=alpha, label=f"{name} ({bound})" if bound == "pessimistic"
                          else None)
        axis.axhline(0, color="#555555", linewidth=0.8)
        axis.axvspan(latencies[0], 30_000, color="#999999", alpha=0.15)
        axis.set_xscale("log")
        axis.set_title(f"Must-complete saving, {label}")
        axis.set_xlabel("decision + order latency (ns)")
        axis.set_ylabel("saving per candidate (half price(4) x shares)")
    axes[0][0].legend(fontsize=7)
    figure.tight_layout()
    figure.savefig(path, dpi=150)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="stage", required=True)
    day = sub.add_parser("day", help="one process per symbol-day (heavy)")
    day.add_argument("derived", type=Path, help="directory of <day>/<symbol>.npz events")
    day.add_argument("--symbol", action="append", help="repeatable; default every symbol")
    rep = sub.add_parser("report", help="pool the components (light)")
    train = sub.add_parser("train-saving", help="T62: fit the saving model on train days, "
                                                "threshold on validation (light)")
    train.add_argument("--teacher-iterations", type=int, default=200)
    rep_saving = sub.add_parser("report-saving", help="T62: saving model against always-post "
                                                      "on the sealed day (light)")
    for p in (rep, rep_saving):
        p.add_argument("--bootstrap", type=int, default=10000)
    for p in (train, rep_saving):
        p.add_argument("--saving-dir", type=Path,
                       default=Path("results/itch-must-complete-saving"),
                       help="saving model and its report")
    for p in (day, rep, train, rep_saving):
        p.add_argument("--split", type=Path, required=True)
        p.add_argument("--models", type=Path, default=Path("results/itch-models"),
                       help="frozen itch-v1 models (scores; the saving model reuses the shifts)")
        p.add_argument("--day", help="default: the split's sealed test day")
        p.add_argument("--output-dir", type=Path, default=Path("results/itch-must-complete"),
                       help="holds components/<day>/<symbol>.npz")
    args = parser.parse_args(argv)
    args.argv = argv
    {"day": day_stage, "report": report_stage, "train-saving": train_saving_stage,
     "report-saving": report_saving_stage}[args.stage](args)


if __name__ == "__main__":
    main()

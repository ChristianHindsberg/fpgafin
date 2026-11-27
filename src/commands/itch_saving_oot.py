"""T66: the frozen T65 saving model, scored out of time.

Usage::

    python -m src.commands.itch_saving_oot models \
        --source results/t65-saving-fidelity/models --output-dir results/t66-saving-oot
    python -m src.commands.itch_saving_fidelity day data/itch/derived --day 2026-05-15 \
        --symbol TQQQ --split manifests/itch-split-v1.json --output-dir results/t66-saving-oot
    python -m src.commands.itch_saving_oot report --split manifests/itch-split-v1.json \
        --output-dir results/t66-saving-oot

``models`` copies the frozen T65 fits (``f2f4__contract`` and
``f2f4__cap10_rebate8``) into ``models/<fit>/`` and records each file's
SHA-256 in ``models/hashes.json``. The components come from T65's ``day``
stage, one per symbol-day, in ``components/<day>/<symbol>.npz``.

``report`` scores the frozen fits under their own scenario on every component
of the out-of-time days. Nothing is refitted and no threshold is re-chosen. It
writes:
- ``report.json``, with the pooled gain over always-post, the day-clustered
  inference and the pre-registered verdict;
- ``gains.csv``, one row per symbol-day, fit and policy;
- ``curve.csv``, the latency curve;
- ``run_info.json``.
"""

import argparse
import json
import shutil
from pathlib import Path

import numpy as np

from ..research.contract_itch import REFERENCE_BOUND, REFERENCE_LATENCY_NS, contract
from ..research.day_stats import SEED, pooled_gain, summary
from ..research.must_complete import symbol_day_cell
from ..research.must_complete_saving import STUDENT, TEACHER, gain_decomposition
from ..research.preregistration import mark_exploratory, registered_card
from ..research.saving_oot import (
    MIN_POSITIVE_SHARE,
    PERIODS,
    STATUSES,
    period_of,
    retention,
    symbol_status,
    verdict,
)
from ..research.simulator_mode import saving_variant_record
from . import itch_saving_fidelity as fid
from ._run_info import command_line, file_sha256, read_json, write_csv, write_json, write_run_info

SCHEMA = "itch-saving-oot-v1"
# Pre-registered (docs/preregistrations/T66-saving-model-out-of-time.md).
DAYS = ("2026-05-15", "2026-05-18", "2026-06-12", "2019-03-27", "2019-07-30", "2021-08-13")
PRIMARY_FIT = ("f2f4", "contract")
FITS = (PRIMARY_FIT, ("f2f4", "cap10_rebate8"))
PRIMARY_POLICY = f"{TEACHER}_zero"
MODEL_FILES = ("saving-policy.json", "saving-tree-int8.json", "saving-model.joblib")
# The frozen T65 fits as T66 recorded them (results/t66-saving-oot/models/hashes.json).
# T66, T68, T70 and T72 all score these files; check_hashes refuses any other copy.
FROZEN_T65_SHA256 = {
    "f2f4__contract/saving-policy.json":
        "484f83a5d2def2048d79cf7fc3751ff56909eaced49ae8b87c1717a9838e2803",
    "f2f4__contract/saving-tree-int8.json":
        "e884d29ac47044ff36cdce86416ff91eebff8a636667af23c40fd752f7f84ff6",
    "f2f4__contract/saving-model.joblib":
        "a1d442775ac7b73bb6d138b8ebb67ed2f06a3c051428c9832e99f0f5b2b9f398",
    "f2f4__cap10_rebate8/saving-policy.json":
        "563631a2aacc56361de89117b9234ca54d6a3fb31ce1f87a3223ac814ba2f55a",
    "f2f4__cap10_rebate8/saving-tree-int8.json":
        "ba7deadf60f794555fe2e869bceee6743f5ca4b11a25c56631c3cf2b424a5889",
    "f2f4__cap10_rebate8/saving-model.joblib":
        "892a38d4b40d22fa031163c1cbb3f72617abf55149777e7cb87fa024e30dc8d0",
}
GAINS_HEADER = ["day", "period", "symbol", "status", "fit", "policy", "covered", "post_rate",
                "saving", "always_post", "gain", "avoided_loss", "forgone_saving"]
CURVE_HEADER = ["group", "fit", "policy", "latency_ns", "bound", "symbol_days", "always_post",
                "saving", "gain"]
UNIT = "half price(4) units x shares per covered candidate"


# ----------------------------------------------------------------------- models

def models_stage(args):
    hashes = {}
    for variant, regime in FITS:
        name = fid.fit_name(variant, regime)
        target = args.output_dir / "models" / name
        target.mkdir(parents=True, exist_ok=True)
        for file in MODEL_FILES:
            source = args.source / name / file
            shutil.copyfile(source, target / file)
            digest = file_sha256(target / file)
            if digest != file_sha256(source):
                raise SystemExit(json.dumps({"copy_mismatch": str(source)}))
            hashes[f"{name}/{file}"] = digest
    record = {"source": str(args.source), "sha256": hashes}
    write_json(args.output_dir / "models" / "hashes.json", record)
    print(json.dumps(record, indent=1))


def check_hashes(models_dir, *, frozen=True):
    """The recorded hashes, after checking the files match them.

    With ``frozen`` (the default, T66-T74) the files must also be the frozen T65
    fits. ``frozen=False`` is for a model fitted by a later card (T75), whose
    report then records that it is not the frozen fit.
    """
    record = read_json(models_dir / "hashes.json")
    for key, digest in record["sha256"].items():
        if file_sha256(models_dir / key) != digest:
            raise SystemExit(json.dumps({"hash_mismatch": key}))
    for key, digest in (FROZEN_T65_SHA256 if frozen else {}).items():
        if record["sha256"].get(key) != digest:
            raise SystemExit(json.dumps({"not_the_frozen_t65_fit": key}))
    return record


# ----------------------------------------------------------------------- report

def score_day(components, masks, variant, regime):
    """Per symbol-day: cell values (L, 2) of always-post and each policy, and the breakdown."""
    out = []
    for i, c in enumerate(components):
        saving, covered = fid.scenario_cells(c, variant, regime, {})
        latencies = range(saving.shape[1])

        def cells(mask, saving=saving, covered=covered):
            return np.array([[symbol_day_cell(saving[:, li, b], ~covered[:, li, b], mask)
                              for b in (0, 1)] for li in latencies])

        always = cells(np.ones(saving.shape[0], dtype=bool))
        li = fid.reference_index(c["latencies_ns"])
        ref_saving = saving[:, li, REFERENCE_BOUND]
        ref_covered = covered[:, li, REFERENCE_BOUND]
        row = {"symbol": c["symbol"], "covered": int(ref_covered.sum()),
               "always_post": always, "policies": {}}
        for policy, policy_masks in masks.items():
            mask = policy_masks[i]
            row["policies"][policy] = {"cells": cells(mask),
                                       "breakdown": gain_decomposition(ref_saving, ref_covered,
                                                                       mask)}
        out.append(row)
    return out


def curve_rows(group, fit, records, latencies):
    rows = []
    if not records:
        return rows
    always = np.mean([r["always_post"] for r in records], axis=0)
    for policy in records[0]["policies"]:
        values = np.mean([r["policies"][policy]["cells"] for r in records], axis=0)
        for li, latency in enumerate(latencies):
            for b, bound in enumerate(fid.BOUNDS):
                rows.append([group, fit, policy, latency, bound, len(records),
                             float(always[li, b]), float(values[li, b]),
                             float(values[li, b] - always[li, b])])
    return rows


def ref_gain(record, policy, li):
    cell = (li, REFERENCE_BOUND)
    return float(record["policies"][policy]["cells"][cell] - record["always_post"][cell])


def group_result(records, policies, li, resamples):
    """Pooled day-clustered gain, post rate and breakdown per policy for a set of records."""
    out = {}
    for policy in policies:
        by_day = {}
        for r in records:
            by_day.setdefault(r["day"], []).append(ref_gain(r, policy, li))
        parts = [r["policies"][policy]["breakdown"] for r in records]
        out[policy] = {"gain": pooled_gain(by_day, resamples=resamples),
                       "breakdown": {key: float(np.mean([p[key] for p in parts]))
                                     for key in parts[0]} if parts else {},
                       "saving_mean": float(np.mean([r["policies"][policy]["cells"][
                           li, REFERENCE_BOUND] for r in records])) if records else None}
    out["always_post_mean"] = (float(np.mean([r["always_post"][li, REFERENCE_BOUND]
                                              for r in records])) if records else None)
    return out


def load_components(output_dir, days):
    """``({day: covered components}, [[day, excluded symbol]])``; a day without
    components stops the run."""
    components_by_day, excluded = {}, []
    for day in days:
        folder = output_dir / "components" / day
        if not fid.component_symbols(folder):
            raise SystemExit(json.dumps({"no_components": str(folder)}))
        components_by_day[day], dropped = fid.load_covered_day(folder)
        excluded.extend([day, symbol] for symbol in dropped)
    return components_by_day, excluded


def score_fit(model, variant, regime, components_by_day, split, latencies, resamples):
    """One fit's scored records, grouped results, gains rows and curve rows."""
    name = fid.fit_name(variant, regime)
    li = latencies.index(REFERENCE_LATENCY_NS)
    records, gains_rows, curve = [], [], []
    for day, components in components_by_day.items():
        if not components:
            continue
        for r in score_day(components, fid.model_masks(model, components), variant, regime):
            r.update(day=day, period=period_of(day), status=symbol_status(r["symbol"], split))
            records.append(r)
            for policy, p in r["policies"].items():
                b = p["breakdown"]
                gains_rows.append([day, r["period"], r["symbol"], r["status"], name, policy,
                                   r["covered"], b["post_rate"],
                                   float(p["cells"][li, REFERENCE_BOUND]),
                                   float(r["always_post"][li, REFERENCE_BOUND]),
                                   ref_gain(r, policy, li), b["avoided_loss"],
                                   b["forgone_saving"]])
    groups = {"all": records,
              **{period: [r for r in records if r["period"] == period] for period in PERIODS}}
    fit_out = {}
    for group, rs in groups.items():
        fit_out[group] = group_result(rs, list(fid.POLICIES), li, resamples)
        curve.extend(curve_rows(group, name, rs, latencies))
        t, s = (fit_out[group][f"{key}_zero"]["gain"].get("mean") for key in (TEACHER, STUDENT))
        fit_out[group]["tree_retention"] = (retention(s, t) if t is not None else None)
    fit_out["by_status"] = {
        period: {status: summary([ref_gain(r, PRIMARY_POLICY, li) for r in records
                                  if r["period"] == period and r["status"] == status],
                                 resamples=resamples)
                 for status in STATUSES}
        for period in PERIODS}
    return records, fit_out, gains_rows, curve


def write_t66_run_info(args, record):
    """T66's run_info.json: hypothesis, how to analyse, evidence label and caveats."""
    info = write_run_info(
        args.output_dir, command=command_line("src.commands.itch_saving_oot", args.argv),
        # One record per scored fit (variant, fee regime).
        simulator={fid.fit_name(v, r): saving_variant_record(v, fee_regime=r)
                   for v, r in FITS},
        args=vars(args),
        name="t66-saving-oot", title="Frozen T65 saving model out of time",
        hypothesis=("T66 (pre-registered in "
                    "docs/preregistrations/T66-saving-model-out-of-time.md): "
                    "the frozen f2f4__contract teacher zero rule beats always-post at 1 us "
                    "pessimistic under F2+F4 at contract fees, pooled over the out-of-time "
                    "symbol-days of 2026-05-15, 05-18, 06-12, 2019-03-27, 2019-07-30 and "
                    "2021-08-13."),
        how_to_analyse={
            "tables": {"report.json": "verdict; fits/<fit>/<all|2026|2019-2021>/<policy>: "
                                      "pooled gain with day-clustered bootstrap, symbol-day "
                                      "sign-flip p, t interval over day means, breakdown; "
                                      "fits/<fit>/by_status; symbols (status per symbol-day)",
                       "gains.csv": "one row per symbol-day, fit and policy at the reference "
                                    "cell",
                       "curve.csv": "pooled always-post, rule saving and gain per latency and "
                                    "bound"},
            "plots": [],
            "confirms_if": "verdict.status == 'confirmed': day-clustered 95% interval of the "
                           "pooled gain above zero and gain > 0 on >= 70% of symbol-days",
            "refutes_if": "verdict.status == 'refuted': pooled mean gain <= 0"},
        evidence_label="research-model-one-week evaluated frozen out of time; secondary "
                       "analysis next to the frozen itch-v1 contract, not a policy and not a "
                       "profitability claim",
        inputs=[f"{args.output_dir}/components/*/*.npz", str(args.split),
                f"{args.output_dir}/models/*"],
        caveats=["The depth walk ignores hidden liquidity and market impact (T64).",
                 "F2 still credits fills from worse-price executions on one venue (T64).",
                 "2019-2021 symbols are mostly new (not in the v1 universe); the feature "
                 "shifts are the frozen v1 shifts.",
                 "2019-01-30, 2020-01-30 and 2021-07-13 are not used: their event files are "
                 "no longer on the lab.",
                 "Six days: the day-clustered bootstrap has few clusters."])
    info["models"] = record
    write_json(args.output_dir / "run_info.json", info)


def report_stage(args):
    split = read_json(args.split)
    record = check_hashes(args.output_dir / "models")
    days = args.day or list(DAYS)
    card = registered_card(days, {"T66": DAYS})
    components_by_day, excluded = load_components(args.output_dir, days)
    latencies = [int(v) for v in next(iter(components_by_day.values()))[0]["latencies_ns"]]
    report = {"schema": SCHEMA, "contract": contract(), "days": days,
              "periods": {day: period_of(day) for day in days},
              "reference_cell": {"latency_ns": REFERENCE_LATENCY_NS,
                                 "bound": fid.BOUNDS[REFERENCE_BOUND]},
              "units": UNIT, "primary": {"fit": fid.fit_name(*PRIMARY_FIT),
                                         "policy": PRIMARY_POLICY,
                                         "min_positive_share": MIN_POSITIVE_SHARE},
              "models": record, "excluded_symbol_days": excluded,
              "scored_symbols": {d: sorted(c["symbol"] for c in cs)
                                 for d, cs in components_by_day.items()},
              "resamples": args.bootstrap, "seed": SEED, "symbols": {}, "fits": {}}
    gains_rows, curve = [], []
    for variant, regime in FITS:
        name = fid.fit_name(variant, regime)
        model = fid.load_model(args.output_dir / "models" / name)
        records, report["fits"][name], rows, fit_curve = score_fit(
            model, variant, regime, components_by_day, split, latencies, args.bootstrap)
        for r in records:
            report["symbols"].setdefault(r["day"], {})[r["symbol"]] = r["status"]
        gains_rows.extend(rows)
        curve.extend(fit_curve)
    primary = report["fits"][fid.fit_name(*PRIMARY_FIT)]["all"][PRIMARY_POLICY]["gain"]
    report["preregistration"] = card
    report["verdict"] = verdict(primary) if card else mark_exploratory(verdict(primary))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    write_json(args.output_dir / "report.json", report)
    write_csv(args.output_dir / "gains.csv", GAINS_HEADER, gains_rows)
    write_csv(args.output_dir / "curve.csv", CURVE_HEADER, curve)
    write_t66_run_info(args, record)
    print(json.dumps({"verdict": report["verdict"], "primary": {
        k: primary.get(k) for k in ("n", "days", "mean", "day_ci95_low", "day_ci95_high",
                                    "positive_share", "p_sign_flip")}}, indent=1))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="stage", required=True)
    models = sub.add_parser("models", help="copy the frozen T65 fits and record hashes")
    models.add_argument("--source", type=Path, required=True, help="T65 models directory")
    rep = sub.add_parser("report", help="score the frozen fits out of time (light)")
    rep.add_argument("--split", type=Path, required=True)
    rep.add_argument("--day", action="append", help="repeatable; default the T66 days")
    rep.add_argument("--bootstrap", type=int, default=10000)
    for p in (models, rep):
        p.add_argument("--output-dir", type=Path, default=Path("results/t66-saving-oot"))
    args = parser.parse_args(argv)
    args.argv = argv
    {"models": models_stage, "report": report_stage}[args.stage](args)


if __name__ == "__main__":
    main()

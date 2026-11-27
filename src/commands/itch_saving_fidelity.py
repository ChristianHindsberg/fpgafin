"""T65: does the must-complete saving model survive simulator fidelity, fees and a second day?

Usage (the first stage is heavy, one process per symbol-day)::

    python -m src.commands.itch_saving_fidelity day data/itch/derived --day 2025-12-08 \
        --split manifests/itch-split-v1.json --symbol QBTS --output-dir results/t65-saving-fidelity
    python -m src.commands.itch_saving_fidelity train --split manifests/itch-split-v1.json \
        --tapes results/t64-fidelity/tapes.json --output-dir results/t65-saving-fidelity
    python -m src.commands.itch_saving_fidelity report --split manifests/itch-split-v1.json \
        --tapes results/t64-fidelity/tapes.json --frozen results/itch-must-complete-saving \
        --day 2025-12-12 --day 2025-11-28 --output-dir results/t65-saving-fidelity

``day`` replays one symbol-day with T64's ``build_fidelity_day`` (the frozen
simulator and ``sweep_cap``, touch-priced and depth-walked takes) and writes
``components/<day>/<symbol>.npz``. Train and validation days take the seen
symbols only; a sealed day, or a day outside the split (2025-11-28), takes
every universe symbol.

``train`` fits one saving teacher and INT8 tree per (variant, fee regime):
``baseline`` at contract fees (the T62 label, a reproduction check) and
``f2f4`` (``sweep_cap`` fills and walked takes, T64's ``all`` minus the
protection fix) at every T64 fee regime, since the fees change the label. The
thresholds come from the validation day. Models go to ``models/<fit>/``.

``report`` evaluates every fit under its own scenario, and the frozen T62
model under every scenario, on each sealed day, seen and held-out symbols
apart. It writes ``report.json`` (with the pre-registered ``predictions``),
``gains.csv`` and ``run_info.json``.
"""

import argparse
import json
from pathlib import Path

import numpy as np

from ..data.files import load_events
from ..data.l3_book import replay_book
from ..replay.book_depth import Route
from ..research.contract_itch import (
    BOOK_CONFIG,
    REFERENCE_BOUND,
    REFERENCE_LATENCY_NS,
    contract,
    quantize_features,
)
from ..research.itch_models import choose_threshold
from ..research.must_complete import symbol_day_cell
from ..research.must_complete_saving import (
    STUDENT,
    TEACHER,
    distill_saving_tree,
    fit_saving_teacher,
    gain_check,
    gain_decomposition,
    regime_saving,
    saving_teacher_score,
    saving_tree_score,
    training_arrays,
)
from ..research.paired_tests import paired_test, t_interval
from ..research.sim_fidelity import FEE_REGIMES, build_fidelity_day, regime_fees
from ..research.simulator_mode import saving_variant_record
from ._run_info import command_line, read_json, write_csv, write_json, write_run_info
from .itch_must_complete import day_symbols

SCHEMA = "itch-must-complete-saving-fidelity-v1"
BOUNDS = ("optimistic", "pessimistic")
# variant -> (saving key, filled key) of a build_fidelity_day component.
VARIANTS = {"baseline": ("saving_base", "filled_base"),
            "f2f4": ("saving_walk_sweep", "filled_sweep")}
COMPONENT_KEYS = ("latencies_ns", "side", "raw_features", "uncovered", "rejected",
                  "saving_base", "saving_walk_base", "saving_sweep", "saving_walk_sweep",
                  "filled_base", "filled_sweep")
REGIMES = {regime[0]: regime for regime in FEE_REGIMES}
FITS = (("baseline", "contract"),) + tuple(("f2f4", name) for name in REGIMES)
FROZEN = "t62_frozen"
# Pre-registered (docs/preregistrations/T65-saving-model-fidelity.md).
PREDICTION_SCENARIOS = (("f2f4", "contract"), ("f2f4", "cap10_rebate8"))
PRIMARY_DAY = "2025-12-12"
# T65's predictions cover both sealed days (docs/preregistrations/T65-saving-model-fidelity.md).
PREDICTION_DAYS = (PRIMARY_DAY, "2025-11-28")
POLICIES = (f"{TEACHER}_zero", f"{TEACHER}_threshold", f"{STUDENT}_zero",
            f"{STUDENT}_threshold")
CSV_HEADER = ["day", "group", "model", "scenario", "policy", "symbol_days", "post_rate",
              "saving_mean", "always_post_mean", "gain_mean", "gain_t_low", "gain_t_high",
              "gain_boot_low", "gain_boot_high", "positive", "negative", "p_sign_flip",
              "avoided_loss", "forgone_saving", "posted_saving", "unit"]


def fit_name(variant, regime):
    return f"{variant}__{regime}"


def symbols_for(split, day, requested=None):
    """Seen symbols on fitting days (``day_symbols``); every symbol on any other day."""
    days = split["days"]
    known = set().union(*(set(days.get(key, ())) for key in
                          ("train", "validation", "test", "out_of_time_test")))
    if day in known:
        return day_symbols(split, day, requested)
    return list(requested or split["universe"])


def load_tapes(path):
    """``{symbol: tape}`` from T64's ``tapes.json``, or ``{}`` when no path is given.

    A path that is given but missing stops the run: silently dropping the
    tape-default fit would change which fits are scored.
    """
    if path is None:
        return {}
    if not Path(path).exists():
        raise SystemExit(json.dumps({"tapes_not_found": str(path)}))
    return {s: v["tape"] for s, v in read_json(path)["symbols"].items()}


def scenario_fees(regime, symbol, tapes):
    """(taker2, rebate2) of a regime for one symbol; None if its tape is unknown."""
    try:
        return regime_fees(REGIMES[regime], tapes.get(symbol))
    except ValueError:
        return None


def available_fits(tapes, symbols):
    """Fits whose fees are known for every symbol (the tape default needs every tape)."""
    return [(v, r) for v, r in FITS
            if all(scenario_fees(r, s, tapes) is not None for s in symbols)]


# -------------------------------------------------------------------------- day

def day_stage(args):
    split = read_json(args.split)
    target = args.output_dir / "components" / args.day
    target.mkdir(parents=True, exist_ok=True)
    for symbol in symbols_for(split, args.day, args.symbol):
        path = args.derived / args.day / f"{symbol}.npz"
        if not path.exists():
            print(json.dumps({"missing": str(path)}), flush=True)
            continue
        data = build_fidelity_day(load_events(path), symbol=symbol, day=args.day)
        arrays = {key: data[key] for key in COMPONENT_KEYS}
        walk = data["walk"]
        del data
        np.savez_compressed(target / f"{symbol}.npz", symbol=np.asarray(symbol),
                            day=np.asarray(args.day), walk=np.asarray(json.dumps(walk)),
                            **arrays)
        print(json.dumps({"done": [args.day, symbol], "walk": walk}), flush=True)


# ------------------------------------------------------------------------ train

def reference_index(latencies):
    return [int(v) for v in latencies].index(REFERENCE_LATENCY_NS)


def reference_cell(latencies):
    """Index of the reference cell (every candidate, 1 µs, the reference bound)."""
    return (slice(None), reference_index(latencies), REFERENCE_BOUND)


def component_symbols(folder):
    """Symbols with a component file in ``folder``, sorted."""
    return sorted(p.stem for p in Path(folder).glob("*.npz"))


def route_books(route_dirs, day, symbol, delays_ns=()):
    """Other venues' books of one symbol-day as :class:`Route` values (T76, T77).

    ``delays_ns`` gives each folder's inbound delay (empty: none). A venue
    without the symbol stops the run.
    """
    delays_ns = tuple(delays_ns) or (0,) * len(route_dirs)
    if len(delays_ns) != len(route_dirs):
        raise SystemExit(json.dumps({"route_delays_do_not_match_routes":
                                     [len(route_dirs), len(delays_ns)]}))
    books = []
    for folder, delay in zip(route_dirs, delays_ns):
        path = Path(folder) / day / f"{symbol}.npz"
        if not path.exists():
            raise SystemExit(json.dumps({"route_symbol_missing": str(path)}))
        books.append(Route(replay_book(load_events(path), BOOK_CONFIG), int(delay)))
    return books


def shortfall_rebuild(derived, components, day, symbol, shortfall_ticks, *, route_dirs=(),
                      route_delays_ns=()):
    """Rebuild one symbol-day with shortfall pricing and check it against its component.

    Used by T68's and the fresh-day ``day`` stages. Stops on any mismatch in the
    features, coverage, rejection or fills, and, without routes, when the
    shortfall saving differs although no counted walk was short (the check that
    exposed T74's bug). With ``route_dirs`` (T76, other venues' derived event
    folders) the takes walk the consolidated book, which legitimately changes
    the saving without a short walk, so that check does not apply;
    ``route_delays_ns`` are their inbound delays (:func:`route_books`).
    Returns ``(built, info, raw_features)``: the full :func:`build_fidelity_day`
    output (its ``saving_walk_sweep`` is the shortfall saving); ``short_walks``,
    ``equal_to_walk``, the sweep walk statistics and the routes; and the
    component's raw features.
    """
    with np.load(Path(components) / f"{symbol}.npz") as data:
        component = {key: data[key] for key in ("raw_features", "uncovered", "rejected",
                                                "filled_sweep", "saving_walk_sweep")}
        walk = json.loads(str(data["walk"]))["sweep"]
    built = build_fidelity_day(load_events(Path(derived) / day / f"{symbol}.npz"),
                               symbol=symbol, day=day, shortfall_ticks=shortfall_ticks,
                               routes=route_books(route_dirs, day, symbol, route_delays_ns))
    for key in ("raw_features", "uncovered", "rejected", "filled_sweep"):
        if not np.array_equal(built[key], component[key]):
            raise SystemExit(json.dumps({"component_mismatch": [day, symbol, key]}))
    had_short = walk.get("take_now_short", 0) + walk.get("deadline_short", 0)
    same = bool(np.array_equal(built["saving_walk_sweep"], component["saving_walk_sweep"]))
    if not route_dirs and not had_short and not same:
        raise SystemExit(json.dumps({"shortfall_changed_without_short_walks": [day, symbol]}))
    info = {"short_walks": int(had_short), "equal_to_walk": same, "walk": built["walk"]["sweep"]}
    if route_dirs:
        info["routes"] = [str(folder) for folder in route_dirs]
        if route_delays_ns:
            info["route_delays_ns"] = [int(d) for d in route_delays_ns]
    return built, info, component["raw_features"]


def load_part(path, shifts):
    """Quantized features, reference-cell coverage, and per variant saving and fills."""
    with np.load(path) as data:
        li = reference_index(data["latencies_ns"])
        cell = (slice(None), li, REFERENCE_BOUND)
        part = {"symbol": str(data["symbol"]), "day": str(data["day"]),
                "x": quantize_features(data["raw_features"], shifts),
                "covered": ~data["uncovered"][cell]}
        for variant, (saving, filled) in VARIANTS.items():
            part[f"saving_{variant}"] = data[saving][cell].astype(np.int64)
            part[f"filled_{variant}"] = data[filled][cell].astype(np.int64)
    return part


def labelled(parts, variant, regime, tapes):
    """Training arrays with the reference-cell saving of ``variant`` under ``regime``."""
    out = []
    for p in parts:
        taker2, rebate2 = scenario_fees(regime, p["symbol"], tapes)
        out.append({"x": p["x"], "covered": p["covered"],
                    "saving": regime_saving(p[f"saving_{variant}"], p[f"filled_{variant}"],
                                            p["covered"], taker2, rebate2)})
    return training_arrays(out)


def fitting_parts(output_dir, days, symbols, shifts, *, allow_missing=False):
    """Components of ``symbols`` on ``days``; a missing one stops the run.

    ``allow_missing`` (T75, older days whose symbol sets differ) keeps the
    symbol-days present instead, and stops only if a day has none.
    """
    paths = [output_dir / "components" / day / f"{s}.npz" for day in days for s in symbols]
    missing = [str(p) for p in paths if not p.exists()]
    if missing and not allow_missing:
        raise SystemExit(json.dumps({"missing_components": missing}))
    present = [p for p in paths if p.exists()]
    empty = [day for day in days if not any(p.parent.name == day for p in present)]
    if empty:
        raise SystemExit(json.dumps({"days_without_components": empty}))
    return [load_part(p, shifts) for p in present]


def train_stage(args):
    import joblib
    split = read_json(args.split)
    shifts = read_json(args.models / "policy.json")["feature_shifts"]
    tapes = load_tapes(args.tapes)
    seen = [s for s in split["universe"] if s not in set(split["held_out_symbols"])]
    train_parts = fitting_parts(args.output_dir, split["days"]["train"], seen, shifts,
                                allow_missing=args.allow_missing_symbols)
    validation_parts = fitting_parts(args.output_dir, split["days"]["validation"], seen, shifts,
                                     allow_missing=args.allow_missing_symbols)
    fits = available_fits(tapes, split["universe"])
    summary = {}
    for variant, regime in fits:
        name = fit_name(variant, regime)
        if args.fit and name not in args.fit:
            continue
        train = labelled(train_parts, variant, regime, tapes)
        validation = labelled(validation_parts, variant, regime, tapes)
        teacher = fit_saving_teacher(train, max_iter=args.teacher_iterations)
        student, artifact = distill_saving_tree(teacher, train)
        scores = {TEACHER: saving_teacher_score(teacher, validation["x"]),
                  STUDENT: saving_tree_score(artifact, validation["x"])}
        thresholds = {key: float(choose_threshold(score, validation["saving"]))
                      for key, score in scores.items()}
        covered = max(int(validation["covered"].sum()), 1)
        policy = {"schema": SCHEMA, "fit": name, "variant": variant, "regime": regime,
                  "feature_shifts": list(shifts), "thresholds": thresholds,
                  "training_rows": int(train["covered"].sum()),
                  "validation_rows": int(validation["covered"].sum()),
                  "validation": {
                      "always_post": float(validation["saving"].sum()) / covered,
                      **{f"{key}_zero": float(validation["saving"][score > 0].sum()) / covered
                         for key, score in scores.items()},
                      **{f"{key}_zero_post_rate": float((score > 0).mean())
                         for key, score in scores.items()}}}
        folder = args.output_dir / "models" / name
        folder.mkdir(parents=True, exist_ok=True)
        write_json(folder / "saving-policy.json", policy)
        write_json(folder / "saving-tree-int8.json", artifact)
        joblib.dump({"teacher": teacher, "student_tree": student},
                    folder / "saving-model.joblib")
        summary[name] = {"thresholds": thresholds, "validation": policy["validation"]}
        print(json.dumps({"fit": name, **summary[name]}), flush=True)
    write_json(args.output_dir / "models" / "fits.json",
               {"fits": summary, "tapes": tapes, "skipped": [
                   fit_name(v, r) for v, r in FITS if (v, r) not in fits],
                "symbol_days": {"train": [[p["day"], p["symbol"]] for p in train_parts],
                                "validation": [[p["day"], p["symbol"]]
                                               for p in validation_parts]}})


# ----------------------------------------------------------------------- report

def load_model(folder):
    import joblib
    return {"policy": read_json(folder / "saving-policy.json"),
            "tree": read_json(folder / "saving-tree-int8.json"),
            "teacher": joblib.load(folder / "saving-model.joblib")["teacher"]}


def load_day(folder, symbols):
    out = []
    for symbol in symbols:
        path = folder / f"{symbol}.npz"
        if not path.exists():
            raise SystemExit(json.dumps({"missing_components": [str(path)]}))
        with np.load(path) as data:
            out.append({key: data[key] for key in COMPONENT_KEYS}
                       | {"symbol": symbol, "day": str(data["day"]),
                          "walk": json.loads(str(data["walk"]))})
    return out


def load_covered_day(folder):
    """``(components, excluded)`` for one day folder: the symbol-days with at least one
    covered candidate at the reference cell, and the symbols of those without."""
    components, excluded = [], []
    for c in load_day(folder, component_symbols(folder)):
        if int((~c["uncovered"][reference_cell(c["latencies_ns"])]).sum()) == 0:
            excluded.append(c["symbol"])
        else:
            components.append(c)
    return components, excluded


def model_masks(model, components):
    """Zero-rule and validation-threshold masks per symbol-day for both scorers."""
    shifts = model["policy"]["feature_shifts"]
    x = [quantize_features(c["raw_features"], shifts) for c in components]
    sizes = np.cumsum([0] + [len(v) for v in x])
    joined = np.concatenate(x)
    scores = {TEACHER: saving_teacher_score(model["teacher"], joined),
              STUDENT: saving_tree_score(model["tree"], joined)}
    thresholds = model["policy"]["thresholds"]
    masks = {}
    for key, score in scores.items():
        for rule, mask in (("zero", score > 0), ("threshold", score > thresholds[key])):
            masks[f"{key}_{rule}"] = [mask[a:b] for a, b in zip(sizes[:-1], sizes[1:])]
    return masks


def scenario_cells(component, variant, regime, tapes):
    """Saving (n, L, 2) of every candidate under a scenario, and coverage."""
    saving_key, filled_key = VARIANTS[variant]
    taker2, rebate2 = scenario_fees(regime, component["symbol"], tapes)
    covered = ~component["uncovered"]
    return regime_saving(component[saving_key], component[filled_key], covered, taker2,
                         rebate2), covered


def evaluate(components, masks, variant, regime, tapes, *, resamples):
    """Per policy: per-symbol-day cells, ref-cell gains over always-post and the breakdown."""
    latencies = [int(v) for v in components[0]["latencies_ns"]]
    li = reference_index(latencies)
    cells = [scenario_cells(c, variant, regime, tapes) for c in components]
    always = [np.ones(c["side"].size, dtype=bool) for c in components]

    def per_day(policy_masks):
        return np.array([[[symbol_day_cell(s[:, i, b], ~cov[:, i, b], m) for b in (0, 1)]
                          for i in range(len(latencies))]
                         for (s, cov), m in zip(cells, policy_masks)])

    base = per_day(always)
    oracle = [s[:, li, REFERENCE_BOUND] > 0 for s, _ in cells]
    out = {"latencies_ns": latencies,
           "always_post": {"per_symbol_day_ref": base[:, li, REFERENCE_BOUND].tolist(),
                           "mean_by_cell": base.mean(axis=0).tolist()},
           "oracle_ref_mean": float(per_day(oracle)[:, li, REFERENCE_BOUND].mean())}
    for policy, policy_masks in masks.items():
        values = per_day(policy_masks)
        diffs = values[:, li, REFERENCE_BOUND] - base[:, li, REFERENCE_BOUND]
        parts = [gain_decomposition(s[:, li, REFERENCE_BOUND], cov[:, li, REFERENCE_BOUND], m)
                 for (s, cov), m in zip(cells, policy_masks)]
        t = t_interval(diffs)
        test = paired_test(values[:, li, REFERENCE_BOUND], base[:, li, REFERENCE_BOUND],
                           resamples=resamples)
        out[policy] = {
            "mean_by_cell": values.mean(axis=0).tolist(),
            "per_symbol_day_ref": values[:, li, REFERENCE_BOUND].tolist(),
            "gain_per_symbol_day": diffs.tolist(),
            "gain": {"mean": float(diffs.mean()), "t_ci95_low": t["t_ci95_low"],
                     "t_ci95_high": t["t_ci95_high"], "boot_ci95_low": test["ci95_low"],
                     "boot_ci95_high": test["ci95_high"], "p_sign_flip": test["p_sign_flip"],
                     "positive": test["positive_pairs"], "negative": test["negative_pairs"],
                     "n": test["n"]},
            "breakdown": {key: float(np.mean([p[key] for p in parts])) for key in parts[0]}}
    return out


def walk_totals(components):
    """The components' depth-walk counters summed per walk label (means left out)."""
    walk = {}
    for c in components:
        for label, counts in c["walk"].items():
            for key, value in counts.items():
                if key != "take_now_levels_mean":
                    walk.setdefault(label, {}).setdefault(key, 0)
                    walk[label][key] += value
    return walk


def evaluate_group(components, models, frozen, fits, tapes, *, day, group, resamples):
    """Each fit's retrained (and, with ``frozen``, frozen) evaluation of one day's symbol
    group, and its gains.csv rows."""
    rows = []
    evaluations = {}
    frozen_masks = model_masks(frozen, components) if frozen else None
    for variant, regime in fits:
        name = fit_name(variant, regime)
        scenario = {"retrained": evaluate(
            components, model_masks(models[name], components), variant, regime, tapes,
            resamples=resamples)}
        if frozen_masks is not None:
            scenario[FROZEN] = evaluate(components, frozen_masks, variant, regime,
                                        tapes, resamples=resamples)
        evaluations[name] = scenario
        for model, result in scenario.items():
            always_mean = float(np.mean(result["always_post"]["per_symbol_day_ref"]))
            for policy in POLICIES:
                r = result[policy]
                g, b = r["gain"], r["breakdown"]
                rows.append([day, group, model, name, policy, g["n"], b["post_rate"],
                             float(np.mean(r["per_symbol_day_ref"])), always_mean,
                             g["mean"], g["t_ci95_low"], g["t_ci95_high"],
                             g["boot_ci95_low"], g["boot_ci95_high"], g["positive"],
                             g["negative"], g["p_sign_flip"], b["avoided_loss"],
                             b["forgone_saving"], b["posted_saving"],
                             "half price(4) x shares per covered candidate"])
    return evaluations, rows


def write_t65_run_info(args, fits=FITS):
    """T65's run_info.json: hypothesis, how to analyse, evidence label and caveats."""
    write_run_info(
        args.output_dir, command=command_line("src.commands.itch_saving_fidelity", args.argv),
        # One record per scored fit (variant, fee regime); components are unrouted, k = 0.
        simulator={fit_name(v, r): saving_variant_record(v, fee_regime=r)
                   for v, r in fits},
        args=vars(args),
        name="t65-saving-fidelity",
        title="Must-complete saving model under simulator fidelity, fee regimes and a second "
              "sealed day",
        hypothesis=("T65 (pre-registered in docs/preregistrations/T65-saving-model-fidelity.md): "
                    "the saving teacher's zero rule, retrained on the F2+F4 label, still beats "
                    "always-post at 1 us pessimistic under F2+F4 at contract fees and at "
                    "($0.0010, $0.0008), on 2025-12-12 and on 2025-11-28."),
        how_to_analyse={
            "tables": {"report.json": "predictions (verdict per scenario and day); results/"
                                      "<day>/<group>/scenarios/<fit>/{retrained,t62_frozen}: "
                                      "per policy gain over always-post with t and bootstrap "
                                      "intervals and the breakdown",
                       "gains.csv": "one row per day, group, model, scenario and policy at "
                                    "the reference cell"},
            "plots": [],
            "confirms_if": "predictions.status == 'supported': every prediction scenario on "
                           "both days has seen gain > 0 with t interval above zero and >= 3 of "
                           "4 positive held-out symbol-days",
            "refutes_if": "predictions.status == 'refuted': seen gain <= 0 on 2025-12-12 under "
                          "F2+F4 at contract fees"},
        evidence_label="research-model-one-week; secondary analysis next to the frozen "
                       "itch-v1 contract, not a policy and not a profitability claim",
        inputs=[f"{args.output_dir}/components/*/*.npz", str(args.split),
                f"{args.output_dir}/models/*", str(args.tapes), str(args.frozen)],
        caveats=["The depth walk ignores hidden liquidity and market impact (T64).",
                 "F2 still credits fills from worse-price executions on one venue (T64).",
                 "Tapes are read from the 2025-12-12 Stock Directory and applied to every "
                 "day; T64 found 2025-11-28 agrees.",
                 "2025-11-28 is a half session; held-out n = 4 per day.",
                 "Fee regimes other than the contract are scenarios, not confirmed "
                 "schedules for the sample dates."])


def report_stage(args):
    split = read_json(args.split)
    tapes = load_tapes(args.tapes)
    held_out = set(split["held_out_symbols"])
    groups = {"seen": [s for s in split["universe"] if s not in held_out],
              "held_out": [s for s in split["universe"] if s in held_out]}
    fits = available_fits(tapes, split["universe"])
    models = {fit_name(v, r): load_model(args.output_dir / "models" / fit_name(v, r))
              for v, r in fits}
    frozen = load_model(args.frozen) if args.frozen else None
    days = args.day or [split["days"]["test"][0]]
    report = {"schema": SCHEMA, "contract": contract(), "days": days,
              "reference_cell": {"latency_ns": REFERENCE_LATENCY_NS,
                                 "bound": BOUNDS[REFERENCE_BOUND]},
              "units": "saving in half price(4) units x shares per covered candidate",
              "fits": [fit_name(v, r) for v, r in fits], "tapes": tapes,
              "resamples": args.bootstrap, "results": {}}
    rows = []
    for day in days:
        for group, symbols in groups.items():
            components = load_day(args.output_dir / "components" / day, symbols)
            evaluations, group_rows = evaluate_group(
                components, models, frozen, fits, tapes, day=day, group=group,
                resamples=args.bootstrap)
            rows.extend(group_rows)
            report["results"].setdefault(day, {})[group] = {
                "keys": [[c["symbol"], c["day"]] for c in components],
                "walk": walk_totals(components), "scenarios": evaluations}
    report["predictions"] = predictions(report, args.bootstrap)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    write_json(args.output_dir / "report.json", report)
    write_csv(args.output_dir / "gains.csv", CSV_HEADER, rows)
    write_t65_run_info(args, fits)
    print(json.dumps(report["predictions"]["summary"], indent=1))


def predictions(report, resamples):
    """The pre-registered checks: primary rule, F2+F4 scenarios, each sealed day."""
    policy = f"{TEACHER}_zero"
    out, refuted, passes = {}, False, []
    for day in report["days"]:
        if day not in report["results"] or "seen" not in report["results"][day]:
            continue
        for variant, regime in PREDICTION_SCENARIOS:
            name = fit_name(variant, regime)
            seen = report["results"][day]["seen"]["scenarios"].get(name)
            if seen is None:
                continue
            held = report["results"][day].get("held_out", {}).get("scenarios", {}).get(name)
            check = gain_check(seen["retrained"][policy]["gain_per_symbol_day"],
                               held["retrained"][policy]["gain_per_symbol_day"] if held else [],
                               resamples=resamples)
            out.setdefault(day, {})[name] = check
            passes.append(check["passes"])
            if day == PRIMARY_DAY and (variant, regime) == ("f2f4", "contract"):
                refuted = check["refutes"]
    missing = [[day, fit_name(*scenario)] for day in PREDICTION_DAYS
               for scenario in PREDICTION_SCENARIOS
               if fit_name(*scenario) not in out.get(day, {})]
    if refuted:
        status = "refuted"
    elif missing:
        status = "incomplete"
    elif passes and all(passes):
        status = "supported"
    else:
        status = "partly supported" if any(passes) else "not supported"
    return {"policy": policy, "checks": out,
            "summary": {"status": status, "missing": missing,
                        "passes": {day: {name: c["passes"] for name, c in checks.items()}
                                   for day, checks in out.items()}}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="stage", required=True)
    day = sub.add_parser("day", help="one process per symbol-day (heavy)")
    day.add_argument("derived", type=Path, help="directory of <day>/<symbol>.npz events")
    day.add_argument("--day", required=True)
    day.add_argument("--symbol", action="append", help="repeatable; default every symbol")
    train = sub.add_parser("train", help="one fit per (variant, fee regime) (light)")
    train.add_argument("--models", type=Path, default=Path("results/itch-models"),
                       help="frozen itch-v1 models; policy.json gives the feature shifts")
    train.add_argument("--teacher-iterations", type=int, default=200)
    train.add_argument("--fit", action="append", help="repeatable; default every fit")
    train.add_argument("--allow-missing-symbols", action="store_true",
                       help="fit on the seen symbol-days present (T75: older days whose symbol "
                            "sets differ); recorded in models/fits.json")
    rep = sub.add_parser("report", help="sealed-day evaluation (light)")
    rep.add_argument("--day", action="append", help="repeatable; default the sealed day")
    rep.add_argument("--frozen", type=Path, help="T62 saving-model directory")
    rep.add_argument("--bootstrap", type=int, default=10000)
    for p in (train, rep):
        p.add_argument("--tapes", type=Path, help="T64 tapes.json (for the tape default)")
    for p in (day, train, rep):
        p.add_argument("--split", type=Path, required=True)
        p.add_argument("--output-dir", type=Path, default=Path("results/t65-saving-fidelity"))
    args = parser.parse_args(argv)
    args.argv = argv
    {"day": day_stage, "train": train_stage, "report": report_stage}[args.stage](args)


if __name__ == "__main__":
    main()

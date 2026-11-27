"""T70: the frozen saving model on fresh days, under conservative execution pricing.

Usage (the pre-registration is ``docs/preregistrations/T70-saving-model-fresh-days.md``)::

    python -m src.commands.itch_saving_oot models \
        --source results/t65-saving-fidelity/models --output-dir results/t70-fresh-days
    python -m src.commands.itch_saving_fidelity day data/itch/derived --day 2021-07-13 \
        --symbol INTC --split manifests/itch-split-v1.json --output-dir results/t70-fresh-days
    python -m src.commands.itch_saving_fresh day data/itch/derived --day 2021-07-13 \
        --symbol INTC --output-dir results/t70-fresh-days
    python -m src.commands.itch_saving_fresh report --split manifests/itch-split-v1.json \
        --output-dir results/t70-fresh-days

``components/<day>/<symbol>.npz`` are T65 ``day``-stage outputs. ``day``
(heavy, one process per symbol-day) replays each symbol-day again with T68's
shortfall pricing (``shortfall_ticks`` 1), checks it against the component,
and writes ``extras/<day>/<symbol>.npz``: the shortfall-priced saving and the
depth-guard flag (the far side cannot fill 100 shares at decision time).

``report`` scores the frozen T65 ``f2f4__contract`` teacher and INT8 tree,
zero rule, with and without the guard, and writes ``report.json`` (with the
primary and secondary verdicts), ``gains.csv`` and ``run_info.json``.
"""

import argparse
import json
from pathlib import Path

import numpy as np

from ..research import day_stats as ds
from ..research import saving_fresh as sf
from ..research.contract_itch import REFERENCE_BOUND, REFERENCE_LATENCY_NS, contract
from ..research.must_complete import symbol_day_cell
from ..research.must_complete_saving import STUDENT, TEACHER
from ..research.preregistration import mark_exploratory, registered_card
from ..research.saving_haircut import haircut_saving
from ..research.saving_oot import symbol_status
from ..research.simulator_mode import saving_variant_record
from . import itch_saving_fidelity as fid
from . import itch_saving_oot as oot
from ._run_info import command_line, read_json, write_csv, write_json, write_run_info

SCHEMA = "itch-saving-fresh-v1"
# Pre-registered day sets: T70 (docs/preregistrations/T70-saving-model-fresh-days.md), T72
# (T72-saving-model-last-fresh-days.md), T73 (BX and PSX on two T66 days, one report per
# venue; card not in this repository, superseded by T76) and T75
# (T75-saving-model-era-transfer.md: a model fitted on 2019-2021, tested on 2025-12-12 and
# the 2026 days). Any other set is
# exploratory, and so is a card run with a model pin other than its own.
FRESH_DAYS = ("2021-07-13", "2020-01-30", "2019-12-30", "2019-10-30")
T72_DAYS = ("2019-10-18", "2019-08-30", "2019-01-30")
T73_DAYS = ("2019-03-27", "2019-07-30")
T75_DAYS = ("2025-12-12", "2026-05-15", "2026-05-18", "2026-06-12")
REGISTERED = {"T70": FRESH_DAYS, "T72": T72_DAYS, "T72 pooled": FRESH_DAYS + T72_DAYS,
              "T73": T73_DAYS, "T75": T75_DAYS}
# Runs whose takes walk the consolidated book (day --route) are registered separately:
# T76 (T76-saving-model-routed-takes.md), the T73 days with Nasdaq, BX and PSX books, and
# T77 (T77-saving-model-iex-routing.md), Nasdaq with IEX behind its speed bump, and T78
# (T78-saving-model-iex-routing-2026.md), the same on the 2026 days and pooled with T77's day,
# and T79 (T79-saving-model-iex-routing-11-28.md), 2025-11-28 and the five-day pool.
# A routed card also fixes its routes' inbound delays.
T77_DAYS = ("2025-12-12",)
T78_DAYS = ("2026-05-15", "2026-05-18", "2026-06-12")
T79_DAYS = ("2025-11-28",)
IEX_ROUTED_CARDS = {"T77": T77_DAYS, "T78": T78_DAYS, "T78 pooled": T77_DAYS + T78_DAYS,
                    "T79": T79_DAYS, "T79 pooled": T79_DAYS + T77_DAYS + T78_DAYS}
REGISTERED_ROUTED = {"T76": T73_DAYS, **IEX_ROUTED_CARDS}
CARD_ROUTE_DELAYS_NS = {"T76": (0, 0), **{card: (350_000,) for card in IEX_ROUTED_CARDS}}
# Cards that add the interval over the day means (T72's pooled rule) or over one day's
# symbol-days (T77) to T70's day rule.
DAY_INTERVAL_CARDS = ("T72 pooled", "T78 pooled", "T79 pooled")
SYMBOL_INTERVAL_CARDS = ("T77", "T79")
# Which models a card scores: the frozen T65 fits, or the hashes the fitting card recorded.
MODEL_PINS = ("frozen-t65", "recorded")
CARD_MODEL_PIN = {"T75": "recorded"}
MODEL_FIT = "f2f4__contract"
SHORTFALL_TICKS = 1
MODEL = f"{TEACHER}_zero"
TREE = f"{STUDENT}_zero"
POLICIES = (MODEL, TREE, f"{MODEL}_guard", f"{TREE}_guard")
PRIMARY_POLICY = MODEL
SECONDARY_POLICY = f"{MODEL}_guard"
THIN_SYMBOL = "CETX"
GROUPS = ("primary", "primary_no_cetx", "all")
GAINS_HEADER = ["day", "symbol", "status", "primary", "scenario", "policy", "covered",
                "guard_fail_share", "post_rate", "saving", "always_post", "gain"]
UNIT = "half price(4) units x shares per covered candidate"


# -------------------------------------------------------------------------- day

def day_stage(args):
    components = args.output_dir / "components" / args.day
    target = args.output_dir / "extras" / args.day
    target.mkdir(parents=True, exist_ok=True)
    for symbol in args.symbol or fid.component_symbols(components):
        built, check, _ = fid.shortfall_rebuild(args.derived, components, args.day, symbol,
                                                SHORTFALL_TICKS, route_dirs=args.route or (),
                                                route_delays_ns=args.route_delay_ns or ())
        fails = sf.guard_fails(built["_replay"], built["decision_rows"], built["side"])
        info = {"day": args.day, "symbol": symbol, "short_walks": check["short_walks"],
                "equal_to_walk": check["equal_to_walk"], "guard_fails": int(fails.sum()),
                "candidates": int(fails.size)}
        if args.route:
            info["routes"] = check["routes"]
            info["route_delays_ns"] = check.get("route_delays_ns", [0] * len(args.route))
        np.savez_compressed(target / f"{symbol}.npz", saving_short=built["saving_walk_sweep"],
                            guard_fails=fails, info=np.asarray(json.dumps(info)))
        del built
        print(json.dumps({"done": info}), flush=True)


# ----------------------------------------------------------------------- report

def load_extra(folder, symbol):
    with np.load(folder / f"{symbol}.npz") as data:
        return {"saving_short": data["saving_short"], "guard_fails": data["guard_fails"],
                "info": json.loads(str(data["info"]))}


def symbol_day_record(day, component, extra, masks, split):
    cell = fid.reference_cell(component["latencies_ns"])
    covered = ~component["uncovered"][cell]
    rejected = component["rejected"][cell]
    filled = component["filled_sweep"][cell]
    fails = np.asarray(extra["guard_fails"], dtype=bool)
    if fails.shape != covered.shape:
        raise SystemExit(json.dumps({"guard_rows": [day, component["symbol"]]}))
    source = {"walk": component["saving_walk_sweep"][cell], "short": extra["saving_short"][cell]}
    policy_masks = {MODEL: masks[MODEL], TREE: masks[TREE],
                    f"{MODEL}_guard": sf.guarded(masks[MODEL], fails),
                    f"{TREE}_guard": sf.guarded(masks[TREE], fails)}
    n = max(int(covered.sum()), 1)
    status = symbol_status(component["symbol"], split)
    record = {"day": day, "symbol": component["symbol"], "status": status,
              "primary": status != "new", "covered": int(covered.sum()),
              "guard_fail_share": float((fails & covered).sum()) / n,
              "routed": bool(extra["info"].get("routes")),
              "route_delays_ns": route_delays(extra["info"]),
              "short_walks": extra["info"].get("short_walks"),
              "equal_to_walk": extra["info"].get("equal_to_walk"),
              "post_rate": {p: float((m & covered).sum()) / n for p, m in policy_masks.items()},
              "always_post": {}, "saving": {}}
    always = np.ones(covered.size, dtype=bool)
    for name, base, ticks in sf.SCENARIOS:
        saving = haircut_saving(source[base], filled, covered, rejected, ticks)
        record["always_post"][name] = symbol_day_cell(saving, ~covered, always)
        record["saving"][name] = {p: symbol_day_cell(saving, ~covered, m)
                                  for p, m in policy_masks.items()}
    return record


def route_delays(info):
    """A day stage's route delays in ns; extras written before T77 had none (all 0)."""
    routes = info.get("routes") or []
    return tuple(info.get("route_delays_ns") or (0,) * len(routes))


def gain(record, scenario, policy):
    return record["saving"][scenario][policy] - record["always_post"][scenario]


def in_group(record, group):
    if group == "all":
        return True
    if group == "primary_no_cetx" and record["symbol"] == THIN_SYMBOL:
        return False
    return record["primary"]


def statistics(records, resamples):
    out = {}
    for group in GROUPS:
        rs = [r for r in records if in_group(r, group)]
        g = {"symbol_days": len(rs), "gain": {}, "always_post": {}, "post_rate": {},
             "guard_fail_share": float(np.mean([r["guard_fail_share"] for r in rs]))
             if rs else None}
        for scenario, _, _ in sf.SCENARIOS:
            g["always_post"][scenario] = summarise(rs, lambda r, s=scenario:
                                                   r["always_post"][s], resamples)
            g["gain"][scenario] = {p: summarise(rs, lambda r, s=scenario, p=p: gain(r, s, p),
                                                resamples) for p in POLICIES}
        g["post_rate"] = {p: float(np.mean([r["post_rate"][p] for r in rs])) if rs else None
                          for p in POLICIES}
        out[group] = g
    return out


def summarise(records, value, resamples):
    values, weights = ds.group_by_day(records, value)
    return ds.day_summary(values, weights, resamples=resamples, seed=ds.SEED)


def verdicts(primary, card, expected_days):
    """The pre-registered verdicts for ``card``'s day set; marked exploratory when None.

    T70 and T72 use T70's rule on the primary and guarded policies; T72's pooled
    set (and T78's) adds the interval over the day means, and T77's single day the
    interval over its symbol-days. Without a card the same numbers are computed, but
    each status is reported as exploratory.
    """
    out = {}
    for name, policy in (("primary", PRIMARY_POLICY), ("secondary_guard", SECONDARY_POLICY)):
        out[name] = {**sf.verdict(primary[policy], expected_days=expected_days),
                     "policy": policy, "scenario": sf.PRIMARY_SCENARIO}
    if card in DAY_INTERVAL_CARDS:
        out["pooled_interval"] = {
            **sf.pooled_verdict(primary[PRIMARY_POLICY], expected_days=expected_days),
            "policy": PRIMARY_POLICY, "scenario": sf.PRIMARY_SCENARIO}
    if card in SYMBOL_INTERVAL_CARDS:
        out["symbol_interval"] = {
            **sf.symbol_interval_verdict(primary[PRIMARY_POLICY], expected_days=expected_days),
            "policy": PRIMARY_POLICY, "scenario": sf.PRIMARY_SCENARIO}
    return out if card else {name: mark_exploratory(value) for name, value in out.items()}


def score_days(output_dir, days, model, split):
    """Symbol-day records for ``days``, plus the symbol-days excluded for no coverage
    and the days without components."""
    records, excluded, missing = [], [], []
    for day in days:
        folder = output_dir / "components" / day
        if not fid.component_symbols(folder):
            missing.append(day)
            continue
        components, dropped = fid.load_covered_day(folder)
        excluded.extend([day, symbol] for symbol in dropped)
        masks = fid.model_masks(model, components)
        for i, c in enumerate(components):
            extra = load_extra(output_dir / "extras" / day, c["symbol"])
            records.append(symbol_day_record(day, c, extra, {MODEL: masks[MODEL][i],
                                                             TREE: masks[TREE][i]}, split))
        print(json.dumps({"scored": day, "symbol_days": len(components)}), flush=True)
    return records, excluded, missing


def registration(days, records, model_pin):
    """``(card, routed, delays)``: the pre-registered card these records test, or None.

    A card needs its day set, its model pin and, when the takes are routed, its
    route delays; anything else is exploratory. Mixed routed and single-venue
    extras stop the run.
    """
    kinds = {r["routed"] for r in records}
    if len(kinds) > 1:
        raise SystemExit(json.dumps({"mixed_routed_and_single_venue_extras": days}))
    routed = kinds == {True}
    delays = {r["route_delays_ns"] for r in records}
    card = registered_card(days, REGISTERED_ROUTED if routed else REGISTERED)
    if card is not None and CARD_MODEL_PIN.get(card, "frozen-t65") != model_pin:
        card = None
    if routed and card is not None and delays != {CARD_ROUTE_DELAYS_NS[card]}:
        card = None
    return card, routed, delays


def simulator_records(routed, delays):
    """run_info's ``simulator``: one record per scenario (``sf.SCENARIOS``).

    ``walk`` scenarios use T65's components (F2+F4, unrouted, shortfall 0);
    ``short`` ones the day stage's extras (shortfall priced, routed when the
    extras are). Several route-delay sets give a list of records.
    """
    sets = sorted(delays) if routed else [()]
    out = {}
    for name, base, ticks in sf.SCENARIOS:
        if base == "walk":
            out[name] = saving_variant_record("f2f4", haircut_ticks=ticks)
            continue
        records = [saving_variant_record("f2f4", shortfall_ticks=SHORTFALL_TICKS,
                                         route_delays_ns=d, haircut_ticks=ticks) for d in sets]
        out[name] = records[0] if len(records) == 1 else records
    return out


def report_stage(args):
    split = read_json(args.split)
    record = oot.check_hashes(args.output_dir / "models",
                              frozen=args.model_pin == "frozen-t65")
    frozen = fid.load_model(args.output_dir / "models" / MODEL_FIT)
    days = list(args.day or FRESH_DAYS)
    records, excluded, missing = score_days(args.output_dir, days, frozen, split)
    card, routed, delays = registration(days, records, args.model_pin)
    stats = statistics(records, args.bootstrap)
    primary_days = sorted({r["day"] for r in records if r["primary"]})
    primary = stats["primary"]["gain"][sf.PRIMARY_SCENARIO]
    report = {"schema": SCHEMA, "contract": contract(), "units": UNIT,
              "reference_cell": {"latency_ns": REFERENCE_LATENCY_NS,
                                 "bound": fid.BOUNDS[REFERENCE_BOUND]},
              "fresh_days": days, "days_scored_primary": primary_days,
              "days_without_components": missing,
              "days_without_primary_symbol_days": [d for d in days if d not in primary_days],
              "excluded_symbol_days": excluded,
              "scored_symbols": {d: sorted(r["symbol"] for r in records if r["day"] == d)
                                 for d in days},
              "scenarios": [list(s) for s in sf.SCENARIOS],
              "primary_scenario": sf.PRIMARY_SCENARIO, "shortfall_ticks": SHORTFALL_TICKS,
              "policies": list(POLICIES), "models": record["sha256"],
              "resamples": args.bootstrap, "seed": ds.SEED,
              "checks": {
                  "short_walk_symbol_days": [[r["day"], r["symbol"], r["short_walks"]]
                                             for r in records if r["short_walks"]],
                  "changed_by_shortfall": [[r["day"], r["symbol"]] for r in records
                                           if not r["equal_to_walk"]]},
              "groups": stats,
              "preregistration": card, "model_pin": args.model_pin, "routed_takes": routed,
              "route_delays_ns": sorted(list(d) for d in delays),
              "verdicts": verdicts(primary, card, len(days))}
    rows = []
    for r in records:
        for scenario, _, _ in sf.SCENARIOS:
            for policy in POLICIES:
                rows.append([r["day"], r["symbol"], r["status"], r["primary"], scenario, policy,
                             r["covered"], r["guard_fail_share"], r["post_rate"][policy],
                             r["saving"][scenario][policy], r["always_post"][scenario],
                             gain(r, scenario, policy)])
    args.output_dir.mkdir(parents=True, exist_ok=True)
    write_json(args.output_dir / "report.json", report)
    write_csv(args.output_dir / "gains.csv", GAINS_HEADER, rows)
    info = write_run_info(
        args.output_dir, command=command_line("src.commands.itch_saving_fresh", args.argv),
        simulator=simulator_records(routed, delays), args=vars(args),
        name=f"saving-fresh-days ({card or 'exploratory'})",
        title="Confirmatory test of the frozen saving model on fresh days",
        hypothesis=(
            f"{card or 'Exploratory run of'} T70's test (pre-registered in "
            "docs/preregistrations/T70-saving-model-fresh-days.md and, for T72, "
            "T72-saving-model-last-fresh-days.md) on " + ", ".join(days) + ": on fresh "
            "days never scored by a saving analysis, on the v1 universe symbols present, F2+F4 "
            "at contract fees, 1 us pessimistic, shortfall-priced walks and a 0.5-tick haircut "
            "on every take, the frozen T65 teacher zero rule beats always-post: the mean of "
            "the day means is > 0 and at least 75% of the days are positive. Secondary: the "
            "same with a depth guard (take now only if the far side covers 100 shares at "
            "decision time)."),
        how_to_analyse={
            "tables": {"report.json": "verdicts; groups/<primary|primary_no_cetx|all>/gain/"
                                      "<scenario>/<policy>: mean of day means, day means, "
                                      "positive days, t over day means, pooled symbol-day "
                                      "mean, median, candidate-weighted mean, sign-flip p",
                       "gains.csv": "one row per symbol-day, scenario and policy at the "
                                    "reference cell"},
            "plots": ["bar: day means of the primary and guarded rules"],
            "confirms_if": "verdicts.primary.status == 'confirmed' (mean of day means > 0 and "
                           ">= 75% of fresh days positive)",
            "refutes_if": "mean of the day means <= 0"},
        evidence_label="research-model-one-week evaluated frozen on fresh days; secondary "
                       "analysis next to the frozen itch-v1 contract, not a policy and not a "
                       "profitability claim",
        inputs=[f"{args.output_dir}/components/*/*.npz", f"{args.output_dir}/extras/*/*.npz",
                str(args.split), f"{args.output_dir}/models/*"],
        caveats=[f"{len(days)} days: an interval over days has df = {len(days) - 1}.",
                 "The fresh days are 2019-2021, older than the 2025-12 training week: an "
                 "across-years test, not a forward one.",
                 "The depth walk ignores hidden liquidity; the haircut is a flat stand-in for "
                 "market impact."])
    info["models"] = report["models"]
    write_json(args.output_dir / "run_info.json", info)
    print(json.dumps(report["verdicts"], indent=1))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="stage", required=True)
    day = sub.add_parser("day", help="shortfall saving and depth guard (heavy)")
    day.add_argument("derived", type=Path, help="directory of <day>/<symbol>.npz events")
    day.add_argument("--day", required=True)
    day.add_argument("--symbol", action="append", help="repeatable; default every component")
    day.add_argument("--route", action="append", type=Path,
                     help="repeatable (T76): another venue's derived event folder; the takes "
                          "walk the consolidated book, the post stays on this venue")
    day.add_argument("--route-delay-ns", action="append", type=int,
                     help="repeatable, one per --route in order (T77): that venue's inbound "
                          "delay, e.g. 350000 for IEX's speed bump; default 0 for every route")
    rep = sub.add_parser("report", help="fresh-day evaluation and verdicts (light)")
    rep.add_argument("--split", type=Path, required=True)
    rep.add_argument("--day", action="append", help="repeatable; default the T70 fresh days")
    rep.add_argument("--bootstrap", type=int, default=10000)
    rep.add_argument("--model-pin", choices=MODEL_PINS, default="frozen-t65",
                     help="frozen-t65 (T66-T74) or recorded (a model fitted by T75)")
    for p in (day, rep):
        p.add_argument("--output-dir", type=Path, default=Path("results/t70-fresh-days"))
    args = parser.parse_args(argv)
    args.argv = argv
    {"day": day_stage, "report": report_stage}[args.stage](args)


if __name__ == "__main__":
    main()

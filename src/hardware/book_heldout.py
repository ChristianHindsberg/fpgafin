"""Held-out test of the on-chip book capacity rule: verdicts, selection, confusion table.

Plain values in, plain values out. The capacity model (``itch_book_model.capacity_report``)
says per symbol-day whether the RTL book can replay it exactly; ``itch_book_day`` runs the
RTL. These helpers turn capacity reports into a verdict, pick the symbol-days to simulate
(every one the model calls exact plus a seeded sample of the faulty ones), classify each
RTL result, and count the rule's confusion table.
"""

import random

# Fault reasons in priority order; the first present is the symbol-day's verdict.
FAULT_REASONS = (
    ("overflows", "overflow"),
    ("off_grid_inside", "off-grid"),
    ("outside_touch_removals", "outside-touch removal"),
    ("wide_orders", "wide order"),
    ("large_refs", "large reference"),
)
EXACT = "exact"
OUTCOMES = ("bit-exact", "faulted", "diverged", "missing")
CONFUSION_CELLS = ("exact_and_bit_exact", "exact_but_diverged", "exact_but_faulted",
                   "faulty_and_faulted", "faulty_but_would_have_been_exact",
                   "faulty_but_diverged", "missing")


def fault_reasons(report):
    """Every fault reason the capacity report shows, in priority order."""
    return [label for key, label in FAULT_REASONS if report.get(key, 0) > 0]


def verdict(report):
    """``exact`` or the first fault reason. Outside-window adds alone do not fault the book.

    The verdict follows ``exact_on_chip``; a report that is not exact but shows none of
    the known counters is an error rather than a silent new category.
    """
    reasons = fault_reasons(report)
    if bool(report["exact_on_chip"]) != (not reasons):
        raise ValueError(f"exact_on_chip={report['exact_on_chip']} disagrees with {reasons}")
    return reasons[0] if reasons else EXACT


def symbol_days(capacity, days=None):
    """``[(day, symbol, report)]`` sorted by day then symbol, optionally limited to ``days``."""
    wanted = None if days is None else set(days)
    rows = [(day, symbol, report) for symbol, by_day in capacity.items()
            for day, report in by_day.items() if wanted is None or day in wanted]
    return sorted(rows, key=lambda row: (row[0], row[1]))


def select(capacity, *, days=None, faulty_sample=10, seed=28):
    """Symbol-days to simulate: all the model calls exact, and a seeded sample of the rest.

    The sample is drawn with ``random.Random(seed)`` from the faulty symbol-days sorted by
    (day, symbol), so it depends only on the capacity verdicts and the seed. Returns a list
    of ``{"day", "symbol", "verdict", "reasons", "selected_as"}`` sorted by day then symbol.
    """
    rows = [{"day": day, "symbol": symbol, "verdict": verdict(report),
             "reasons": fault_reasons(report)}
            for day, symbol, report in symbol_days(capacity, days)]
    exact = [row for row in rows if row["verdict"] == EXACT]
    faulty = [row for row in rows if row["verdict"] != EXACT]
    sample = random.Random(seed).sample(faulty, min(faulty_sample, len(faulty)))
    chosen = [dict(row, selected_as="exact") for row in exact]
    chosen += [dict(row, selected_as="faulty-sample") for row in sample]
    return sorted(chosen, key=lambda row: (row["day"], row["symbol"]))


def rtl_outcome(result):
    """Classify one ``itch_book_day`` result: bit-exact, faulted, diverged, or missing."""
    if result is None:
        return "missing"
    if result["exact_full_day"]:
        return "bit-exact"
    if result["rtl_status"]["fault"]:
        return "faulted"
    return "diverged"


def summary_row(choice, result):
    """One summary-table row: the model's verdict beside the RTL outcome."""
    row = {"day": choice["day"], "symbol": choice["symbol"],
           "selected_as": choice["selected_as"], "model_verdict": choice["verdict"],
           "fault_reasons": " ".join(reason.replace(" ", "_") for reason in choice["reasons"]),
           "rtl_outcome": rtl_outcome(result)}
    if result is None:
        row.update(events=None, python_decisions=None, rtl_decisions=None,
                   decisions_compared=None, first_mismatch=None, rtl_fault=None,
                   outside_window_adds=None, outside_touch_removals=None, seconds=None)
        return row
    capacity = result.get("capacity", {})
    mismatch = result.get("first_mismatch") or []
    row.update(events=result["events"], python_decisions=result["python_decisions"],
               rtl_decisions=result["rtl_decisions"],
               decisions_compared=min(result["python_decisions"], result["rtl_decisions"]),
               first_mismatch=mismatch[0] if mismatch else None,
               rtl_fault=int(result["rtl_status"]["fault"]),
               outside_window_adds=capacity.get("outside_window_adds"),
               outside_touch_removals=capacity.get("outside_touch_removals"),
               seconds=result.get("seconds"))
    return row


def confusion_cell(row):
    """Which confusion cell a summary row falls in."""
    outcome = row["rtl_outcome"]
    if outcome == "missing":
        return "missing"
    if row["model_verdict"] == EXACT:
        return {"bit-exact": "exact_and_bit_exact", "faulted": "exact_but_faulted",
                "diverged": "exact_but_diverged"}[outcome]
    return {"bit-exact": "faulty_but_would_have_been_exact", "faulted": "faulty_and_faulted",
            "diverged": "faulty_but_diverged"}[outcome]


def confusion(rows):
    """Counts per confusion cell, the claim check, and the conservatism rate.

    ``claim_holds`` needs at least one exact symbol-day simulated, every one of them
    bit-exact (no divergence and no fault) and nothing missing. The conservatism rate is
    the share of simulated faulty-called symbol-days that the RTL replayed bit-exactly.
    """
    counts = {cell: 0 for cell in CONFUSION_CELLS}
    for row in rows:
        counts[confusion_cell(row)] += 1
    exact_total = (counts["exact_and_bit_exact"] + counts["exact_but_diverged"]
                   + counts["exact_but_faulted"])
    faulty_total = (counts["faulty_and_faulted"] + counts["faulty_but_would_have_been_exact"]
                    + counts["faulty_but_diverged"])
    conservative = counts["faulty_but_would_have_been_exact"]
    return {"counts": counts, "exact_simulated": exact_total, "faulty_simulated": faulty_total,
            "claim_holds": (exact_total > 0 and counts["exact_and_bit_exact"] == exact_total
                            and counts["missing"] == 0),
            "conservatism_rate": conservative / faulty_total if faulty_total else None}


def by_verdict(rows):
    """``{verdict: {rtl_outcome: count}}`` over the summary rows."""
    table = {}
    for row in rows:
        cell = table.setdefault(row["model_verdict"], {outcome: 0 for outcome in OUTCOMES})
        cell[row["rtl_outcome"]] += 1
    return {key: table[key] for key in sorted(table)}


def combine(selection, results):
    """Summary rows, confusion and per-verdict table from the selection and RTL results.

    ``results`` maps ``(day, symbol)`` to an ``itch_book_day`` result dict; absent
    symbol-days are reported as ``missing``, never as passed.
    """
    rows = [summary_row(choice, results.get((choice["day"], choice["symbol"])))
            for choice in selection]
    decisions = sum(row["rtl_decisions"] for row in rows if row["rtl_outcome"] == "bit-exact")
    return {"rows": rows, "confusion": confusion(rows), "by_verdict": by_verdict(rows),
            "bit_exact_decisions": decisions}

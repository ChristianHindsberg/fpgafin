"""T66: the frozen saving model out of time (plain values in, plain values out).

The statistic is a per-symbol-day gain over always-post (saving per covered
candidate). Out-of-time symbol-days are pooled with equal weight. The days are
the clusters for inference: symbol-days of one day share the market. File I/O
lives in ``src/commands/itch_saving_oot.py``.
"""



PERIODS = {"2026": ("2026",), "2019-2021": ("2019", "2020", "2021")}
STATUSES = ("trained", "held_out_v1", "new")
MIN_POSITIVE_SHARE = 0.70


def period_of(day):
    """``2026`` or ``2019-2021`` from an ISO day; ``other`` for any other year."""
    year = str(day)[:4]
    for name, years in PERIODS.items():
        if year in years:
            return name
    return "other"


def symbol_status(symbol, split):
    """``trained`` (seen in the 2025-12 fits), ``held_out_v1`` or ``new`` (not in v1)."""
    if symbol not in split["universe"]:
        return "new"
    return "held_out_v1" if symbol in split["held_out_symbols"] else "trained"


def verdict(pooled, *, min_positive_share=MIN_POSITIVE_SHARE):
    """T66 verdict: confirmed, refuted or not confirmed (with the failing conditions)."""
    if not pooled.get("n"):
        return {"status": "no data", "failing": ["no symbol-days"]}
    if pooled["mean"] <= 0:
        return {"status": "refuted", "failing": ["pooled mean <= 0"]}
    failing = []
    low = pooled.get("day_ci95_low")
    if low is None or not low > 0:
        failing.append("day-clustered 95% interval includes zero")
    if pooled["positive_share"] < min_positive_share:
        failing.append(f"positive on fewer than {min_positive_share:.0%} of symbol-days")
    return {"status": "confirmed" if not failing else "not confirmed", "failing": failing}


def retention(student_gain, teacher_gain):
    """Share of the teacher's gain the INT8 tree keeps; None when the teacher's is not > 0."""
    return float(student_gain) / float(teacher_gain) if teacher_gain > 0 else None

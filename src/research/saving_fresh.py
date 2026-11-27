"""T70: the frozen saving model on fresh days (plain values in, plain values out).

The pre-registration is ``docs/preregistrations/T70-saving-model-fresh-days.md``.
The day is the unit: a day's value is the equal-weight mean of its symbol-day
gains over always-post, and the verdict looks at the mean of the day means
and at the share of days with a positive mean. File I/O lives in
``src/commands/itch_saving_fresh.py``.

A rule's mask is True where it posts and False where it takes now, as in
``must_complete_saving``.
"""

import numpy as np

from ..replay.book_depth import MAX_LEVELS, walk_far_side
from .contract_itch import ORDER_SHARES, TICK

# (name, saving source, haircut ticks). short_k0.5 is the pre-registered scenario.
SCENARIOS = (("walk", "walk", 0.0), ("short", "short", 0.0), ("short_k0.5", "short", 0.5))
PRIMARY_SCENARIO = "short_k0.5"
MIN_POSITIVE_DAY_SHARE = 0.75


def guard_fails(replay, decision_rows, side, *, shares=ORDER_SHARES, tick=TICK,
                max_levels=MAX_LEVELS):
    """True where the displayed far side cannot fill ``shares`` at decision time.

    The walk is :func:`walk_far_side` right after the decision event, probing
    at most ``max_levels`` ticks from the touch; an empty far side is short.
    """
    walk = walk_far_side(replay, event=decision_rows, side=side, shares=shares, tick=tick,
                         max_levels=max_levels)
    return np.asarray(walk.short, dtype=bool)


def guarded(post, fails):
    """The depth guard: take now only where the rule takes now and the guard holds."""
    return np.asarray(post, dtype=bool) | np.asarray(fails, dtype=bool)


def verdict(summary, *, expected_days, min_positive_day_share=MIN_POSITIVE_DAY_SHARE):
    """Confirmed iff the mean of the day means > 0 and enough days are positive.

    The positive share is over the ``expected_days`` the test was fixed on, so a
    day that drops out counts against the verdict rather than shrinking its
    denominator. Refuted iff the mean of the day means is <= 0; otherwise not
    confirmed, naming the failing condition.
    """
    if not summary.get("n"):
        return {"status": "no data", "failing": ["no symbol-days"]}
    out = {"mean_of_day_means": summary["mean_of_day_means"], "days": summary["days"],
           "expected_days": expected_days, "positive_days": summary["positive_days"]}
    if summary["mean_of_day_means"] <= 0:
        return {**out, "status": "refuted", "failing": ["mean of the day means <= 0"]}
    failing = []
    if summary["days"] < expected_days:
        failing.append(f"{expected_days - summary['days']} of {expected_days} days missing")
    if summary["positive_days"] / expected_days < min_positive_day_share:
        failing.append(f"positive on fewer than {min_positive_day_share:.0%} of the fresh days")
    return {**out, "status": "confirmed" if not failing else "not confirmed",
            "failing": failing}


def pooled_verdict(summary, *, expected_days):
    """T72's pooled test: confirmed iff the 95% t interval over the day means is above 0.

    Refuted iff the mean of the day means is <= 0; not confirmed otherwise, or
    when fewer than ``expected_days`` days were scored.
    """
    return _interval_verdict(
        summary, expected_days, low="day_mean_t_ci95_low",
        failing="t interval over the day means reaches 0",
        fields=lambda s: {"positive_days": s["positive_days"],
                          "day_mean_t_ci95": [s["day_mean_t_ci95_low"],
                                              s["day_mean_t_ci95_high"]]})


def symbol_interval_verdict(summary, *, expected_days):
    """T77's one-day test: confirmed iff the 95% t interval over the symbol-days is above 0.

    Refuted iff the mean of the day means is <= 0; not confirmed otherwise, or
    when fewer than ``expected_days`` days were scored.
    """
    return _interval_verdict(
        summary, expected_days, low="t_ci95_low",
        failing="t interval over the symbol-days reaches 0",
        fields=lambda s: {"symbol_days": s["n"], "positive_symbol_days": s["positive"],
                          "symbol_day_t_ci95": [s["t_ci95_low"], s["t_ci95_high"]]})


def _interval_verdict(summary, expected_days, *, low, failing, fields):
    """Refuted iff the mean of the day means is <= 0; confirmed iff ``summary[low]`` > 0
    and every expected day was scored; not confirmed otherwise."""
    if not summary.get("n"):
        return {"status": "no data", "failing": ["no symbol-days"]}
    out = {"mean_of_day_means": summary["mean_of_day_means"], "days": summary["days"],
           "expected_days": expected_days, **fields(summary)}
    if summary["mean_of_day_means"] <= 0:
        return {**out, "status": "refuted", "failing": ["mean of the day means <= 0"]}
    reasons = []
    if summary["days"] < expected_days:
        reasons.append(f"{expected_days - summary['days']} of {expected_days} days missing")
    if not summary[low] > 0:
        reasons.append(failing)
    return {**out, "status": "confirmed" if not reasons else "not confirmed",
            "failing": reasons}

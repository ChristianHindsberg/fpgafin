"""Latency-histogram statistics and risk-gate override counts (plain values only).

A histogram is ``{cycles: count}``. Percentiles are nearest-rank: the smallest value whose
cumulative count reaches ``q * total``. Cycles are the board's last-ITCH-byte-to-verdict
hardware counter, not end-to-end latency.
"""

import math

GATED_ACTIONS = ("post", "move")


def merge_histograms(histograms):
    """Sum histograms with int or string cycle keys into one ``{int: count}``."""
    total = {}
    for histogram in histograms:
        for cycles, count in histogram.items():
            total[int(cycles)] = total.get(int(cycles), 0) + int(count)
    return dict(sorted(total.items()))


def percentile(histogram, fraction):
    """Nearest-rank percentile of a histogram; ``fraction`` in [0, 1]."""
    total = sum(histogram.values())
    if total == 0:
        raise ValueError("empty histogram")
    target = max(1, math.ceil(total * fraction - 1e-9))
    running = 0
    for value in sorted(histogram):
        running += histogram[value]
        if running >= target:
            return value
    raise AssertionError("unreachable")


def summarize(histogram, clock_hz):
    """Count, min, p50, p99, p99.9, max in cycles and nanoseconds, plus distinct values."""
    ns = 1e9 / clock_hz
    out = {"count": sum(histogram.values()), "min": min(histogram),
           "p50": percentile(histogram, 0.5), "p99": percentile(histogram, 0.99),
           "p999": percentile(histogram, 0.999), "max": max(histogram)}
    for name in ("min", "p50", "p99", "p999", "max"):
        out[f"{name}_ns"] = out[name] * ns
    out["distinct_cycles"] = sorted(histogram)
    return out


def gate_counts(by_action):
    """Gate-checked requests per action: accepted, refused and the refusal share.

    The transcripts name a gate-checked action ``"<action> accepted"`` when the gate accepted
    it and plain ``"<action>"`` when it refused; skips and cancels bypass the gate.
    """
    out = {}
    for action in GATED_ACTIONS:
        accepted = sum(by_action.get(f"{action} accepted", {}).values())
        refused = sum(by_action.get(action, {}).values())
        share = refused / (accepted + refused) if accepted + refused else None
        out[action] = {"accepted": accepted, "refused": refused, "refusal_share": share}
    return out


def decisions_by_action(by_action):
    """Total decisions per action name."""
    return {name: sum(histogram.values()) for name, histogram in by_action.items()}

"""Executable research contract `itch-v1` (see docs/RESEARCH_CONTRACT.md).

Every constant that defines candidates, labels, the latency grid, costs, and
the INT8 feature boundary lives here. Feature quantization is a per-feature
power-of-two shift with ties-away rounding and INT8 saturation, so the same
integer operation runs in Python, C++, and RTL without division.
"""

import json
from hashlib import sha256

import numpy as np

from ..data.l3_book import CANDIDATES, FEATURE_NAMES, BookConfig

CONTRACT_VERSION = "itch-v1"

TICK = 100                      # $0.01 in ITCH price(4) units
ORDER_SHARES = 100              # one round lot per hypothetical order
BOOK_CONFIG = BookConfig(tick=TICK, decision_spacing_ns=1_000_000_000,
                         open_exclusion_ns=300_000_000_000,
                         close_exclusion_ns=300_000_000_000,
                         flow_half_life_log2=23, maximum_spread_ticks=20)

FILL_HORIZONS_NS = (1_000_000, 10_000_000, 100_000_000, 1_000_000_000)
ORDER_LIFE_INDEX = len(FILL_HORIZONS_NS) - 1       # orders rest for 1 s
MARKOUTS_NS = (1_000_000, 100_000_000, 1_000_000_000)
POLICY_MARKOUT_INDEX = 1                           # value marks fills at +100 ms
LATENCY_GRID_NS = (100, 1_000, 10_000, 30_000, 100_000, 1_000_000, 10_000_000)
REFERENCE_LATENCY_NS = 1_000
BOUNDS = ("optimistic", "pessimistic")
REFERENCE_BOUND = 1                                # train on pessimistic labels
# Replay cannot order our order against events within RACE_WINDOW_NS of its
# nominal arrival. The 30 us window is our own conservative choice, motivated
# by the ~29 us inter-event mode that Noble et al. (arXiv 2603.24137) find on
# Databento MBP-10 data and read as the exchange round trip. The optimistic bound
# arrives RACE_WINDOW_NS early (never before the decision event); the
# pessimistic bound arrives RACE_WINDOW_NS late.
RACE_WINDOW_NS = 30_000

# Assumed Nasdaq per-share economics in price(4) units; to be confirmed
# against the price list for the sample dates before any economic claim.
MAKER_REBATE = 20               # $0.0020 per share
TAKER_FEE = 30                  # $0.0030 per share

INT8_MIN, INT8_MAX = -128, 127
MAXIMUM_SHIFT = 40
SHIFT_QUANTILE = 0.995


def contract():
    """Return the JSON-safe contract with a stable hash."""
    document = {
        "version": CONTRACT_VERSION,
        "units": {"time": "ns since midnight", "price": "ITCH price(4)",
                  "size": "shares", "markout": "half price(4) units per share"},
        "tick": TICK,
        "order_shares": ORDER_SHARES,
        "candidates": [{"side": side, "offset_ticks": offset}
                       for side, offset in CANDIDATES],
        "book": BOOK_CONFIG.__dict__,
        "feature_names": list(FEATURE_NAMES),
        "feature_quantization": "q = sat_int8(round_ties_away(x / 2**shift)), "
                                "shift fitted on training days only",
        "fill_horizons_ns": list(FILL_HORIZONS_NS),
        "order_life_ns": FILL_HORIZONS_NS[ORDER_LIFE_INDEX],
        "markouts_ns": list(MARKOUTS_NS),
        "policy_markout_ns": MARKOUTS_NS[POLICY_MARKOUT_INDEX],
        "latency_grid_ns": list(LATENCY_GRID_NS),
        "reference_latency_ns": REFERENCE_LATENCY_NS,
        "bounds": list(BOUNDS),
        "race_window_ns": RACE_WINDOW_NS,
        "reference_bound": BOUNDS[REFERENCE_BOUND],
        "maker_rebate_price4": MAKER_REBATE,
        "taker_fee_price4": TAKER_FEE,
        "fees_status": "assumed; confirm against the Nasdaq price list",
    }
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
    document["sha256"] = sha256(canonical).hexdigest()
    return document


def fit_shifts(raw_features):
    """Choose per-feature shifts on training rows only.

    The shift is the smallest ``k`` with the 99.5th percentile of ``|x|``
    divided by ``2**k`` at most 127; values beyond it saturate.
    """
    raw = np.asarray(raw_features, dtype=np.int64)
    if raw.ndim != 2 or raw.shape[1] != len(FEATURE_NAMES) or not len(raw):
        raise ValueError("raw features must be a nonempty (rows, 20) array")
    shifts = []
    for column in raw.T:
        magnitude = int(np.quantile(np.abs(column), SHIFT_QUANTILE, method="higher"))
        shift = 0
        while quantize_scalar(magnitude, shift) == INT8_MAX and shift < MAXIMUM_SHIFT \
                and ((magnitude + ((1 << shift) >> 1)) >> shift) > INT8_MAX:
            shift += 1
        shifts.append(shift)
    return tuple(shifts)


def quantize_features(raw_features, shifts):
    """Apply the integer feature quantizer (ties away from zero, INT8 saturation)."""
    raw = np.asarray(raw_features, dtype=np.int64)
    shift = np.asarray(shifts, dtype=np.int64)
    if raw.shape[-1] != shift.size or np.any(shift < 0) or np.any(shift > MAXIMUM_SHIFT):
        raise ValueError("one shift in [0, 40] is required per feature")
    magnitude = np.abs(raw)
    half = np.where(shift > 0, np.left_shift(1, np.maximum(shift - 1, 0)), 0)
    rounded = np.right_shift(magnitude + half, shift)
    signed = np.where(raw < 0, -rounded, rounded)
    return np.clip(signed, INT8_MIN, INT8_MAX).astype(np.int8)


def quantize_scalar(value, shift):
    """Scalar reference of :func:`quantize_features` for cross-checks."""
    if shift:
        magnitude = (abs(value) + (1 << (shift - 1))) >> shift
    else:
        magnitude = abs(value)
    signed = magnitude if value >= 0 else -magnitude
    return max(INT8_MIN, min(INT8_MAX, signed))

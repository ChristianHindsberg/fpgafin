"""Probabilistic race replay: P(win | L) and the quote-protection value curve.

Two layers, kept apart because they are identified differently.

**Population layer** (``p_win_curves``). The placebo-corrected reaction-time
density after a trigger (``race_timing.pooled_excess_hazard``) gives, per race
type, the lag of whoever reacts *because of* the trigger. With ``M(L)`` the
positive excess mass at lags below ``L`` and ``M`` the total up to a cap:

* ``upper_conditional(L) = 1 - M(L)/M``: our message precedes the triggered
  response, given one occurs (only the triggered excess competes);
* ``upper(L) = 1 - M(L)``: the same, per trigger (no response counts as a win);
* ``lower(L) = upper(L) * S0(H)``: additionally every untriggered (background)
  competitor that would respond within the horizon ``H`` is assumed instant.

**Replay layer** (``race_cell``, ``DISPERSIONS``). With no market impact, the
observed event stream fixes every outcome once our arrival time is fixed:
a fill happens iff the observed adverse execution precedes ``trigger + lambda``.
Only ties and the unknown spread of our own exchange-to-exchange latency are
unresolved. The old +-30 us bracket is the outer envelope. Inside it we draw
our latency as ``lambda = L * Z**s`` with ``Z`` the measured reaction lag
divided by its median (a multiplicative spread equal to the market's
reaction spread when ``s = 1``); ``s = 0`` is the exact point replay. The
spread is an assumption; the measured distribution supplies its shape only.

Plain values in and out; file I/O lives in ``src/commands/itch_race_replay.py``.
"""

import numpy as np

from ..replay.itch_queue_sim import STATUS_OK, simulate_orders
from .contract_itch import (
    FILL_HORIZONS_NS,
    MARKOUTS_NS,
    ORDER_LIFE_INDEX,
    ORDER_SHARES,
    RACE_WINDOW_NS,
)
from .itch_protection import value_half
from .race_timing import BAND_QUANTILES

LATENCY_GRID_NS = (0, 1_000, 2_000, 5_000, 10_000, 20_000, 30_000, 50_000, 100_000,
                   200_000, 500_000, 1_000_000)
RACE_TYPES = {"same_side_cancel": "touch_cancel_same_side",
              "other_side_cancel": "touch_cancel_other_side",
              "follow_on_sweep": "sweep_same_side"}
MASS_CAP_NS = 200_000            # placebos agree only up to here; later mass dropped
HORIZON_NS = 200_000             # untriggered competitors count within this horizon
MIN_SYMBOL_TRIGGERS = 20_000     # per-symbol density needs this many triggers
DISPERSIONS = (0.5, 1.0)         # exponents s of the multiplicative latency spread
DRAWS = 10
BAND = BAND_QUANTILES


# ------------------------------------------------------------ population layer

def mass_before(edges, density, latencies, cap_ns=MASS_CAP_NS, clip=True):
    """Excess mass at lags below each latency (linear inside a bin), and the total.

    ``clip=True`` drops negative density bins (placebo noise), which biases the
    mass upward; ``clip=False`` keeps them (unbiased but noisy per bin).
    """
    edges = np.asarray(edges, dtype=np.float64)
    positive = np.asarray(density, dtype=np.float64)
    if clip:
        positive = np.clip(positive, 0.0, None)
    positive = np.where(edges[1:] <= cap_ns, positive, 0.0)
    cumulative = np.concatenate([[0.0], np.cumsum(positive)])
    mass = np.interp(np.asarray(latencies, dtype=np.float64), edges, cumulative)
    return mass, float(cumulative[-1])


def baseline_survival(edges, base_hazard, horizon_ns=HORIZON_NS):
    """Probability that no background response occurs in the bins up to the horizon."""
    edges = np.asarray(edges)
    bins = edges[1:] <= horizon_ns
    return float(np.prod(1.0 - np.asarray(base_hazard, dtype=np.float64)[bins]))


def p_win_curves(edges, density, base_hazard, latencies=LATENCY_GRID_NS,
                 horizon_ns=HORIZON_NS):
    """Estimates of P(our message precedes the competing triggered response) at each latency.

    ``upper`` clips negative density bins and so is biased (excess mass too high,
    P(win) too low; the synthetic gate measures it); it is an estimate, not a strict
    bound. ``*_unclipped`` keep the negative bins.
    """
    mass, total = mass_before(edges, density, latencies)
    raw, raw_total = mass_before(edges, density, latencies, clip=False)
    s0 = baseline_survival(edges, base_hazard, horizon_ns)
    upper = np.clip(1.0 - mass, 0.0, 1.0)

    def conditional_of(m, t):
        return np.clip(1.0 - m / t, 0.0, 1.0) if t > 0 else np.full(m.size, np.nan)
    return {"latencies_ns": list(latencies), "excess_mass": total,
            "excess_mass_unclipped": raw_total,
            "upper_conditional": conditional_of(mass, total).tolist(), "upper": upper.tolist(),
            "upper_unclipped": np.clip(1.0 - raw, 0.0, 1.0).tolist(),
            "upper_conditional_unclipped": conditional_of(raw, raw_total).tolist(),
            "lower": (upper * s0).tolist(), "background_survival": s0}


def _weighted(entries, key):
    weights = np.array([e["triggers"] for e in entries], dtype=np.float64)
    return (np.array([e[key] for e in entries], dtype=np.float64) * weights[:, None]).sum(
        axis=0) / weights.sum()


def pooled_p_win(entries, *, latencies=LATENCY_GRID_NS, bootstrap=1000, seed=0):
    """Trigger-weighted pool of symbol-day entries, with a bootstrap over symbol-days.

    Each entry has ``edges_ns``, ``excess_density``, ``baseline_hazard`` and
    ``triggers``. Returns the centre curves and 95% bands for all three bounds.
    """
    usable = [e for e in entries if e.get("triggers", 0) > 0]
    if not usable:
        raise ValueError("no symbol-day has triggers")
    edges = usable[0]["edges_ns"]
    if any(e["edges_ns"] != edges for e in usable):
        raise ValueError("symbol-days use different lag edges")
    centre = p_win_curves(edges, _weighted(usable, "excess_density"),
                          _weighted(usable, "baseline_hazard"), latencies)
    rng = np.random.default_rng(seed)
    draws = {"upper_conditional": [], "upper": [], "lower": []}
    for _ in range(bootstrap):
        rows = [usable[i] for i in rng.integers(0, len(usable), len(usable))]
        curves = p_win_curves(edges, _weighted(rows, "excess_density"),
                              _weighted(rows, "baseline_hazard"), latencies)
        for key in draws:
            draws[key].append(curves[key])
    for key, values in draws.items():
        centre[f"{key}_band"] = np.nanquantile(np.array(values), BAND, axis=0).T.tolist()
    centre.update(symbol_days=len(usable), triggers=int(sum(e["triggers"] for e in usable)))
    return centre


# ------------------------------------------------------------------ dispersion

def dispersion_multipliers(edges, density, draws=DRAWS, cap_ns=MASS_CAP_NS):
    """Stratified quantiles of the reaction lag divided by its median (``Z``)."""
    edges = np.asarray(edges, dtype=np.float64)
    positive = np.clip(np.asarray(density, dtype=np.float64), 0.0, None)
    positive = np.where(edges[1:] <= cap_ns, positive, 0.0)
    total = positive.sum()
    if total <= 0:
        raise ValueError("no positive excess mass")
    cdf = np.cumsum(positive) / total
    u = (np.arange(draws) + 0.5) / draws
    idx = np.minimum(np.searchsorted(cdf, np.concatenate([[0.5], u]), side="left"),
                     cdf.size - 1)
    lower = np.where(idx > 0, cdf[np.maximum(idx - 1, 0)], 0.0)
    span = np.where(cdf[idx] > lower, cdf[idx] - lower, 1.0)
    lag = edges[idx] + (np.concatenate([[0.5], u]) - lower) / span * (edges[idx + 1] - edges[idx])
    return (lag[1:] / lag[0]).tolist()


def draw_latencies(latency_ns, multipliers, exponent):
    """Distinct integer latencies lambda = L * Z**s for the draws of one cell."""
    z = np.asarray(multipliers, dtype=np.float64)
    return np.round(latency_ns * z ** exponent).astype(np.int64)


# ---------------------------------------------------------------- replay layer

def subset_orders(data, mask):
    """The day's data restricted to the orders where ``mask`` holds (all ``order_*`` arrays).

    Row arrays (``row_*``) and the replay are shared and unchanged, so per-order trigger
    arrays computed on the full day (their values index rows) can be cut with the same
    mask. ``order_decision`` etc. keep the original event indices.
    """
    mask = np.asarray(mask, dtype=bool)
    n = data["order_decision"].size
    if mask.shape != (n,):
        raise ValueError("mask must have one entry per order")
    return {key: (value[mask] if key.startswith("order_") and isinstance(value, np.ndarray)
                  and value.shape[:1] == (n,) else value) for key, value in data.items()}


def orders_in_window(data, window):
    """Mask of orders whose decision event falls in ``window = (start_ns, end_ns)`` (half-open)."""
    ts = data["_replay"].timestamp_ns[data["order_decision"]]
    return (ts >= window[0]) & (ts < window[1])

def keep_run(data, *, latency_ns, bound):
    """Unprotected orders posted with latency ``latency_ns``."""
    return simulate_orders(
        data["_replay"], decision=data["order_decision"], side=data["order_side"],
        price=data["order_price"], size=ORDER_SHARES, ahead=data["order_ahead"],
        latency_ns=latency_ns, bound=bound, horizons_ns=FILL_HORIZONS_NS,
        markouts_ns=MARKOUTS_NS)


def race_cell(data, triggers, *, latency_ns, bound, contested_ns=RACE_WINDOW_NS):
    """Value and race outcomes at one exact latency (post and cancel both ``latency_ns``).

    ``triggers`` maps policy name to per-order trigger rows (-1 for none) or to
    ``("times", request_ns)`` with explicit cancel-request times.
    A cancel requested at a trigger event reaches the book ``latency_ns`` later.
    A *race* is a triggered order whose unprotected version fills after the
    trigger; it is *won* when the protected order never fills. Returns sums
    (not means) so draws and symbol-days can be averaged by the caller.
    """
    replay = data["_replay"]
    n = data["order_decision"].size
    keep = keep_run(data, latency_ns=latency_ns, bound=bound)
    keep_value = value_half(keep)
    first = keep.first_fill_ns
    out = {"_keep": {"value": float(keep_value.sum()), "orders": int(n)}}
    for name, trigger in triggers.items():
        request = np.full(n, -1, dtype=np.int64)
        if isinstance(trigger, tuple):
            request = trigger[1]
        else:
            request[trigger >= 0] = data["row_ts"][trigger[trigger >= 0]]
        fired = request >= 0
        cancel = np.where(fired, request + max(latency_ns, 1), -1)
        prot = simulate_orders(
            replay, decision=data["order_decision"], side=data["order_side"],
            price=data["order_price"], size=ORDER_SHARES, ahead=data["order_ahead"],
            latency_ns=latency_ns, bound=bound, horizons_ns=FILL_HORIZONS_NS,
            markouts_ns=MARKOUTS_NS, cancel_ns=cancel)
        race = fired & (keep.status == STATUS_OK) & (first > request)
        won = race & (prot.filled[:, ORDER_LIFE_INDEX] == 0)
        toxic = race & (keep_value < 0)
        gap = (first - request)[race]
        out[name] = {
            "value": float(value_half(prot).sum()), "triggered": int(fired.sum()),
            "race": int(race.sum()), "won": int(won.sum()),
            "toxic_race": int(toxic.sum()), "toxic_won": int((toxic & won).sum()),
            "contested": int((np.abs(gap - latency_ns) <= contested_ns).sum())}
    return out


def average_cells(cells):
    """Mean of several ``race_cell`` outputs (draws of one cell), key by key."""
    out = {}
    for name in cells[0]:
        out[name] = {key: float(np.mean([c[name][key] for c in cells]))
                     for key in cells[0][name]}
    return out


def shuffled_requests(data, trigger, seed, life_ns=FILL_HORIZONS_NS[ORDER_LIFE_INDEX]):
    """Placebo cancel requests: same orders as ``trigger``, request time independent of fills.

    Each triggered order gets a request uniformly over its life after arrival, so the
    request carries no information about when the order fills. Returns
    ``("times", array)`` for :func:`race_cell` (-1 for orders without a request).
    """
    rng = np.random.default_rng(seed)
    times = np.full(trigger.size, -1, dtype=np.int64)
    fired = trigger >= 0
    times[fired] = data["order_arrival"][fired] + (rng.random(int(fired.sum())) * life_ns
                                                    ).astype(np.int64)
    return ("times", times)


# --------------------------------------------------------- curves and the MSL

def bootstrap_means(matrix, *, resamples=2000, seed=0):
    """Means over resampled rows (symbol-days) of an (n, k) matrix; shape (resamples, k)."""
    matrix = np.asarray(matrix, dtype=np.float64)
    rng = np.random.default_rng(seed)
    rows = rng.integers(0, matrix.shape[0], (resamples, matrix.shape[0]))
    return matrix[rows].mean(axis=1)


def minimum_sufficient_latency(latencies, curve, tolerance):
    """Log-linearly interpolated first crossing of the ``tolerance`` band around the L=0 value.

    ``latencies[0]`` must be 0. The deviation is two-sided, ``|c - c[0]| / |c[0]|``, so a
    rise above the L=0 value fails just as a fall does. The grid is scanned from the left;
    at the first grid point whose deviation exceeds ``tolerance``, the MSL is the
    log-linear interpolation of the crossing between the last passing and that first
    failing grid point (so it need not be a grid point). A curve that re-enters the band
    later (noisy bootstrap draws can) is not counted; this is not the largest L within
    tolerance. Returns 0.0, not an interpolated value, when the first positive grid
    latency already fails (log-linear interpolation has no anchor at L=0), and ``inf``
    when no grid point fails.
    """
    lat = np.asarray(latencies, dtype=np.float64)
    c = np.asarray(curve, dtype=np.float64)
    if lat[0] != 0 or c[0] == 0 or not np.isfinite(c).all():
        return float("nan")
    short = np.abs(c - c[0]) / abs(c[0])
    for i in range(1, lat.size):
        if short[i] > tolerance:
            if i == 1:
                return 0.0
            frac = (tolerance - short[i - 1]) / (short[i] - short[i - 1])
            return float(np.exp(np.log(lat[i - 1]) + frac * (np.log(lat[i]) - np.log(lat[i - 1]))))
    return float("inf")


def msl_band(latencies, draws, tolerance):
    """95% band of the MSL over bootstrap curves (rows of ``draws``)."""
    values = np.sort([minimum_sufficient_latency(latencies, d, tolerance) for d in draws])
    values = values[~np.isnan(values)]
    if not values.size:
        return [None, None]
    lo, hi = (values[min(int(q * (values.size - 1) + 0.5), values.size - 1)] for q in BAND)
    return [float(lo), float(hi)]


# --------------------------------------------------------------- known answers

def synthetic_recovery(*, seed=7, probability=0.3, floor_ns=25_000, shape=4.0, scale_ns=2_500,
                       duration_ns=60_000_000_000, latencies=LATENCY_GRID_NS):
    """Inject a competitor with a known lag law and compare the recovered P(win | L).

    Triggers and background responses are Poisson; the competitor responds to
    a trigger with ``probability`` at ``floor + gamma(shape, scale)``. Truth is
    ``1 - probability * F(L)`` (``upper``) and ``1 - F(L)`` (conditional). A
    second estimate uses *shuffled* triggers (no reaction): it must show no
    excess mass in the first 200 us.
    """
    from .race_timing import (
        excess_hazard,
        inject_responses,
        lag_edges,
        placebo_anchors,
    )
    rng = np.random.default_rng(seed)

    def poisson(rate):
        return np.sort(rng.integers(0, duration_ns, rng.poisson(rate * duration_ns),
                                    dtype=np.int64))
    triggers, background = poisson(1 / 2_000_000), poisson(1 / 300_000)
    injected = inject_responses(triggers, seed=seed + 1, probability=probability,
                                floor_ns=floor_ns, shape=shape, scale_ns=scale_ns)
    responses = np.sort(np.concatenate([background, injected]))
    edges = lag_edges(max_lag_ns=2_000_000, log_bins=10)

    def estimate(anchor):
        placebo = placebo_anchors(anchor, kind="jitter", seed=seed + 2, start_ns=0,
                                  end_ns=duration_ns)
        return excess_hazard(anchor, responses, placebo_ns=placebo, edges=edges,
                             censor_ns=anchor)

    real = estimate(triggers)
    curves = p_win_curves(real["edges_ns"], real["excess_density"], real["baseline_hazard"],
                          latencies)
    draws = floor_ns + np.random.default_rng(seed + 3).gamma(shape, scale_ns, 400_000)
    cap = float((draws < MASS_CAP_NS).mean())
    cdf = np.array([(draws < min(lag, MASS_CAP_NS)).mean() for lag in latencies])
    truth = {"upper": 1 - probability * cdf, "upper_conditional": 1 - cdf / cap}
    errors = {key: float(np.max(np.abs(np.array(curves[key]) - truth[key]))) for key in truth}
    errors_unclipped = {key: float(np.max(np.abs(np.array(curves[f"{key}_unclipped"])
                                                 - truth[key]))) for key in truth}
    shuffled = np.sort(rng.integers(0, duration_ns, triggers.size, dtype=np.int64))
    null = estimate(shuffled)
    centres = (np.asarray(null["edges_ns"][:-1]) + np.asarray(null["edges_ns"][1:])) / 2
    null_mass = float(np.asarray(null["excess_density"])[centres < HORIZON_NS].sum())
    s0_true = float(np.exp(-HORIZON_NS / 300_000))
    return {"max_abs_error": errors, "max_abs_error_unclipped": errors_unclipped,
            "estimated_mass": curves["excess_mass"],
            "estimated_mass_unclipped": curves["excess_mass_unclipped"],
            "true_mass": probability, "null_mass_below_200us": null_mass,
            "background_survival": curves["background_survival"],
            "background_survival_true": s0_true,
            "lower_below_upper": bool(np.all(np.array(curves["lower"])
                                             <= np.array(curves["upper"]) + 1e-12)),
            "latencies_ns": list(latencies),
            "recovered_upper": curves["upper"], "true_upper": truth["upper"].tolist()}

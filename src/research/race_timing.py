"""Race timing from public order-by-order data (race-resolution study, step 1-2).

Two measurements on one symbol-day of ITCH, both in integer nanoseconds of
matching-engine time:

1. **Inter-event timing by event pair.** The gap between consecutive events,
   split by what the two events were (add, execution, cancel) and whether they
   touched the same price level and side. Noble, Rosenbaum and Souilmi
   (arXiv 2603.24137) find a mode near 29 us on aggregated MBP-10 data and read
   it as the exchange round trip; order-by-order data can split that mode by
   event pair.
2. **Excess hazard of a first response after a trigger.** For each trigger
   (for example a sweep that empties the touch), the lag to the first
   response (for example a cancel at the new touch), in fine bins, with the
   next trigger as censoring. The same hazard after placebo anchors (random
   times, or the triggers shifted by a few milliseconds) estimates the
   background; the difference is the reaction-time density. This is the
   jitter-corrected cross-correlogram of spike-train analysis applied to
   order flow, and the hazard form follows Hasbrouck and Saar (2013).

A synthetic agent with a known latency can be injected
(:func:`inject_responses`) to check that the estimator recovers it.

Plain values in and out; file I/O lives in ``src/commands/itch_race_timing.py``.
"""

import numpy as np

from ..data.l3_book import ACTION_ADD, ACTION_CANCEL, ACTION_EXECUTE

CLASS_NAMES = {ACTION_ADD: "add", ACTION_EXECUTE: "execute", ACTION_CANCEL: "cancel"}
LOG10_BIN = 0.05                      # histogram resolution of log10(gap in ns)
LOG10_RANGE = (0.0, 10.0)             # 1 ns to 10 s
PEAK_BAND = 0.7                       # band where density stays above 70% of the peak
DEFAULT_MAX_LAG_NS = 100_000_000      # 100 ms


def lag_edges(fine_ns=1_000, fine_until_ns=200_000, max_lag_ns=DEFAULT_MAX_LAG_NS,
              log_bins=40):
    """Bin edges: ``fine_ns`` wide up to ``fine_until_ns``, then log-spaced to the maximum."""
    fine = np.arange(0, fine_until_ns + 1, fine_ns, dtype=np.int64)
    coarse = np.geomspace(fine_until_ns, max_lag_ns, log_bins + 1)[1:]
    return np.concatenate([fine, np.round(coarse).astype(np.int64)])


# ----------------------------------------------------------------- event pairs

def _mode_and_band(counts, edges):
    """Mode of a log10 histogram (3-bin smoothed) and the band above PEAK_BAND of it."""
    if counts.sum() == 0:
        return None
    smooth = np.convolve(counts, np.ones(3) / 3, mode="same")
    peak = int(np.argmax(smooth))
    above = smooth >= PEAK_BAND * smooth[peak]
    lo = peak
    while lo > 0 and above[lo - 1]:
        lo -= 1
    hi = peak
    while hi < above.size - 1 and above[hi + 1]:
        hi += 1
    centres = (edges[:-1] + edges[1:]) / 2
    return {"mode_log10_ns": float(centres[peak]), "mode_us": float(10 ** centres[peak] / 1e3),
            "band_us": [float(10 ** edges[lo] / 1e3), float(10 ** edges[hi + 1] / 1e3)]}


def event_pair_timing(timestamp_ns, action, side, price, keep):
    """Gap to the previous event, grouped by (previous class, class, same level).

    ``keep`` marks events to include (for example tradable events inside the
    session); a pair counts only when both events are kept and both are an
    add, execution or cancel. Gaps of zero (several messages with one
    timestamp, such as the fills of one sweep) are counted but kept out of
    the histogram. Returns one entry per pair name with the count, zero-gap
    count, the log10 histogram, and its mode and 70%-of-peak band.
    """
    ts = np.asarray(timestamp_ns, dtype=np.int64)
    act = np.asarray(action)
    known = np.isin(act, list(CLASS_NAMES)) & np.asarray(keep, dtype=bool)
    pair = known[1:] & known[:-1]
    gap = (ts[1:] - ts[:-1])[pair]
    first, second = act[:-1][pair], act[1:][pair]
    same = ((np.asarray(side)[1:] == np.asarray(side)[:-1])
            & (np.asarray(price)[1:] == np.asarray(price)[:-1]))[pair]
    edges = np.arange(LOG10_RANGE[0], LOG10_RANGE[1] + LOG10_BIN / 2, LOG10_BIN)
    out = {"log10_edges": edges.tolist()}
    groups = {}
    for a, a_name in CLASS_NAMES.items():
        for b, b_name in CLASS_NAMES.items():
            for level, level_name in ((True, "same_level"), (False, "other_level")):
                mask = (first == a) & (second == b) & (same == level)
                values = gap[mask]
                positive = values[values > 0]
                counts, _ = np.histogram(np.log10(positive), bins=edges)
                groups[f"{a_name}->{b_name}/{level_name}"] = {
                    "count": int(values.size), "zero_gap": int(values.size - positive.size),
                    "histogram": counts.tolist(), "peak": _mode_and_band(counts, edges)}
    positive = gap[gap > 0]
    counts, _ = np.histogram(np.log10(positive), bins=edges)
    groups["all"] = {"count": int(gap.size), "zero_gap": int(gap.size - positive.size),
                     "histogram": counts.tolist(), "peak": _mode_and_band(counts, edges)}
    out["pairs"] = groups
    return out


# ------------------------------------------------------- triggers and responses

def touch_events(replay):
    """Masks over a :class:`BookReplay`'s events for the race study.

    * ``sweep``: an execution at the touch that empties it (the touch on that
      side moves away), as in ``participant_cancel_gaps``;
    * ``touch_cancel``: a cancel or delete at the touch price on its side
      (the touch before the event), excluding the removal half of a replace
      that re-enters at the same index;
    * ``touch_execution``: any execution at the touch.

    The first event and events in a non-tradable book state are excluded.
    """
    action, side, price = replay.action, replay.side, replay.price
    bid, ask = replay.best_bid, replay.best_ask
    prev_touch = np.zeros_like(price)
    after_touch = np.where(side > 0, bid, ask)
    prev_touch[1:] = np.where(side[1:] > 0, bid[:-1], ask[:-1])
    valid = np.zeros(price.size, dtype=bool)
    valid[1:] = replay.tradable[:-1]
    at_touch = valid & (price == prev_touch) & (side != 0)
    execute = action == ACTION_EXECUTE
    index = np.arange(price.size)
    cancel = (action == ACTION_CANCEL) & (replay.new_entry != index)
    return {"sweep": at_touch & execute & (after_touch != prev_touch),
            "touch_cancel": at_touch & cancel,
            "touch_execution": at_touch & execute}


def merge_bursts(timestamp_ns):
    """Unique sorted timestamps: one event per burst of messages sharing a timestamp."""
    return np.unique(np.asarray(timestamp_ns, dtype=np.int64))


def first_response(anchor_ns, response_ns, censor_ns=None, max_lag_ns=DEFAULT_MAX_LAG_NS):
    """Observed time and event flag for the first response strictly after each anchor.

    ``response_ns`` and ``censor_ns`` must be sorted. An anchor is censored at
    the first censoring time strictly after it (typically the next trigger,
    so a response is attributed to the latest trigger) or at ``max_lag_ns``.
    Returns ``(observed_lag_ns, responded)``.
    """
    anchor = np.asarray(anchor_ns, dtype=np.int64)
    response = np.asarray(response_ns, dtype=np.int64)
    at = np.searchsorted(response, anchor, side="right")
    lag = np.full(anchor.size, max_lag_ns, dtype=np.int64)
    has = at < response.size
    lag[has] = np.minimum(response[at[has]] - anchor[has], max_lag_ns)
    responded = has & (lag < max_lag_ns)
    if censor_ns is not None:
        censor = np.asarray(censor_ns, dtype=np.int64)
        cat = np.searchsorted(censor, anchor, side="right")
        chas = cat < censor.size
        c_lag = np.full(anchor.size, max_lag_ns, dtype=np.int64)
        c_lag[chas] = censor[cat[chas]] - anchor[chas]
        cut = c_lag <= lag
        responded &= ~cut
        lag = np.minimum(lag, c_lag)
    return lag, responded


def discrete_hazard(lag_ns, responded, edges):
    """Life-table hazard per bin: responses in the bin over anchors still at risk at its start."""
    lag = np.asarray(lag_ns, dtype=np.int64)
    responded = np.asarray(responded, dtype=bool)
    order = np.sort(lag)
    at_risk = order.size - np.searchsorted(order, edges[:-1], side="left")
    events, _ = np.histogram(lag[responded], bins=edges)
    hazard = np.divide(events, at_risk, out=np.zeros(events.size), where=at_risk > 0)
    return {"at_risk": at_risk, "events": events, "hazard": hazard}


def placebo_anchors(trigger_ns, *, kind, seed, start_ns=None, end_ns=None,
                    jitter_min_ns=1_000_000, jitter_max_ns=5_000_000):
    """Placebo anchors matched in count to the triggers.

    ``kind="uniform"`` draws times uniformly over ``[start_ns, end_ns)``;
    ``kind="jitter"`` shifts each trigger by a random ±``jitter_min_ns`` to
    ``jitter_max_ns``, which keeps slow co-movement of activity (time of day,
    bursts) but breaks microsecond reaction.
    """
    rng = np.random.default_rng(seed)
    trigger = np.asarray(trigger_ns, dtype=np.int64)
    if kind == "uniform":
        start = int(trigger.min()) if start_ns is None else int(start_ns)
        end = int(trigger.max()) + 1 if end_ns is None else int(end_ns)
        anchors = rng.integers(start, end, trigger.size, dtype=np.int64)
    elif kind == "jitter":
        shift = rng.integers(jitter_min_ns, jitter_max_ns, trigger.size, dtype=np.int64)
        anchors = trigger + shift * rng.choice(np.array([-1, 1]), trigger.size)
    else:
        raise ValueError(f"unknown placebo kind {kind!r}")
    return np.sort(anchors)


def excess_hazard(trigger_ns, response_ns, *, placebo_ns, edges, censor_ns=None):
    """Reaction-time density after triggers, net of the placebo background.

    One stream of triggers and responses; see :func:`pooled_excess_hazard`.
    """
    return pooled_excess_hazard([(trigger_ns, response_ns, placebo_ns, censor_ns)], edges)


def pooled_excess_hazard(groups, edges):
    """Reaction-time density pooled over ``(trigger, response, placebo, censor)`` groups.

    Each group is one independent stream (for example one book side); its
    lags are computed within the group and pooled before the hazards.

    Hazards are estimated after the triggers and after the placebo anchors,
    both censored by ``censor_ns``. If triggered and background responses
    compete independently, the trigger hazard is ``h = h0 + g`` with ``g`` the
    hazard of the triggered response alone, whose density in bin ``j`` is
    ``g_j * G_{j-1}``, and ``G = S / S0`` (trigger survival over background
    survival). ``excess_density`` is that density: the reaction-time
    distribution of whoever responds to the trigger, net of the background,
    per trigger. Returns per-bin arrays and summaries: total excess mass, the
    bin with the largest excess density per ns, and the median of the
    positive excess mass.
    """
    edges = np.asarray(edges, dtype=np.int64)
    max_lag = int(edges[-1])
    lags, hits, p_lags, p_hits = [], [], [], []
    for trigger_ns, response_ns, placebo_ns, censor_ns in groups:
        lag, hit = first_response(trigger_ns, response_ns, censor_ns, max_lag)
        p_lag, p_hit = first_response(placebo_ns, response_ns, censor_ns, max_lag)
        lags.append(lag)
        hits.append(hit)
        p_lags.append(p_lag)
        p_hits.append(p_hit)
    lag, hit = np.concatenate(lags), np.concatenate(hits)
    p_lag, p_hit = np.concatenate(p_lags), np.concatenate(p_hits)
    trig = discrete_hazard(lag, hit, edges)
    base = discrete_hazard(p_lag, p_hit, edges)

    def survival(hazard):
        return np.concatenate([[1.0], np.cumprod(1.0 - hazard)[:-1]])

    base_survival = survival(base["hazard"])
    own_survival = np.divide(survival(trig["hazard"]), base_survival,
                             out=np.zeros(base_survival.size), where=base_survival > 0)
    density = (trig["hazard"] - base["hazard"]) * own_survival
    width = np.diff(edges).astype(np.float64)
    positive = np.clip(density, 0.0, None)
    peak = int(np.argmax(density / width))
    cumulative = np.cumsum(positive)
    median_bin = (int(np.searchsorted(cumulative, cumulative[-1] / 2))
                  if cumulative[-1] > 0 else None)
    centres = (edges[:-1] + edges[1:]) / 2
    return {"edges_ns": edges.tolist(), "trigger_hazard": trig["hazard"].tolist(),
            "baseline_hazard": base["hazard"].tolist(),
            "trigger_at_risk": trig["at_risk"].tolist(),
            "trigger_events": trig["events"].tolist(),
            "excess_density": density.tolist(),
            "triggers": int(lag.size), "placebos": int(p_lag.size),
            "excess_mass": float(density.sum()),
            "peak_lag_ns": float(centres[peak]),
            "median_lag_ns": None if median_bin is None else float(centres[median_bin])}


# ------------------------------------------------------------ synthetic agent

def inject_responses(trigger_ns, *, seed, probability, floor_ns, shape, scale_ns):
    """Responses of a synthetic agent: after each trigger, with ``probability``,
    a response at ``floor_ns`` plus a gamma(``shape``, ``scale_ns``) delay.
    Returns sorted integer response times."""
    rng = np.random.default_rng(seed)
    trigger = np.asarray(trigger_ns, dtype=np.int64)
    respond = rng.random(trigger.size) < probability
    delay = floor_ns + rng.gamma(shape, scale_ns, int(respond.sum()))
    return np.sort(trigger[respond] + np.round(delay).astype(np.int64))


# ------------------------------------------------------- pooling symbol-days

LATENCY_GRID_NS = (100, 1_000, 10_000, 30_000, 100_000, 1_000_000, 10_000_000)
BAND_QUANTILES = (0.025, 0.975)  # bootstrap band: 95% interval over symbol-days


def _bootstrap_rows(size, bootstrap, seed):
    """Row indices of ``bootstrap`` resamples (with replacement) of ``size`` symbol-days."""
    rng = np.random.default_rng(seed)
    return [rng.integers(0, size, size) for _ in range(bootstrap)]


def _band(values):
    """The :data:`BAND_QUANTILES` of ``values``; ``[None, None]`` when there are none."""
    if not len(values):
        return [None, None]
    return [float(q) for q in np.quantile(values, BAND_QUANTILES)]


def _after_share(density, edges, latencies):
    """Share of the positive excess mass in bins that start at or after each latency."""
    positive = np.clip(np.asarray(density, dtype=np.float64), 0.0, None)
    total = positive.sum()
    if total <= 0:
        return [None] * len(latencies)
    starts = np.asarray(edges[:-1], dtype=np.int64)
    return [float(positive[starts >= latency].sum() / total) for latency in latencies]


def pool_reactions(reactions, *, latencies=LATENCY_GRID_NS, bootstrap=1000, seed=0):
    """Pool one reaction type over symbol-days, with a bootstrap over symbol-days.

    ``reactions`` is a list of :func:`pooled_excess_hazard` results (one per
    symbol-day, same edges). Each ``excess_density`` is per trigger, so the pool
    is the trigger-weighted mean. ``after_share`` is, for each latency L, the
    share of the triggered (excess) responses that come at a lag of L or more:
    an exploratory estimate of how often a reaction with latency L would still
    come before the participants who react to the same trigger. Bands are the
    2.5% and 97.5% bootstrap quantiles, resampling symbol-days.
    """
    usable = [r for r in reactions if r.get("triggers", 0) > 0]
    if not usable:
        raise ValueError("no symbol-day has triggers")
    edges = np.asarray(usable[0]["edges_ns"], dtype=np.int64)
    if any(r["edges_ns"] != usable[0]["edges_ns"] for r in usable):
        raise ValueError("symbol-days use different lag edges")
    density = np.array([r["excess_density"] for r in usable], dtype=np.float64)
    weights = np.array([r["triggers"] for r in usable], dtype=np.float64)

    def pooled(rows):
        return (density[rows] * weights[rows, None]).sum(axis=0) / weights[rows].sum()

    everything = np.arange(len(usable))
    centre = pooled(everything)
    draws = [pooled(rows) for rows in _bootstrap_rows(len(usable), bootstrap, seed)]
    after = np.array([_after_share(d, edges, latencies) for d in draws], dtype=np.float64)
    mass = np.array([d.sum() for d in draws])
    centres = (edges[:-1] + edges[1:]) / 2
    width = np.diff(edges).astype(np.float64)
    return {
        "symbol_days": len(usable), "triggers": int(weights.sum()),
        "edges_ns": edges.tolist(), "excess_density": centre.tolist(),
        "excess_mass": float(centre.sum()),
        "excess_mass_band": _band(mass),
        "peak_lag_ns": float(centres[int(np.argmax(centre / width))]),
        "latencies_ns": list(latencies),
        "after_share": _after_share(centre, edges, latencies),
        "after_share_band": [[float(np.nanquantile(after[:, i], q)) for q in BAND_QUANTILES]
                             for i in range(len(latencies))],
    }


def pool_windows(reactions):
    """Trigger-weighted mean of ``excess_mass_by_window_ns`` over symbol-days."""
    usable = [r for r in reactions if r.get("triggers", 0) > 0]
    total = sum(r["triggers"] for r in usable)
    if not total:
        return {}
    windows = usable[0]["excess_mass_by_window_ns"]
    return {window: sum(r["excess_mass_by_window_ns"][window] * r["triggers"] for r in usable)
            / total for window in windows}


def pool_event_pairs(pair_reports, *, bootstrap=1000, seed=0):
    """Pool the event-pair gap histograms of :func:`event_pair_timing` over symbol-days.

    ``pair_reports`` is a list of :func:`event_pair_timing` results (one per
    symbol-day, same ``log10_edges``). Per pair the histograms are summed
    (every gap counts once) and the mode and 70%-of-peak band come from
    ``_mode_and_band``. ``mode_band_us`` is the 2.5% and 97.5% quantile of the
    mode over bootstrap resamples of symbol-days; pairs without gaps in a
    resample are skipped (the band is ``[None, None]`` if every resample is
    empty). Pairs without any gaps are omitted.
    """
    if not pair_reports:
        raise ValueError("no symbol-days")
    edges = np.asarray(pair_reports[0]["log10_edges"], dtype=np.float64)
    if any(r["log10_edges"] != pair_reports[0]["log10_edges"] for r in pair_reports):
        raise ValueError("symbol-days use different histogram edges")
    draws = _bootstrap_rows(len(pair_reports), bootstrap, seed)
    out = {}
    for name in pair_reports[0]["pairs"]:
        hist = np.array([r["pairs"][name]["histogram"] for r in pair_reports], dtype=np.int64)
        peak = _mode_and_band(hist.sum(axis=0), edges)
        if peak is None:
            continue
        modes = [m["mode_us"] for m in (_mode_and_band(hist[rows].sum(axis=0), edges)
                                        for rows in draws) if m is not None]
        out[name] = {
            "count": int(sum(r["pairs"][name]["count"] for r in pair_reports)),
            "zero_gap": int(sum(r["pairs"][name]["zero_gap"] for r in pair_reports)),
            "symbol_days": len(pair_reports), "histogram": hist.sum(axis=0).tolist(),
            "peak": peak,
            "mode_band_us": _band(modes),
        }
    return out


def pool_symbol_days(reports, *, bootstrap=1000, seed=0):
    """Pool loaded ``(day, symbol, report)`` race-timing reports into (summary, windows).

    ``windows`` is the trigger-weighted excess mass per window for every reaction and
    placebo; ``summary`` holds the pooled reactions (those with per-bin arrays) and,
    when any report has them, the pooled event pairs.
    """
    names = sorted({name for _, _, report in reports for name in report["reactions"]})
    summary = {"label": "exploratory, pooled over symbol-days",
               "symbol_days": [f"{day}/{symbol}" for day, symbol, _ in reports],
               "reactions": {}}
    windows = {}
    for name in names:
        # Saved reports keep the per-bin arrays under "bins" (jitter placebo only);
        # every entry has the per-window excess mass, pooled for both placebos.
        entries = [{**entry, **entry.get("bins", {})} for entry in
                   (report["reactions"][name] for _, _, report in reports
                    if name in report["reactions"])]
        windows[name] = pool_windows(entries)
        if all("edges_ns" in entry for entry in entries):
            summary["reactions"][name] = pool_reactions(
                entries, latencies=LATENCY_GRID_NS, bootstrap=bootstrap, seed=seed)
    summary["excess_mass_by_window_ns"] = windows
    pairs = [report["event_pairs"] for _, _, report in reports if "event_pairs" in report]
    if pairs:
        summary["event_pairs"] = pool_event_pairs(pairs, bootstrap=bootstrap, seed=seed)
    return summary, windows


# ------------------------------------------------------------- time-of-day windows

NS_PER_MINUTE = 60_000_000_000
# Time-of-day buckets (ET, minutes since midnight) inside the 09:35-15:55 session, in ns.
TIME_BUCKETS = {name: (lo * NS_PER_MINUTE, hi * NS_PER_MINUTE) for name, (lo, hi) in {
    "open": (9 * 60 + 35, 10 * 60 + 30), "midday": (10 * 60 + 30, 15 * 60),
    "close": (15 * 60, 15 * 60 + 55)}.items()}


def window_anchors(trigger_ns, window):
    """Triggers inside ``window = (start_ns, end_ns)`` (half-open); all of them if ``None``."""
    trigger = np.asarray(trigger_ns, dtype=np.int64)
    if window is None:
        return trigger
    return trigger[(trigger >= window[0]) & (trigger < window[1])]

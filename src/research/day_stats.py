"""Day-clustered statistics for the saving-model reports (T66, T68, T70, T72).

The day is the unit of independence. Symbol-day values are grouped by day,
pooled with day-clustered inference, and summarised by the mean of the day
means. Plain values in and out; one seed for every report, so reruns
reproduce the published bootstrap intervals exactly.
"""

import numpy as np

from .paired_tests import paired_test, t_interval

SEED = 20261026
QUANTILES = (0.025, 0.975)


def cluster_bootstrap(clusters, statistic, *, resamples=2000, seed=0):
    """``statistic(list_of_clusters) -> float`` with a 95% band over resampled clusters."""
    rng = np.random.default_rng(seed)
    point = statistic(clusters)
    draws = []
    for _ in range(resamples):
        pick = rng.integers(0, len(clusters), len(clusters))
        draws.append(statistic([clusters[i] for i in pick]))
    draws = np.asarray(draws, dtype=np.float64)
    draws = draws[np.isfinite(draws)]
    low, high = (float(v) for v in np.quantile(draws, QUANTILES)) if draws.size else (None, None)
    return {"point": float(point), "ci95_low": low, "ci95_high": high,
            "clusters": len(clusters), "resamples": int(resamples)}


def summary(values, *, resamples=10000):
    """Mean, t interval, sign-flip p and positive share of per-symbol-day gains."""
    v = np.asarray(values, dtype=np.float64)
    if v.size == 0:
        return {"n": 0}
    test = paired_test(v, np.zeros(v.size), resamples=resamples)
    t = t_interval(v)
    return {"n": int(v.size), "mean": float(v.mean()), "t_ci95_low": t["t_ci95_low"],
            "t_ci95_high": t["t_ci95_high"], "p_sign_flip": test["p_sign_flip"],
            "positive": int((v > 0).sum()), "negative": int((v < 0).sum()),
            "positive_share": float((v > 0).mean())}


def pooled_gain(gains_by_day, *, resamples=10000, seed=SEED):
    """Pooled per-symbol-day gain with day-clustered inference.

    ``gains_by_day`` maps a day to its per-symbol-day gains. Returns the pooled
    mean over all symbol-days with:
    - a percentile bootstrap that resamples days (``day_ci95_*``);
    - the symbol-day sign-flip p, t interval and positive share;
    - a Student-t interval over the day means (``day_mean_t_ci95_*``).
    """
    days = sorted(day for day, v in gains_by_day.items() if len(v))
    clusters = [np.asarray(gains_by_day[day], dtype=np.float64) for day in days]
    if not clusters:
        return {"n": 0, "days": 0}
    out = summary(np.concatenate(clusters), resamples=resamples)
    boot = cluster_bootstrap(clusters, lambda picked: float(np.concatenate(picked).mean()),
                             resamples=resamples, seed=seed)
    means = [float(c.mean()) for c in clusters]
    t_days = t_interval(means)
    out.update({"days": len(days), "day_ci95_low": boot["ci95_low"],
                "day_ci95_high": boot["ci95_high"], "day_resamples": boot["resamples"],
                "day_means": dict(zip(days, means)),
                "day_mean_t_ci95_low": t_days["t_ci95_low"],
                "day_mean_t_ci95_high": t_days["t_ci95_high"]})
    return out


def spread(values, weights):
    """Median and candidate-weighted mean of symbol-day values."""
    v = np.asarray(values, dtype=np.float64)
    w = np.asarray(weights, dtype=np.float64)
    return {"median": float(np.median(v)) if v.size else None,
            "weighted_mean": float((v * w).sum() / w.sum()) if w.sum() > 0 else None}


def day_level(values_by_day, weights_by_day, *, resamples=10000, seed=SEED):
    """:func:`pooled_gain` plus the median and the candidate-weighted mean."""
    days = sorted(day for day, v in values_by_day.items() if len(v))
    out = pooled_gain(values_by_day, resamples=resamples, seed=seed)
    if days:
        out.update(spread(np.concatenate([values_by_day[d] for d in days]),
                          np.concatenate([weights_by_day[d] for d in days])))
    return out


def day_summary(values_by_day, weights_by_day, *, resamples=10000, seed=SEED):
    """:func:`day_level` plus the mean of the day means and the positive days."""
    out = day_level(values_by_day, weights_by_day, resamples=resamples, seed=seed)
    if out.get("n"):
        means = np.asarray(list(out["day_means"].values()), dtype=np.float64)
        out.update({"mean_of_day_means": float(means.mean()),
                    "positive_days": int((means > 0).sum()),
                    "positive_day_share": float((means > 0).mean())})
    return out


def group_by_day(records, value, weight=lambda r: r["covered"]):
    """``({day: values}, {day: weights})`` arrays from records with a ``day`` key."""
    values, weights = {}, {}
    for r in records:
        values.setdefault(r["day"], []).append(value(r))
        weights.setdefault(r["day"], []).append(weight(r))
    return ({d: np.asarray(v) for d, v in values.items()},
            {d: np.asarray(w) for d, w in weights.items()})

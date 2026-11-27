"""Paired significance tests over symbol-days (plain values in, plain values out).

Each argument is a sequence of per-symbol-day paired differences (A minus B, same
symbol-day). Two tests are provided: a percentile paired bootstrap that resamples
symbol-days, and an exact sign-flip permutation test for small n.
"""
from __future__ import annotations

import itertools
import json
import math

import numpy as np

EXACT_LIMIT = 20  # enumerate all 2**n sign patterns up to this n
DEFAULT_SEED = 20261009

PER_SYMBOL_DAY = "per_symbol_day"


def strip_per_symbol_day(node):
    """Copy of a nested result with every ``per_symbol_day`` entry removed."""
    if isinstance(node, dict):
        return {key: strip_per_symbol_day(value) for key, value in node.items()
                if key != PER_SYMBOL_DAY}
    return node


def require_unchanged(fresh, stored, what):
    """Raise unless ``fresh`` and ``stored`` agree exactly, ignoring per-symbol-day lists.

    The guard of the ``--evaluate-only`` paths: re-evaluation may only add the
    per-symbol-day lists, never move an existing number (so re-running on an already
    augmented report is allowed). Comparison is on the
    JSON text, so float bit patterns must match.
    """
    if json.dumps(strip_per_symbol_day(fresh)) != json.dumps(strip_per_symbol_day(stored)):
        raise RuntimeError(f"re-evaluation differs from stored {what}; report.json kept")


def minimum_two_sided_p(n: int) -> float:
    """Smallest two-sided p a sign-flip test can reach with n pairs: 2 / 2**n."""
    return 2.0 / (2 ** n) if n > 0 else 1.0


def paired_bootstrap(differences, *, resamples=10000, seed=DEFAULT_SEED, alpha=0.05):
    """Bootstrap the mean paired difference by resampling symbol-days with replacement.

    Returns mean diff, percentile CI, two-sided p (the null is the bootstrap
    distribution shifted to mean zero; add-one smoothed) and n. With very small n
    the bootstrap CI is too narrow and the p-value too small; prefer the sign flip.
    """
    d = np.asarray(differences, dtype=np.float64)
    n = int(d.size)
    if n == 0:
        raise ValueError("no paired differences")
    mean = float(d.mean())
    rng = np.random.default_rng(seed)
    boot = d[rng.integers(0, n, size=(resamples, n))].mean(axis=1)
    low, high = np.quantile(boot, [alpha / 2, 1 - alpha / 2])
    centered = boot - mean
    extreme = int(np.sum(np.abs(centered) >= abs(mean) - 1e-12 * max(1.0, abs(mean))))
    p = (extreme + 1) / (resamples + 1)
    return {"n": n, "mean_diff": mean, "ci95_low": float(low), "ci95_high": float(high),
            "p_bootstrap": float(min(1.0, p)), "resamples": int(resamples), "seed": int(seed)}


def sign_flip_test(differences, *, resamples=100000, seed=DEFAULT_SEED):
    """Two-sided sign-flip permutation test of mean difference = 0.

    Exact (all 2**n patterns) for n <= EXACT_LIMIT, otherwise Monte Carlo with
    add-one smoothing. Also returns the minimum attainable p for this n.
    """
    d = np.asarray(differences, dtype=np.float64)
    n = int(d.size)
    if n == 0:
        raise ValueError("no paired differences")
    observed = abs(float(d.sum()))
    tolerance = 1e-12 * max(1.0, float(np.abs(d).sum()))
    if n <= EXACT_LIMIT:
        signs = np.array(list(itertools.product((-1.0, 1.0), repeat=n)))
        sums = np.abs(signs @ d)
        p = float(np.mean(sums >= observed - tolerance))
        method = "exact"
    else:
        rng = np.random.default_rng(seed)
        signs = rng.choice((-1.0, 1.0), size=(resamples, n))
        hits = int(np.sum(np.abs(signs @ d) >= observed - tolerance))
        p = (hits + 1) / (resamples + 1)
        method = "monte_carlo"
    return {"n": n, "p_sign_flip": p, "method": method,
            "min_attainable_p": minimum_two_sided_p(n)}


def _betacf(a, b, x):
    """Continued fraction of the regularized incomplete beta (modified Lentz)."""
    tiny = 1e-300
    c, d = 1.0, 1.0 - (a + b) * x / (a + 1.0)
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        for numerator in (m * (b - m) * x / ((a + m2 - 1.0) * (a + m2)),
                          -(a + m) * (a + b + m) * x / ((a + m2) * (a + m2 + 1.0))):
            d = 1.0 + numerator * d
            d = 1.0 / (d if abs(d) > tiny else tiny)
            c = 1.0 + numerator / c
            c = c if abs(c) > tiny else tiny
            h *= d * c
        if abs(d * c - 1.0) < 1e-15:
            break
    return h


def _incomplete_beta(a, b, x):
    """Regularized incomplete beta I_x(a, b) for 0 <= x <= 1."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                     + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def student_t_cdf(t, df):
    """Student t cumulative distribution (stdlib only)."""
    tail = 0.5 * _incomplete_beta(df / 2.0, 0.5, df / (df + t * t))
    return 1.0 - tail if t >= 0 else tail


def student_t_quantile(probability, df):
    """Inverse of :func:`student_t_cdf` by bisection (probability in (0, 1))."""
    if not 0.0 < probability < 1.0 or df <= 0:
        raise ValueError("probability must lie in (0, 1) and df be positive")
    low, high = -1e6, 1e6
    for _ in range(200):
        middle = 0.5 * (low + high)
        if student_t_cdf(middle, df) < probability:
            low = middle
        else:
            high = middle
    return 0.5 * (low + high)


def t_interval(values, *, alpha=0.05):
    """Mean with a two-sided Student-t interval over the values (n - 1 degrees of freedom).

    The parametric companion of :func:`paired_bootstrap` for small n (T64): with
    n = 4 symbol-days the percentile bootstrap is too narrow, the t interval is
    not. Also returns the two-sided t-test p-value of mean = 0. NaN bounds for n < 2.
    """
    d = np.asarray(values, dtype=np.float64)
    n = int(d.size)
    if n == 0:
        raise ValueError("no values")
    mean = float(d.mean())
    if n < 2:
        return {"n": n, "mean": mean, "t_ci95_low": float("nan"),
                "t_ci95_high": float("nan"), "p_t": float("nan")}
    se = float(d.std(ddof=1)) / math.sqrt(n)
    critical = student_t_quantile(1.0 - alpha / 2.0, n - 1)
    if se == 0.0:
        p = 1.0 if mean == 0.0 else 0.0
    else:
        p = 2.0 * (1.0 - student_t_cdf(abs(mean) / se, n - 1))
    return {"n": n, "mean": mean, "t_ci95_low": mean - critical * se,
            "t_ci95_high": mean + critical * se, "p_t": float(min(1.0, max(0.0, p)))}


def paired_test(a, b, *, resamples=10000, seed=DEFAULT_SEED):
    """Run both tests on per-symbol-day values a and b (difference is a - b)."""
    if len(a) != len(b):
        raise ValueError("paired sequences must have equal length")
    diffs = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    if not np.all(np.isfinite(diffs)):
        raise ValueError("non-finite paired difference")
    out = paired_bootstrap(diffs, resamples=resamples, seed=seed)
    out.update(sign_flip_test(diffs, seed=seed))
    out["positive_pairs"] = int(np.sum(diffs > 0))
    out["negative_pairs"] = int(np.sum(diffs < 0))
    out["can_reach_p_below_0.05"] = bool(math.isfinite(out["min_attainable_p"])
                                         and out["min_attainable_p"] < 0.05)
    return out

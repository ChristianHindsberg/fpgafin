"""Teacher, INT8 students, the posting policy, and the latency-to-value curve.

All models see the same INT8 feature vector (``contract_itch.quantize_features``).
The teacher is a gradient-boosted pair fitted on observable labels at the
reference cell; two deployable students distill its outputs:

* a dense MLP exported through ``src.deployment.mlp`` with input scale 1;
* a shallow tree ensemble exported through ``src.deployment.tree``.

The posting policy is the same integer rule for every model:
``post iff fill_q * (rebate_q - markout_q) > threshold`` on the two INT8 head
outputs, so the CPU, the serial and pipelined MLP, and the tree make
identical decisions whenever their head outputs agree. ``threshold`` is
chosen on validation data only.
"""

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.metrics import brier_score_loss, mean_absolute_error
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import StandardScaler

from ..data.l3_book import FEATURE_NAMES
from ..deployment.mlp import export_int8_student, integer_student_batch
from ..deployment.tree import export_tree_student, tree_student_batch
from .contract_itch import INT8_MAX, MAKER_REBATE
from .itch_dataset import realized_value_half, training_labels
from .paired_tests import paired_test

FILL_SCALE = 1.0 / INT8_MAX          # INT8 fill output: probability * 127
# Markout INT8 scale: this quantile of |markout| maps to 127; the floor avoids a zero scale.
MARKOUT_CLIP_QUANTILE = 0.999
MARKOUT_SCALE_FLOOR = 1e-9


def split_arrays(datasets, shifts):
    """Concatenate symbol-day datasets into model-ready arrays."""
    from .contract_itch import quantize_features
    x = np.concatenate([quantize_features(d["raw_features"], shifts) for d in datasets])
    labels = [training_labels(d) for d in datasets]
    return {
        "x": x,
        "filled": np.concatenate([value[0] for value in labels]),
        "fill_observed": np.concatenate([value[1] for value in labels]),
        "markout": np.concatenate([value[2] for value in labels]),
        "markout_observed": np.concatenate([value[3] for value in labels]),
        "group": np.concatenate([np.full(d["raw_features"].shape[0], index)
                                 for index, d in enumerate(datasets)]),
    }


def fit_teacher(train, *, seed=17, max_iter=200):
    x = train["x"].astype(np.float64)
    fill = HistGradientBoostingClassifier(max_iter=max_iter, learning_rate=0.08,
                                          max_leaf_nodes=31, random_state=seed)
    fill.fit(x[train["fill_observed"]], train["filled"][train["fill_observed"]])
    marked = train["markout_observed"]
    markout = HistGradientBoostingRegressor(max_iter=max_iter, learning_rate=0.08,
                                            max_leaf_nodes=31, loss="absolute_error",
                                            random_state=seed + 1)
    markout.fit(x[marked], train["markout"][marked])
    return {"fill": fill, "markout": markout}


def teacher_predict(teacher, x):
    x = np.asarray(x, dtype=np.float64)
    probability = teacher["fill"].predict_proba(x)
    classes = list(teacher["fill"].classes_)
    fill = probability[:, classes.index(True)] if True in classes else np.zeros(len(x))
    return fill, teacher["markout"].predict(x)


VALUE_TEACHER_KINDS = ("classifier", "regressor")


def fit_value_teacher(train, *, kind, seed=41, max_iter=200):
    """Single-head teacher fitted directly on the realized value at the reference cell.

    ``train`` needs ``value``, the reference-cell value per candidate
    (``realized_value_half`` at the reference latency and bound, half-unit
    shares). Rows are those whose fill label is observed; unfilled ones carry
    value 0. ``classifier`` learns ``value > 0``; ``regressor`` learns the value
    itself with absolute-error loss, as the markout head does. Same INT8
    features and gradient-boosting settings as ``fit_teacher``. Research only:
    no student distills it and it is not part of the ``itch-v1`` contract.
    """
    if kind not in VALUE_TEACHER_KINDS:
        raise ValueError(f"kind must be one of {VALUE_TEACHER_KINDS}, not {kind!r}")
    observed = train["fill_observed"]
    x = train["x"].astype(np.float64)[observed]
    value = np.asarray(train["value"], dtype=np.float64)[observed]
    options = {"max_iter": max_iter, "learning_rate": 0.08, "max_leaf_nodes": 31,
               "random_state": seed}
    if kind == "classifier":
        model = HistGradientBoostingClassifier(**options).fit(x, value > 0)
    else:
        model = HistGradientBoostingRegressor(loss="absolute_error", **options).fit(x, value)
    return {"kind": kind, "model": model}


def value_teacher_score(value_teacher, x):
    """Ranking score of a value teacher: P(value > 0) or the predicted value."""
    x = np.asarray(x, dtype=np.float64)
    model = value_teacher["model"]
    if value_teacher["kind"] == "regressor":
        return model.predict(x)
    classes = list(model.classes_)
    return model.predict_proba(x)[:, classes.index(True)] if True in classes \
        else np.zeros(len(x))


def fit_logistic(train):
    """Linear baseline on the same INT8 features."""
    x = train["x"].astype(np.float64)
    scaler = StandardScaler().fit(x)
    fill = LogisticRegression(max_iter=500).fit(
        scaler.transform(x[train["fill_observed"]]), train["filled"][train["fill_observed"]])
    marked = train["markout_observed"]
    markout = LinearRegression().fit(scaler.transform(x[marked]), train["markout"][marked])
    return {"scaler": scaler, "fill": fill, "markout": markout}


def logistic_predict(model, x):
    scaled = model["scaler"].transform(np.asarray(x, dtype=np.float64))
    return model["fill"].predict_proba(scaled)[:, 1], model["markout"].predict(scaled)


def sample_rows(rows, limit, seed):
    if rows <= limit:
        return np.arange(rows)
    return np.sort(np.random.default_rng(seed).choice(rows, limit, replace=False))




def distill_mlp(teacher, train, *, hidden_layers=(16, 8), seed=23, max_iter=300,
                limit=200_000):
    """Distill both teacher heads into an INT8 MLP student and export it."""
    index = sample_rows(len(train["x"]), limit, seed)
    x = train["x"][index].astype(np.float64)
    fill, markout = teacher_predict(teacher, x)
    scaler = StandardScaler().fit(x)
    scaled = scaler.transform(x)
    student = {
        "kind": "student",
        "feature_names": FEATURE_NAMES,
        "scaler": scaler,
        "fill_head": MLPRegressor(hidden_layer_sizes=hidden_layers, random_state=seed,
                                  max_iter=max_iter, solver="lbfgs").fit(scaled, fill),
        "markout_head": MLPRegressor(hidden_layer_sizes=hidden_layers,
                                     random_state=seed + 1, max_iter=max_iter,
                                     solver="lbfgs").fit(scaled, markout),
    }
    calibration = [{"features": {"names": list(FEATURE_NAMES), "vector": row.tolist()}}
                   for row in x[sample_rows(len(x), 20_000, seed + 2)]]
    artifact = export_int8_student(student, calibration, input_scale=1.0)
    return student, artifact


def distill_tree(teacher, train, *, max_iter=32, max_depth=4, seed=29, limit=400_000):
    """Distill both heads into shallow integer trees and export them."""
    index = sample_rows(len(train["x"]), limit, seed)
    x = train["x"][index].astype(np.float64)
    fill, markout = teacher_predict(teacher, x)
    options = {"max_iter": max_iter, "max_depth": max_depth, "learning_rate": 0.2,
               "max_leaf_nodes": 1 << max_depth, "random_state": seed}
    fill_tree = HistGradientBoostingRegressor(**options).fit(x, fill)
    markout_tree = HistGradientBoostingRegressor(**options).fit(x, markout)
    markout_scale = max(float(np.quantile(np.abs(markout), MARKOUT_CLIP_QUANTILE)),
                        MARKOUT_SCALE_FLOOR) / INT8_MAX
    artifact = export_tree_student(fill_tree, markout_tree, FEATURE_NAMES,
                                   fill_scale=FILL_SCALE, markout_scale=markout_scale)
    return {"fill": fill_tree, "markout": markout_tree}, artifact


def posting_masks(scores, thresholds, reference_value, fractions=(0.05, 0.10, 0.25)):
    """Posting decisions of the frozen rules over one pooled group of candidates.

    ``scores`` maps model name to its score per candidate; ``thresholds`` maps
    model name to its frozen posting threshold; ``reference_value`` is the
    realized value at the reference cell (the oracle posts where it is positive).
    Top-fraction cuts follow ``itch_train._ranking``: ``score >= quantile(1 - f)``
    (ties at the cut are all posted). Returns ``{policy name: bool mask}``.
    """
    size = len(reference_value)
    masks = {"always_post": np.ones(size, dtype=bool)}
    for name, score in scores.items():
        score = np.asarray(score)
        for fraction in fractions:
            cut = np.quantile(score, 1 - fraction)
            masks[f"{name}_top{int(round(fraction * 100))}"] = score >= cut
        masks[f"{name}_threshold"] = score > thresholds[name]
    masks["oracle"] = np.asarray(reference_value) > 0
    return masks


def mlp_heads(artifact, x):
    """INT8 head outputs of the exported MLP (exact integer reference)."""
    return integer_student_batch(artifact, x)


def tree_heads(artifact, x):
    """INT8 head outputs of the exported tree ensemble (exact integer reference)."""
    return tree_student_batch(artifact, x)


def head_scales(artifact):
    heads = artifact["heads"]
    return (float(heads["fill_probability"]["output_scale"]),
            float(heads["conditional_markout_bps"]["output_scale"]))


def integer_score(heads, scales):
    """``fill_q * (rebate_q - markout_q)`` in INT8 output units.

    ``rebate_q`` is the per-share rebate in half units expressed on the
    markout head's INT8 scale, rounded once at export.
    """
    rebate_q = int(round(2 * MAKER_REBATE / scales[1]))
    return heads[:, 0].astype(np.int64) * (rebate_q - heads[:, 1].astype(np.int64)), rebate_q


def real_score(fill, markout):
    return np.asarray(fill) * (2 * MAKER_REBATE - np.asarray(markout))


def choose_threshold(score, value):
    """Threshold maximizing total realized value on validation data.

    The policy posts when ``score > threshold``. Cuts are only placed between
    distinct scores, so tied candidates are always treated alike; posting
    nothing is allowed. For integer scores the threshold is an integer.
    """
    score = np.asarray(score)
    if not len(score):
        return 0
    order = np.argsort(-score, kind="stable")
    ordered = score[order]
    cumulative = np.concatenate([[0], np.cumsum(np.asarray(value)[order])])
    cuts = ([0] + [k for k in range(1, len(ordered)) if ordered[k - 1] != ordered[k]]
            + [len(ordered)])
    best = max(cuts, key=lambda k: (cumulative[k], -k))
    if best == 0:
        return ordered[0]
    integer = np.issubdtype(score.dtype, np.integer)
    if best == len(ordered):
        return ordered[-1] - 1 if integer else np.nextafter(ordered[-1], -np.inf)
    return ordered[best] if integer else (ordered[best - 1] + ordered[best]) / 2


def curve(datasets, decisions, *, latencies=None):
    """Value of a fixed posting decision vector across the grid, per symbol-day.

    Returns ``{latency_ns: {bound: {...}}}`` with the total, the mean value per
    posted order, the number posted and filled, and a symbol-day 95% interval
    of the per-decision value (half price units * shares per candidate).
    """
    lat = datasets[0]["latencies_ns"] if latencies is None else latencies
    result = {}
    start = 0
    spans = []
    for dataset in datasets:
        end = start + dataset["raw_features"].shape[0]
        spans.append((start, end))
        start = end
    for li, latency in enumerate(lat):
        cell = {}
        for bound, name in enumerate(("optimistic", "pessimistic")):
            per_group, posted, fills = [], 0, 0
            total = 0
            for dataset, (lo, hi) in zip(datasets, spans):
                mask = decisions[lo:hi]
                value = realized_value_half(dataset, li, bound)
                total += int(value[mask].sum())
                posted += int(mask.sum())
                fills += int((dataset["filled"][:, li, bound, -1][mask] > 0).sum())
                per_group.append(float(value[mask].sum()) / max(1, hi - lo))
            groups = np.asarray(per_group)
            half_width = 1.96 * groups.std(ddof=1) / np.sqrt(len(groups)) \
                if len(groups) > 1 else float("nan")
            cell[name] = {"total_value_half_shares": total, "posted": posted,
                          "filled": fills,
                          "value_per_candidate_mean": float(groups.mean()),
                          "value_per_candidate_ci95": float(half_width)}
        result[int(latency)] = cell
    return result


def prediction_metrics(fill, markout, split):
    observed = split["fill_observed"]
    marked = split["markout_observed"]
    metrics = {"fill_observed": int(observed.sum()), "markout_observed": int(marked.sum()),
               "fill_rate": float(split["filled"][observed].mean()) if observed.any()
               else float("nan")}
    if observed.any():
        metrics["brier"] = float(brier_score_loss(split["filled"][observed],
                                                  np.clip(fill[observed], 0, 1)))
        base = split["filled"][observed].mean()
        metrics["brier_climatology"] = float(brier_score_loss(
            split["filled"][observed], np.full(observed.sum(), base)))
    if marked.any():
        metrics["markout_mae_half"] = float(mean_absolute_error(split["markout"][marked],
                                                                markout[marked]))
        metrics["markout_mae_median_baseline"] = float(mean_absolute_error(
            split["markout"][marked],
            np.full(marked.sum(), np.median(split["markout"][marked]))))
    return metrics


def symbol_day_keys(datasets):
    """``[[symbol, day], ...]`` in dataset order, the key of every per-symbol-day list."""
    return [[str(d["symbol"]), str(d["day"])] for d in datasets]


def per_symbol_day_prediction(datasets, fill, markout, split):
    """Brier of a model and of climatology on each symbol-day (the paired-test input).

    Same arithmetic as ``prediction_metrics`` restricted to one symbol-day.
    Symbol-days with no observed fill are left out of ``keys`` and the lists.
    """
    keys = symbol_day_keys(datasets)
    out = {"keys": [], "brier": [], "brier_climatology": []}
    for index, key in enumerate(keys):
        mask = split["group"] == index
        part = {name: value[mask] for name, value in split.items()}
        metrics = prediction_metrics(fill[mask], markout[mask], part)
        if "brier" in metrics:
            out["keys"].append(key)
            out["brier"].append(metrics["brier"])
            out["brier_climatology"].append(metrics["brier_climatology"])
    return out


def per_symbol_day_ranking(datasets, mask, latency_index, bound):
    """Per-symbol-day value per candidate of a posting mask, and of a random post at its rate.

    ``random_same_rate`` is the pooled posted fraction times the always-post
    value of the same symbol-day. Both use the same normalisation as ``curve``
    (sum of value over posted candidates divided by the day's candidates).
    """
    fraction = float(np.mean(mask))
    start, value, random_value = 0, [], []
    for dataset in datasets:
        end = start + dataset["raw_features"].shape[0]
        realized = realized_value_half(dataset, latency_index, bound)
        rows = max(1, end - start)
        value.append(float(realized[mask[start:end]].sum()) / rows)
        random_value.append(fraction * float(realized.sum()) / rows)
        start = end
    latency_ns = int(datasets[0]["latencies_ns"][latency_index])
    return {"keys": symbol_day_keys(datasets), "latency_ns": latency_ns,
            "bound": ("optimistic", "pessimistic")[bound],
            "value": value, "random_same_rate": random_value}


def ranking_differences(ranking, models, *, baseline="teacher"):
    """Paired per-symbol-day difference in top-fraction value, each model minus ``baseline``.

    ``ranking`` is one split's ``_ranking`` output with ``per_symbol_day``
    lists (reference latency, pessimistic bound). For every model and ranking
    fraction this returns the ``paired_tests.paired_test`` result (mean
    difference, 95% bootstrap interval over symbol-days, bootstrap and
    sign-flip p) plus the posted fractions of both arms. Units are half price(4)
    units times shares per candidate, as in ``curve``.
    """
    out = {}
    for model in models:
        rows = {}
        for fraction, cell in ranking[model].items():
            a = cell["per_symbol_day"]
            b = ranking[baseline][fraction]["per_symbol_day"]
            if a["keys"] != b["keys"]:
                raise ValueError("ranking arms cover different symbol-days")
            rows[fraction] = {"baseline": baseline, "latency_ns": a["latency_ns"],
                              "bound": a["bound"],
                              "posted_fraction": cell["posted_fraction"],
                              "baseline_posted_fraction":
                                  ranking[baseline][fraction]["posted_fraction"],
                              **paired_test(a["value"], b["value"])}
        out[model] = rows
    return out


RANKING_FRACTIONS = (0.01, 0.05, 0.10, 0.25, 0.50)  # top-score fractions posted in the ranking
REFERENCE_LATENCY_NS = 1_000  # latency at which thresholds and the oracle reference are set

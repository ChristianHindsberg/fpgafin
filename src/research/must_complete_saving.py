"""A model trained on the must-complete saving label, used as a post-vs-take-now rule (T62).

The must-complete report scored candidates with the frozen Gate A models. This module
fits a model directly on the per-candidate saving of posting then taking over
taking now (``must_complete.saving_half`` at the reference cell,
``REFERENCE_LATENCY_NS`` and ``REFERENCE_BOUND``), distils it into a single-head
INT8 tree with the existing tree export, and decides the pre-registered
hypothesis H1 from per-symbol-day values.

* Teacher: ``HistGradientBoostingRegressor`` with the Gate A teacher's settings
  (``itch_models.fit_teacher``), squared-error loss, so it estimates the mean
  saving and "post iff predicted saving > 0" is the expected-saving rule.
  Rows are the candidates covered at the reference cell (a rejected candidate
  is covered with saving 0; an uncovered one is left out).
* Student: one shallow integer tree head (``deployment.tree.export_tree_head``)
  distilled from the teacher's predictions, exactly as ``itch_models.distill_tree``
  distils each Gate A head; its INT8 output is the score.
* Policies: ``<model>_zero`` posts iff the score is above 0;
  ``<model>_threshold`` posts iff it is above the threshold chosen on the
  validation day; ``<model>_top<k>`` posts the top ``k``% by score (pooled, ties
  posted, as ``itch_models.posting_masks``).

Research only: nothing here is part of the ``itch-v1`` contract or the deployed
bundle. Plain values in and out; file I/O lives in ``src/commands/itch_must_complete.py``.
"""

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor

from ..data.l3_book import FEATURE_NAMES
from ..deployment.bundle import HEAD_ORDER
from ..deployment.tree import (
    SOURCE_SCHEMA,
    export_tree_head,
    tree_student_batch,
    validate_tree_artifact,
)
from .contract_itch import INT8_MAX
from .itch_models import posting_masks, sample_rows
from .paired_tests import paired_test, t_interval
from .sim_fidelity import fee_adjusted

SCHEMA = "itch-must-complete-saving-v1"
TEACHER = "saving_teacher"
STUDENT = "saving_tree_int8"
# Fractions posted by the top-score variants. Always-post is the baseline, so the
# useful variants skip the worst candidates rather than post a small top slice.
SAVING_FRACTIONS = (0.25, 0.50, 0.75, 0.90)
OUTPUT_CLIP_QUANTILE = 0.999      # this quantile of |teacher saving| maps to INT8 127
OUTPUT_SCALE_FLOOR = 1e-9
# Pre-registered H1 criteria (docs/preregistrations/T62-must-complete-saving-model.md).
PRIMARY_SUFFIX = "_zero"
HELD_OUT_MIN_POSITIVE = 3
STUDENT_MIN_RETENTION = 0.70


def reference_cell(saving_half, uncovered, latency_index, bound):
    """Saving label and coverage at one cell of a ``build_must_complete_day`` result."""
    saving = np.asarray(saving_half)[:, latency_index, bound].astype(np.int64)
    covered = ~np.asarray(uncovered, dtype=bool)[:, latency_index, bound]
    return saving, covered


def training_arrays(parts):
    """Concatenate symbol-days into model-ready arrays.

    ``parts`` is a sequence of dicts with ``x`` (quantized INT8 features),
    ``saving`` and ``covered`` (from :func:`reference_cell`). Returns ``x``,
    ``saving``, ``covered`` and ``group`` (the index of the symbol-day).
    """
    return {
        "x": np.concatenate([np.asarray(p["x"]) for p in parts]),
        "saving": np.concatenate([np.asarray(p["saving"], dtype=np.int64) for p in parts]),
        "covered": np.concatenate([np.asarray(p["covered"], dtype=bool) for p in parts]),
        "group": np.concatenate([np.full(len(p["saving"]), index)
                                 for index, p in enumerate(parts)]),
    }


def fit_saving_teacher(train, *, seed=43, max_iter=200):
    """Gradient-boosted regressor of the reference-cell saving on covered rows."""
    covered = np.asarray(train["covered"], dtype=bool)
    if not covered.any():
        raise ValueError("no covered training rows")
    x = np.asarray(train["x"], dtype=np.float64)[covered]
    y = np.asarray(train["saving"], dtype=np.float64)[covered]
    model = HistGradientBoostingRegressor(max_iter=max_iter, learning_rate=0.08,
                                          max_leaf_nodes=31, loss="squared_error",
                                          random_state=seed)
    return model.fit(x, y)


def saving_teacher_score(teacher, x):
    """Predicted saving (half price(4) units x shares) per candidate."""
    return teacher.predict(np.asarray(x, dtype=np.float64))




def distill_saving_tree(teacher, train, *, max_iter=32, max_depth=4, seed=31,
                        limit=400_000, output_shift=8, feature_names=FEATURE_NAMES):
    """Distil the teacher into one shallow integer tree head (``distill_tree``'s settings).

    The sample is drawn from the covered training rows. The INT8 output scale
    maps the ``OUTPUT_CLIP_QUANTILE`` of the teacher's absolute prediction to
    127. Returns ``(fitted_tree, artifact)``; the artifact holds one head in
    the ``fpgafin-int8-tree-v1`` head format plus the feature names (the 20
    itch-v1 features by default; T68 passes the 66 extended names).
    """
    rows = np.flatnonzero(np.asarray(train["covered"], dtype=bool))
    index = rows[sample_rows(len(rows), limit, seed)]
    x = np.asarray(train["x"], dtype=np.float64)[index]
    target = saving_teacher_score(teacher, x)
    tree = HistGradientBoostingRegressor(max_iter=max_iter, max_depth=max_depth,
                                         learning_rate=0.2, max_leaf_nodes=1 << max_depth,
                                         random_state=seed).fit(x, target)
    scale = max(float(np.quantile(np.abs(target), OUTPUT_CLIP_QUANTILE)),
                OUTPUT_SCALE_FLOOR) / INT8_MAX
    head = export_tree_head(tree, output_scale=scale, output_shift=output_shift)
    if x.shape[1] != len(feature_names):
        raise ValueError(f"{x.shape[1]} feature columns, {len(feature_names)} names")
    artifact = {"schema": SCHEMA, "feature_names": list(feature_names),
                "input": "signed_int8_saturating", "output": "saving_half_shares",
                "head": head}
    two_slot_artifact(artifact)   # validates depth, node and accumulator bounds
    return tree, artifact


def two_slot_artifact(artifact):
    """The single head in both slots of a tree artifact, so the existing tooling can check it."""
    wrapped = {"schema_version": SOURCE_SCHEMA, "feature_names": artifact["feature_names"],
               "heads": {name: artifact["head"] for name in HEAD_ORDER}}
    validate_tree_artifact(wrapped, check_hash=False)
    return wrapped




def saving_tree_score(artifact, x):
    """Exact INT8 output of the saving tree (``tree_student_batch`` on the head)."""
    return tree_student_batch(two_slot_artifact(artifact), x)[:, 0].astype(np.int64)


def saving_policy_masks(scores, thresholds, reference_saving, fractions=SAVING_FRACTIONS):
    """Posting masks over one pooled group: frozen-threshold, zero-rule and top fractions.

    Returns ``posting_masks``'s policies (``always_post``, ``oracle``,
    ``<name>_top<k>``, ``<name>_threshold``) plus ``never_post`` and
    ``<name>_zero`` (post iff the score is above 0).
    """
    masks = posting_masks(scores, thresholds, reference_saving, fractions=fractions)
    for name, score in scores.items():
        masks[f"{name}{PRIMARY_SUFFIX}"] = np.asarray(score) > 0
    masks["never_post"] = np.zeros(len(reference_saving), dtype=bool)
    return masks


def regime_saving(saving, filled, covered, taker2, rebate2):
    """Saving under a (taker, rebate) regime, 0 where uncovered (T65).

    ``sim_fidelity.fee_adjusted`` elementwise: each filled share avoids the
    taker fee and earns the rebate, so the saving moves by
    ``filled * ((taker2 + rebate2) - 100)`` half units. Exact in integers.
    """
    adjusted = fee_adjusted(np.asarray(saving, dtype=np.int64),
                            np.asarray(filled, dtype=np.int64), taker2, rebate2)
    return np.where(np.asarray(covered, dtype=bool), adjusted, 0)


def gain_decomposition(saving, covered, mask):
    """Where a rule's gain over always-post comes from, one symbol-day and one cell (T65).

    Per covered candidate: ``posted_saving`` is the rule's own saving (from the
    candidates it posts); ``avoided_loss`` is what taking now saves on the
    candidates it takes whose saving was negative; ``forgone_saving`` is what it
    gives up on the candidates it takes whose saving was positive. The gain over
    always-post is exactly ``avoided_loss - forgone_saving``.
    """
    saving = np.asarray(saving, dtype=np.int64)
    covered = np.asarray(covered, dtype=bool)
    mask = np.asarray(mask, dtype=bool)
    rows = max(int(covered.sum()), 1)
    taken = ~mask & covered
    return {"post_rate": float((mask & covered).sum()) / rows,
            "posted_saving": float(saving[mask & covered].sum()) / rows,
            "avoided_loss": float(-saving[taken & (saving < 0)].sum()) / rows,
            "forgone_saving": float(saving[taken & (saving > 0)].sum()) / rows,
            "gain": float(-saving[taken].sum()) / rows}


def gain_check(seen_diffs, held_out_diffs, *, held_out_at_least=HELD_OUT_MIN_POSITIVE,
               resamples=10000):
    """T65 prediction for one scenario: seen t interval above zero, held-out sign count.

    Arguments are per-symbol-day differences (rule minus always-post). Returns
    the paired tests, the t intervals and ``passes`` (seen mean > 0, seen t
    interval excludes zero, at least ``held_out_at_least`` positive held-out
    symbol-days) and ``refutes`` (seen mean <= 0).
    """
    seen = np.asarray(seen_diffs, dtype=np.float64)
    held = np.asarray(held_out_diffs, dtype=np.float64)
    zeros_seen, zeros_held = np.zeros(seen.size), np.zeros(held.size)
    out = {"seen": {**paired_test(seen, zeros_seen, resamples=resamples), **t_interval(seen)},
           "held_out": ({**paired_test(held, zeros_held, resamples=resamples),
                         **t_interval(held)} if held.size else {})}
    positive = int((held > 0).sum())
    out["held_out_positive"] = positive
    out["passes"] = bool(seen.mean() > 0 and out["seen"]["t_ci95_low"] > 0
                         and positive >= held_out_at_least)
    out["refutes"] = bool(seen.mean() <= 0)
    return out


def gain_tests(per_symbol_day, policies, *, baseline="always_post", resamples=10000):
    """Paired test of each policy minus ``baseline`` over the same symbol-days.

    ``per_symbol_day`` maps policy name to its per-symbol-day saving per
    candidate (one cell). Returns ``{policy: paired_test result}``.
    """
    base = per_symbol_day[baseline]
    return {name: paired_test(per_symbol_day[name], base, resamples=resamples)
            for name in policies}


def h1_verdict(seen, held_out, *, teacher=TEACHER, student=STUDENT, resamples=10000):
    """Decide the pre-registered H1 from per-symbol-day savings at the reference cell.

    ``seen`` and ``held_out`` map policy name to per-symbol-day saving per
    candidate (``always_post`` and the two ``_zero`` policies are required;
    ``held_out`` may be empty). Confirmed iff on seen symbols the teacher's
    zero-rule minus always-post is positive with a 95% band above zero, it is
    positive on at least ``HELD_OUT_MIN_POSITIVE`` held-out symbol-days, and the
    student keeps at least ``STUDENT_MIN_RETENTION`` of the teacher's seen gain.
    Refuted iff the seen mean difference is <= 0. Otherwise inconclusive.
    """
    primary, secondary = f"{teacher}{PRIMARY_SUFFIX}", f"{student}{PRIMARY_SUFFIX}"
    seen_tests = gain_tests(seen, [primary, secondary], resamples=resamples)
    teacher_gain = seen_tests[primary]["mean_diff"]
    student_gain = seen_tests[secondary]["mean_diff"]
    retention = student_gain / teacher_gain if teacher_gain > 0 else None
    held = {}
    if held_out:
        held = gain_tests(held_out, [primary, secondary], resamples=resamples)
    held_positive = held[primary]["positive_pairs"] if held else 0
    criteria = {
        "seen_mean_positive": teacher_gain > 0,
        "seen_ci95_excludes_zero": seen_tests[primary]["ci95_low"] > 0,
        "held_out_positive_symbol_days": held_positive,
        "held_out_symbol_days": held[primary]["n"] if held else 0,
        "held_out_at_least": HELD_OUT_MIN_POSITIVE,
        "held_out_ok": held_positive >= HELD_OUT_MIN_POSITIVE,
        "student_retention": retention,
        "student_retention_at_least": STUDENT_MIN_RETENTION,
        "student_ok": retention is not None and retention >= STUDENT_MIN_RETENTION,
    }
    if teacher_gain <= 0:
        status = "refuted"
    elif (criteria["seen_ci95_excludes_zero"] and criteria["held_out_ok"]
          and criteria["student_ok"]):
        status = "confirmed"
    else:
        status = "inconclusive"
    return {"status": status, "primary_policy": primary, "student_policy": secondary,
            "baseline": "always_post", "criteria": criteria,
            "seen": seen_tests, "held_out": held}

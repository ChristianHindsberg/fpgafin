---
id: T75
title: Is the saving result the method or the fit? Train on 2019-2021, test on 2025-2026
depends: T74
---

# T75: The saving method fitted on another era

**Question.** If the T65 pipeline is fitted on 2019-2021 days instead of the 2025-12 week, does the
resulting model still beat always-post on 2025-12-12 and the 2026 days?

**Why.** Every saving result so far scores one fit, trained on three days of 2025-12. Its biggest
open limit is "one training week": the result could belong to that fit rather than to the method.
- Fitting the same pipeline on a different era and testing it on the original era's test days
  separates the two.
- No model trained on 2019-2021 has been scored on these test days. The test days were never
  training data for it.

## Pre-registration (written 2026-10-28, before any T75 model is fitted)

### Data

- **Training days (8):** 2019-01-30, 2019-03-27, 2019-07-30, 2019-08-30, 2019-10-18, 2019-10-30,
  2019-12-30, 2020-01-30.
- **Validation days (2):** 2021-07-13, 2021-08-13.
- **Components.** All ten days' F2+F4 components already exist (T66, T70, T72); they are linked,
  not rebuilt.
- **Symbols.** The seen v1 symbols present on each day (in practice CETX, INTC and TQQQ on every
  day, SMCI and SOFI on some). The held-out v1 symbols (FULC, RGTI, SOXL, WVE) stay out of
  training, as in T65.
  - `--allow-missing-symbols` fits on the symbol-days present and records them in
    `models/fits.json`.
- **Split file.** `manifests/itch-split-t75-era.json`.

### Model

- `itch_saving_fidelity train`, unchanged, with the T65 settings and the itch-v1 feature shifts.
  - It fits `f2f4__contract` (the primary) and `f2f4__cap10_rebate8` (needed by the models stage).
- The models are copied and hashed by `itch_saving_oot models`. The report checks them with
  `--model-pin recorded`, because they are not the frozen T65 fits.

### Test (fixed now)

- **Days:** 2025-12-12, 2026-05-15, 2026-05-18, 2026-06-12. The report registers this day set as
  `T75`.
- **Symbols:** T70's primary set, the v1 universe symbols present that day.
- **Scenario:** `short_k0.5` (F2+F4, contract fees, 1 µs pessimistic, shortfall-priced walks, a
  0.5-tick haircut).
- **Statistic:** the gain of the zero rule over always-post. The day mean is the equal-weight mean
  over the day's primary symbol-days.
- **Confirmed** iff the mean of the day means is > 0 and at least 3 of the 4 days are positive.
- **Refuted** iff the mean of the day means is ≤ 0.
- **Not confirmed** otherwise.

### Descriptive (not part of the verdict)

- The frozen T65 model on the same four days and scenario. It is favoured on 2025-12-12, which
  directly follows its training days.
- The INT8 tree, and every extracted symbol.

### Prediction, stated now

Confirmed, with a smaller gain than the frozen T65 model's. The training symbols are few, and the
2019-2021 market differs from 2025-2026.

## Run

In `results/t75-era/`:
1. Link the ten days' components.
2. `train --split manifests/itch-split-t75-era.json --allow-missing-symbols` for the two fits.
3. Run `itch_saving_oot models` into the test folder.
4. Link the test days' components and run the fresh `day` stage on them.
5. `itch_saving_fresh report --model-pin recorded`, with the four test days.

Then run the same report with the frozen models (`--model-pin frozen-t65`, marked exploratory) for
the comparison.

**Fixed after this point.** After any T75 model is fitted, do not change the days, symbols, settings, scenario or
the verdict rule.

## Results

**Run.** 2026-10-28 at the pre-registration commit `e603d4e`
(`results/t75-era/run.sh`).
- **Fit.** Trained on 25 symbol-days (CETX, INTC, SMCI and TQQQ on the eight days) and validated on
  10 (SOFI added).
- **Validation.** The zero rule gains 2,799 per covered candidate against always-post's 2,037.
- **Test data.** All 64 test symbol-days were scored and none excluded. CETX on the two 2026-05 days
  has real short walks under shortfall pricing (after the T74 fix).

**Verdict: confirmed.** Era-fitted teacher, zero rule, `short_k0.5`:

| Day | Era model (T75) | INT8 tree | Frozen T65 model (descriptive) |
|---|---:|---:|---:|
| 2025-12-12 | +921 | +512 | +1,408 |
| 2026-05-15 | +504 | +239 | +906 |
| 2026-05-18 | +667 | +427 | +1,141 |
| 2026-06-12 | +682 | +429 | +2,916 |
| **Mean of day means** | **+693**, t [420, 967] | +402 [218, 586] | +1,593 [151, 3,034] |
| Positive symbol-days | 54 of 64 | 55 of 64 | 57 of 64 |
| Median, weighted | +418, +442 | +333, +339 | +689, +1,235 |

- **Days.** 4 of 4 days are positive, and the day-level interval is far from zero.
- **Without CETX** the era model gains +669 [378, 959].
- **The prediction holds.** The era model is confirmed, with about 40% of the frozen model's mean.
  The frozen model gains most on 2026-06-12, and on 2025-12-12, the day after its training week.
- **Consistency.** The era model's gain is steadier across days (+504 to +921) than the frozen
  model's (+906 to +2,916).

**Reading.**
- The saving edge is the method's, not one fit's. Fitted on four symbols over 2019-2020 and nothing
  later, it beats always-post on every 2025-2026 test day.
- A recent fit earns more, which is expected if the market drifts.
- This answers the "one training week" limit in the direction that matters. It remains a backtest
  on public sample data, not a profitability claim.

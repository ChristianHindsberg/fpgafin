---
id: T72
title: The frozen saving model on the last three fresh days, and a pooled seven-day test
depends: T70
---

# T72: The frozen saving model on the last three fresh days, and a pooled seven-day test

**Question.** Does the frozen T65 saving model beat always-post on the three
remaining fresh days? Over all seven fresh days, does its day-level 95%
interval exclude zero?

**Why.** T70 confirmed the model on four fresh days: every day mean was
positive, mean of day means +3,441. With only four days, though, the
day-level t interval was [−1,042, 7,924], which includes zero. The EMI
listing holds exactly three more fresh files. This card fixes their use, and
one pooled test, before any of them is downloaded.

Like T70, this is a secondary analysis next to the frozen contract. No code,
model, threshold, scenario or verdict rule changes. The T70 pipeline runs
unchanged on more days.

## Data (fixed 2026-10-28, before any download)

T70's discovery listed seven fresh files and used four. The other three are:

| File | Day | Bytes (EMI listing) | Earlier use |
|---|---|---:|---|
| `S101819-v50.txt.gz` | 2019-10-18 | 3,951,201,663 | never downloaded |
| `08302019.NASDAQ_ITCH50.gz` | 2019-08-30 | 4,075,649,457 | never downloaded |
| `01302019.NASDAQ_ITCH50.gz` | 2019-01-30 | 4,764,426,091 | race/timing study and capacity rule; never the saving model |

All three are used. No replacement exists: a day that fails a data check
(SHA-256, recorded universe, session structure or closing-price date check)
drops out and is reported. For 2019-01-30, the SHA-256 and per-day universe
must match the race study's `manifests/itch-2019-01-30.json` and
`manifests/itch-universe-2019-01-30.json`.

**Closes.** The closing-price check uses AMD, BAC, CSCO, INTC and MU, as in
T70. Their daily closes come from the same public source
(`query1.finance.yahoo.com` v8 chart API). They are fetched before the
download, into `results/t72-fresh-days/published_closes.csv`.

## Pre-registration (written 2026-10-28, before any download)

Everything below is T70's pre-registration, unchanged:
- the data path (`scripts/reproduce.sh data-extra`, role `years`);
- the primary symbol set (the v1 universe symbols present on the day) and its
  exclusions;
- the frozen T65 `f2f4__contract` models, whose hashes must equal T66's;
- the components and the T70 `day` stage;
- the scenario: F2+F4, contract fees, 1 µs pessimistic, `short_k0.5`;
- the per-symbol-day gain and the equal-weight day mean;
- the depth guard as the secondary rule;
- everything reported as descriptive.

### Test 1: the three new days (T70's rule)

The frozen teacher zero rule against always-post, on the new days that pass
the data checks.
- **Confirmed** iff both hold:
  1. the mean of the day means is > 0;
  2. the day mean is > 0 on at least 75% of the days (3 of 3, or 2 of 2 if a
     day drops out).
- **Refuted** iff the mean of the day means is ≤ 0.
- **Not confirmed** otherwise, naming the failing condition.

### Test 2: pooled over the seven fresh days (new)

All seven fresh days: T70's four and these three, less any that drop out.
The statistic is the same day mean.
- **Confirmed** iff the 95% Student-t interval over the day means has a lower
  bound > 0.
- **Refuted** iff the mean of the day means is ≤ 0.
- **Not confirmed** otherwise.
- Reported beside it, outside the verdict:
  - the number of positive days;
  - the one-sided sign-test p (7 of 7 positive gives 0.0078);
  - the same pooled numbers for the INT8 tree and for the guarded rules.

**Caveat, stated now.** Test 2 pools four days whose results are already
known (T70) with three that are not. The only new information is the three
days. The pooled interval is therefore a precision statement, not a fresh
confirmation of its own. Test 1 is the fresh test.

## Run

The exact commands are in `results/t72-fresh-days/run.sh`.

1. **Data.** `scripts/reproduce.sh data-extra` on
   `results/t72-fresh-days/extra-days.json`, with
   `CLOSES=results/t72-fresh-days/published_closes.csv`, one download queue.
2. **Test 1.** Run T70's `results/t70-fresh-days/run.sh` steps with
   `days=(2019-10-18 2019-08-30 2019-01-30)` and
   `out=results/t72-fresh-days`:
   - the `models` copy;
   - `itch_saving_fidelity day`;
   - `itch_saving_fresh day`;
   - `itch_saving_fresh report --day` for each of the three days.
3. **Test 2.** Make `results/t72-pooled` with links to T70's and T72's
   `components/`, `extras/` and `models/`. Run `itch_saving_fresh report`
   with the seven `--day` values.

**Fixed after this point.** After any download, do not change the days, the symbols, the
scenario, the guard, the model or either verdict rule.

## Results

The teacher numbers in this section are the first run. They were corrected by
[T74](T74-shortfall-pricing-bug-rerun.md); see the correction note below. Both verdicts stand.

**Run.** 2026-10-28 UTC, on the pre-registration commit `8f17529`.

**Data checks.**
- All three days were downloaded and extracted.
  - Each is confirmed by closes (4 of 4 compared: AMD, CSCO, INTC, MU) and has a full session.
  - 2019-01-30's SHA-256 (`8c97b5b1…`) and per-day universe equal the race study's.
- Scored symbol-days, all present and none excluded:
  - 2019-10-18: 21 extracted, of which 6 primary;
  - 2019-08-30: 21 extracted, 6 primary;
  - 2019-01-30: 19 extracted, 5 primary.
- The frozen model hashes equal T66's.

**Test 1, the three new days: confirmed.** Teacher zero rule, conservative scenario:

| Day | Day mean | INT8 tree |
|---|---:|---:|
| 2019-10-18 | +1,507 | +1,633 |
| 2019-08-30 | +4,653 | +4,992 |
| 2019-01-30 | +11,591 | +1,319 |

- 3 of 3 days are positive. The mean of the day means is +5,917, with t [−6,900, 18,734] (df 2).
- The median symbol-day is +1,002 and the weighted mean +895. 15 of 17 symbol-days are positive.

**Test 2, pooled over the seven fresh days: confirmed.**
- The mean of the day means is +4,502, with t over the day means **[969, 8,035]** (df 6).
- 7 of 7 days are positive: one-sided sign test p = 0.0078.
- The median symbol-day is +967 and the weighted mean +839. 39 of 44 symbol-days are positive.
- The INT8 tree: +2,957, t [961, 4,953], 7 of 7.
- The guarded rules equal the unguarded ones: the guard fired on no new candidate.

**Descriptive.**
- **CETX.** On 2019-01-30, CETX has 60 covered candidates. The teacher gains +50,053 there and
  the tree 0, which explains that day's teacher-tree gap.
- **Without CETX:** teacher +3,564, t [1,070, 6,059]; tree t [1,081, 5,807].
- **All 149 extracted symbol-days:** +1,980, t over the day means [1,076, 2,885], 142 positive.

**Correction ([T74](T74-shortfall-pricing-bug-rerun.md), 2026-10-28).** A bug in the depth walk under shortfall pricing inflated CETX
2019-01-30: teacher +50,053 over an always-post of -50,053. Rerun after the fix (`fca236f`):
- **Test 1 (new days):** +2,511, t [-2,100, 7,122], 3 of 3. Day means +1,507, +4,653, +1,373.
- **Test 2 (seven days):** +3,042, t over the day means **[900, 5,184]**, 7 of 7. Median +869,
  weighted mean +836.
- **Also:** all extracted symbols +1,596 [908, 2,285].
- **Unchanged:** the INT8 tree, the rows without CETX and every other symbol-day.
- **Verdicts:** both stay confirmed. The numbers above this note are the first run; the reports
  in `results/t72-*` are the corrected ones, with the first run in `before-fix/`.

**Status.** Both pre-registered tests are confirmed. The pooled test re-uses T70's four days, so
it is a statement of precision. It does not rest on CETX or on the teacher alone. The days are
2019-2021, and no unused fresh file remains.

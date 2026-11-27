---
id: T70
title: Confirmatory test of the frozen saving model on fresh days
depends: T66, T68
---

# T70: Confirmatory test of the frozen saving model on fresh days

**Question.** Does the frozen T65 saving model still beat always-post, under
T68's conservative execution pricing, on days that no saving-model analysis
has ever scored?

**Why.** The must-complete saving model (the frozen T65 `f2f4__contract`
teacher and INT8 tree, zero rule) has now been scored on every day whose
event files exist. T68 found that one thin symbol (CETX) wipes out
its day-level gain under shortfall pricing. Every further check on those
days adds a forking path. This card fixes one confirmatory test before any
fresh data is downloaded.

This is a secondary analysis next to the frozen contract. Nothing in the
`itch-v1` labels, dataset files, frozen models, bundle or the T62-T68 outputs
changes.

## Data discovery (2026-10-26, before any download)

The EMI listing `https://emi.nasdaq.com/ITCH/Nasdaq%20ITCH/` was re-read on
2026-10-26 (with `curl`; the directory was last modified
2026-08-06):
- **2026 and 2025.** No file beyond those already used: `itch50_05_15.gz`,
  `itch50_05_18.gz`, `S061226-v50.txt.gz` (2026), the five December 2025
  days and `S112825-v50.txt.gz`. The newest upload is from 2026-08-05.
- **2018.** Only `.md5sum` markers are listed (01302018, 03292018,
  05302018, 07302018, 08302018, 10302018, 12282018). The `.gz` files return
  HTTP 404, so no 2018 day can be used.
- **2019-2021.** Listed with sizes in `docs/DATA.md`. The `FEB 2022 Files`
  directory is empty.

**Which days are fresh.** A day is fresh if no saving-model analysis
(T62-T68) has scored it. Those analyses used the December 2025 week,
2025-11-28, 2026-05-15, 05-18, 06-12, 2019-03-27, 2019-07-30 and
2021-08-13. The fresh files are:

| File | Day | Bytes | Earlier use |
|---|---|---:|---|
| `S071321-v50.txt.gz` | 2021-07-13 | 5,996,745,270 | race/timing study and capacity rule; never the saving model |
| `01302020.NASDAQ_ITCH50.gz` | 2020-01-30 | 5,597,158,940 | as above |
| `12302019.NASDAQ_ITCH50.gz` | 2019-12-30 | 3,524,013,057 | never downloaded |
| `10302019.NASDAQ_ITCH50.gz` | 2019-10-30 | 3,872,931,242 | never downloaded |
| `S101819-v50.txt.gz` | 2019-10-18 | 3,951,201,663 | never downloaded |
| `08302019.NASDAQ_ITCH50.gz` | 2019-08-30 | 4,075,649,457 | never downloaded |
| `01302019.NASDAQ_ITCH50.gz` | 2019-01-30 | 4,764,426,091 | race/timing study and capacity rule; never the saving model |

2021-07-13, 2020-01-30 and 2019-01-30 were extracted earlier and used for
the race and capacity studies. Their event files were deleted, and T66 did not
use them. No saving number has been computed on them, so they are fresh for
this hypothesis, but not untouched data.

**Rule used to pick (fixed before download).** Order the fresh files by
trading day, newest first. Take the first four, with at most two from
2018-2019. If a chosen day cannot be downloaded, fails its SHA-256 or
recorded universe, or fails the closing-price date check, replace it with the
next file in the same order that keeps the cap. The 2019 replacements, in
order, are 2019-10-18, 2019-08-30 and 2019-01-30. A non-2019 day has no
replacement.

**The fresh days:**
1. 2021-07-13 (`S071321-v50.txt.gz`);
2. 2020-01-30 (`01302020.NASDAQ_ITCH50.gz`);
3. 2019-12-30 (`12302019.NASDAQ_ITCH50.gz`): the Monday between Christmas
   and New Year, a full but thin session;
4. 2019-10-30 (`10302019.NASDAQ_ITCH50.gz`): an FOMC announcement day.

There is no forward-in-time day. The fresh days are all older than the
training week. The test therefore checks the model across years, not
forward.

## Pre-registration (written 2026-10-26, before any download)

### Data path

Each day goes through `scripts/reproduce.sh data-extra` with the role
`years`, one file at a time:
- download, md5 and SHA-256 computed locally;
- `manifests/itch-<day>.json`. For 2021-07-13 and 2020-01-30 the recorded
  SHA-256 and per-day universe must match the race study's;
- the per-day universe (`manifests/itch-universe-<day>.json`, the v1 rule
  on that day) plus the v1 symbols present;
- the session-structure check and the closing-price check, as
  `results/date-check-extra/` did. Published closes come from the same
  public source as `results/date-check/`;
- the raw file is deleted after extraction.

### Symbols

- **Primary set.** The v1 universe symbols present on each fresh day (the
  16 of `manifests/itch-universe-v1.json` that the day has).
- A symbol-day with zero covered candidates in the reference cell
  (1 µs pessimistic) is excluded and counted.
- A day with no remaining primary symbol-day drops out of the verdict and is
  counted.

### Model and components

- **Model.** The frozen T65 `f2f4__contract` fit is copied by SHA-256 from
  `results/t65-saving-fidelity/models`. The
  hashes must equal T66's `results/t66-saving-oot/models/hashes.json`.
  - The primary policy is the teacher zero rule. The INT8 tree zero rule is
    reported beside it.
  - Nothing is refitted and no threshold is chosen.
- **Components.** T65's `day` stage (`itch_saving_fidelity day`) builds the
  components. A T70 `day` stage then does what T68's `day` stage did:
  - it replays each symbol-day again with `shortfall_ticks` 1 and checks
    that the raw features, coverage, rejection and fills equal the
    component's;
  - it also records the depth-guard flag defined below.

### Scenario and statistic

- **Scenario.** F2+F4 at contract fees, 1 µs pessimistic.
  - The take-now and the deadline take walk the displayed far side with
    T68's `shortfall_ticks` pricing.
  - Every take pays a k = 0.5 tick per share haircut. This is T68's
    `short_k0.5` scenario, the conservative one.
- **Per symbol-day.** The gain is the rule's saving per covered candidate
  minus always-post's (`must_complete.symbol_day_cell`), in half price(4)
  units × shares.
- **Day mean.** The equal-weight mean of the day's primary symbol-day
  gains.

### Primary test

The frozen teacher zero rule against always-post.
- **Confirmed** iff both hold:
  1. the mean of the day means over the fresh days is > 0;
  2. the day mean is > 0 on at least 75% of the fresh days (3 of 4).
- **Refuted** iff the mean of the day means is ≤ 0.
- **Not confirmed** otherwise, naming the failing condition.

With at most four days no interval can be tight. The 95% Student-t interval
over the day means (df ≤ 3) is reported but is not part of the verdict.

### Secondary test: the depth guard

The rule is fixed now and is not tuned.
- **Guard.** Take now only if the displayed far-side depth within the walk
  covers all 100 shares at decision time. Otherwise post.
- **Definition.** `walk_far_side` for 100 shares on the far side, right
  after the decision event, probing at most `MAX_LEVELS` (2,000) ticks from
  the touch. The guard fails when the walk is short; an empty far side
  counts as short.
- **Guarded rule.** Post where the teacher posts, or where the guard fails.
  The INT8 tree gets the same guard.
- **Verdict.** The same confirm/refute criteria as the primary, reported as
  the secondary verdict.

The guard answers T68's CETX finding.

### Reported for every rule

The teacher and the INT8 tree, unguarded and guarded:
- the mean of the day means and the 4 day means;
- the t interval over the day means;
- the pooled mean over symbol-days;
- the median symbol-day;
- the candidate-weighted mean (weights: covered candidates at the reference
  cell);
- the symbol-day sign-flip p, the t interval over symbol-days and the share
  of positive symbol-days. These are descriptive only.

### Descriptive (not part of any verdict)

- T66's unconservative scenario (`walk`, no shortfall pricing, k = 0) and
  `short` with k = 0, for the same rules.
- The same statistics on every extracted symbol of the fresh days (the
  per-day universe plus the v1 symbols present), as T66 pooled them.
- The primary set without CETX.
- The share of covered candidates where the guard fails, per symbol-day.

## Code

`src/research/sim_fidelity.py` (`build_fidelity_day` also returns
`decision_rows`), `src/research/saving_fresh.py`,
`src/commands/itch_saving_fresh.py` (stages `day`, `report`),
`tests/test_saving_fresh.py`, `manifests/itch-extra-days.json`.

## Run

The exact commands are in `results/t70-fresh-days/run.sh`.

**Fixed after this point.** After any fresh-day data is downloaded, do not change the days
(except by the replacement rule above), the symbols, the scenario, the
guard, the model or the verdict criteria.

## Results

The exploratory CETX figures at the end of this section were later voided by
[T74](T74-shortfall-pricing-bug-rerun.md). The pre-registered results are
unchanged.

**Run.** 2026-10-26 (UTC 2026-10-27). The pre-registration was committed as
`f282867` before any download. The analysis ran on clean `639bca0`
(`run_info.json`: `git_dirty` false).
- **Downloads.** Two queues of `reproduce.sh data-extra`, 03:12-03:40 UTC,
  about 7-8 MB/s per queue. Each file's size equals the listing.
- **2021-07-13 and 2020-01-30.** Same SHA-256 as the race study's, same per-day
  universe, and every symbol file identical (events and SHA-256).
- **2019-12-30 and 2019-10-30.** New manifests: `manifests/itch-<day>.json`
  and `manifests/itch-universe-<day>.json`.
- **Date checks.** All four days are confirmed by closes, with every close
  within 2 cents (`results/date-check-extra/<day>.json`). Each is a full
  session.
- **Raw files.** All four were deleted after extraction.
- **Replays.** Models, 88 components, 88 extras and the report took 3
  minutes.
- **Models.** The `f2f4__contract` hashes equal T66's, which the report
  checks.
- **Exclusions.** None: no symbol-day and no day was excluded.
- **Primary set.** 27 symbol-days: 8 v1 symbols on 2021-07-13, 7 on
  2020-01-30, and 6 on each 2019 day.

Outputs in `results/t70-fresh-days/`:
- `report.json`, `gains.csv`, `run_info.json`, `models/hashes.json`;
- `run.sh`, `download.sh`, `after.sh`, the two run manifests and
  `published_closes.csv`;
- the download records and the logs.

**Checks.** No fresh symbol-day had a short walk, so the shortfall pricing
changed nothing. The depth guard failed on 0 covered candidates.

**Primary: confirmed.** The scenario is `short_k0.5`, the v1 symbols, the
teacher zero rule. Gains are over always-post, per covered candidate, in
half price(4) × shares.

| Rule | Mean of day means | 2019-10-30 | 2019-12-30 | 2020-01-30 | 2021-07-13 | Positive days | t over day means (df 3) | Pooled | Median | Weighted | Positive symbol-days |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Teacher | **+3,441** | +3,497 | +2,477 | +7,246 | +543 | **4 of 4** | [−1,042, 7,924] | +3,367 | +805 | +799 | 24 of 27 |
| INT8 tree | +3,189 | +3,536 | +2,253 | +6,483 | +486 | 4 of 4 | [−831, 7,210] | +3,111 | +763 | +685 | 24 of 27 |

- Always-post is −1,740 (mean of day means). On these days posting loses on
  several v1 symbols: SOXL, and FULC on two days.
- The t interval over symbol-days is [82, 6,652] and the sign-flip p is
  below 0.0001. This is descriptive only. With four days the day-level t
  interval is wide and includes zero, as expected beforehand.
- The size is uneven:
  - the mean of the day means is about four times the median and the
    weighted mean;
  - 2020-01-30 is pulled up by SOXL (+42,831 on 2,536 covered candidates,
    where always-post is −60,782);
  - 2021-07-13 is small (+543).
- The non-positive symbol-days are TQQQ on 2021-07-13 (−368) and on
  2020-01-30 (−226), and CETX on 2020-01-30 (−155).

**Secondary (depth guard): confirmed, but it tests nothing new.** The guard
never failed on a fresh day, so the guarded rules equal the unguarded ones
(teacher +3,441, tree +3,189). The fresh days do not exercise the CETX
problem.

**Descriptive.**

| View | Teacher (mean of day means) | t over day means | Pooled | Median | Weighted | Positive | INT8 tree |
|---|---:|---:|---:|---:|---:|---:|---:|
| v1 symbols, `walk` (T66 pricing, k = 0) | +3,584 | [−916, 8,084] | +3,516 | +978 | +1,128 | 26 of 27 | +3,354 |
| v1 symbols, `short` (k = 0) | identical to `walk` | | | | | | |
| v1 without CETX, `short_k0.5` | +3,980 | [−1,303, 9,264] | +3,883 | +1,020 | +813 | 21 of 23 | +3,705 |
| All 88 symbol-days, `short_k0.5` | +1,796 | [467, 3,124] | +1,782 | +861 | +987 | 83 of 88 | +1,664 |
| All 88 symbol-days, `walk` | +1,963 | [672, 3,254] | +1,952 | +1,045 | +1,192 | 86 of 88 | +1,844 |

The post rate is 53.5% (teacher) and 53.8% (tree) on the v1 symbols.

**Exploratory, not pre-registered** (T68's days, so a forking path; no
verdict). The same `day` and `report` stages were run on the T66 CETX
components of 2026-05-15 and 05-18 (`results/t70-fresh-days/explore-cetx/`).
- **Guard failures.** The guard fails on 20 of 392 candidates on 05-15 and
  38 of 488 on 05-18. That is 6.4% of covered candidates on average.
- **Effect.** It does not rescue CETX:
  - on 05-15 the guarded teacher loses −86,217 per candidate, against
    −61,352 unguarded;
  - on 05-18 the loss is unchanged at −14,703.
- **Reading.** Posting into a thin book still ends in a deadline take
  through the same thin book. The fixed guard is the wrong remedy for that
  failure.

**Status.** The frozen model beats always-post on all four fresh days under
the conservative pricing. That is the pre-registered confirmation.
- **Limits.**
  - The days are 2019-2021, older than the training week, so this is an
    across-years test, not a forward one. The EMI listing has no newer
    unused file.
  - There are four days and 27 primary symbol-days.
  - The fresh days had no thin-book walks, so they cannot settle T68's CETX
    failure.
  - The result is research-model-one-week evaluated frozen, not a
    profitability claim.

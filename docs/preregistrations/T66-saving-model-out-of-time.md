---
id: T66
title: Does the frozen T65 saving model beat always-post out of time?
depends: T65
---

# T66: The frozen saving model out of time

**Question.** Does the frozen T65 saving model beat always-post on days it
has never seen? The model is the F2+F4 retrained teacher and its INT8 tree,
fitted at contract fees, used with the zero rule. Nothing is refitted and no
threshold is re-chosen.

**Why.** Every held-out claim of the saving model so far rests on n = 4
held-out symbol-days from one day. With n = 4 the smallest sign-flip p is
0.125. Out-of-time days have been extracted with a different time, and in
2019-2021 different symbols. They give many more symbol-days and several
independent days.

This is a secondary analysis next to the frozen contract. Nothing in the
`itch-v1` labels, dataset files, frozen models, bundle or the T62/T65
outputs changes.

## Pre-registration (written 2026-10-26, before any T66 run)

**Days.** These are the out-of-time days whose extracted event files exist
under `data/itch/derived/` (checked 2026-10-26):
- **2026 period:** 2026-05-15, 2026-05-18 and 2026-06-12. Each has the 16
  v1 symbols.
- **2019-2021 period:** 2019-03-27, 2019-07-30 and 2021-08-13. Each has its
  own per-day universe (universe v2, 16 symbols, `manifests/itch-universe-<day>.json`)
  plus the v1 symbols present that day: 19, 21 and 23 symbols
  (111 symbol-days in all, 48 in 2026 and 63 in 2019-2021).

The days 2019-01-30, 2020-01-30 and 2021-07-13 are **not** used. Their raw
files were deleted after the race study's extraction, and their per-symbol
event files no longer exist. Only race and timing results remain.
Re-downloading them is out of scope. This decision was
made before any run.

**Symbols.** Every extracted `<symbol>.npz` of each day is used. Each
symbol-day is labelled with its relation to training (the 2025-12 split):
- `trained`: one of the 12 seen v1 symbols;
- `held_out_v1`: FULC, RGTI, SOXL or WVE;
- `new`: not in the v1 universe. This covers most of the 2019-2021
  symbols.

**Components.** Each symbol-day is replayed with T65's `day` stage
(`itch_saving_fidelity day`, T64's `build_fidelity_day`). That gives both
bounds at 100 ns, 1 µs, 30 µs and 10 ms. A symbol-day with zero covered
candidates in the reference cell (1 µs pessimistic) is excluded and
counted.

**Models.** The models are copied by SHA-256 from the T65 run
(`results/t65-saving-fidelity/models`).
The hashes are recorded in `run_info.json`:
- `f2f4__contract` is the model under test (teacher and INT8 tree);
- `f2f4__cap10_rebate8` is used for the fee-regime secondary.

**Primary rule and statistic.**
- Rule: the teacher zero rule `saving_teacher_zero` of `f2f4__contract`.
- Scenario: F2+F4 at contract fees, 1 µs pessimistic.
- Statistic: the per-symbol-day saving per covered candidate minus
  always-post's, pooled as the mean over all out-of-time symbol-days.

**Inference.**
- Day-clustered percentile bootstrap: resample the 6 days with replacement
  and pool their symbol-days. This gives the 95% interval (10,000
  resamples, seed 20261026).
- Also reported:
  - the symbol-day sign-flip p (`paired_tests.paired_test`);
  - the 95% Student-t interval over the 6 day means (df = 5);
  - the share of symbol-days with gain > 0.

**Verdict.**
- **Confirmed** iff both hold:
  1. the day-clustered 95% interval excludes zero (lower bound > 0);
  2. the gain is > 0 on at least 70% of symbol-days.
- **Refuted** iff the pooled mean gain is ≤ 0.
- **Not confirmed** otherwise, naming which condition fails.

**Secondary (reported, not part of the verdict).**
- Each period (2026, 2019-2021) separately, with the same statistics. The
  2026 period is also broken down by symbol status (`trained`,
  `held_out_v1`, `new`).
- The INT8 tree's zero rule: its pooled gain and its retention, which is
  the tree's pooled gain divided by the teacher's.
- The latency curve: the pooled always-post and rule savings and the gain
  in every cell (100 ns, 1 µs, 30 µs and 10 ms; both bounds).
- The post rate, and the gain breakdown (`avoided_loss`, `forgone_saving`).
- The fee regime ($0.0010, $0.0008): the `f2f4__cap10_rebate8` fit under its
  own regime. This is how T65 scored a regime.
- The validation-threshold rules.

## Code

`src/research/saving_oot.py`, `src/commands/itch_saving_oot.py` (stages
`models`, `report`), `tests/test_saving_oot.py`.

## Run

```sh
out=results/t66-saving-oot
uv run --locked python -m src.commands.itch_saving_oot models \
  --source results/t65-saving-fidelity/models --output-dir "$out"
for day in 2026-05-15 2026-05-18 2026-06-12 2019-03-27 2019-07-30 2021-08-13; do
  for f in data/itch/derived/$day/*.npz; do echo "$day $(basename "$f" .npz)"; done
done | xargs -P 4 -L 1 sh -c 'uv run --locked python -m src.commands.itch_saving_fidelity day \
    data/itch/derived --day "$1" --symbol "$2" --split manifests/itch-split-v1.json \
    --output-dir results/t66-saving-oot > "results/t66-saving-oot/logs/$1-$2.log" 2>&1' sh
uv run --locked python -m src.commands.itch_saving_oot report --split manifests/itch-split-v1.json \
  --output-dir "$out"
```

**Fixed after this point.** Do not refit, re-threshold or change the rule, the days, the
symbols or the verdict criteria after seeing `report.json`.

## Results

**Run.** 2026-10-26 (UTC 2026-10-27) on clean commit `dccc29b`
(`run_info.json`: `git_dirty` false).
- `models` copied the two fits. Their SHA-256 hashes are in
  `models/hashes.json` and `run_info.json` `models`. The `f2f4__contract`
  `saving-policy.json` is `484f83a5…`, the same as T65's file.
- `day` replayed all 111 symbol-days in about 1.5 minutes, 4 at a time with
  2 threads each. All were OK.
- `report` took 1 min 33 s and 3.7 GB.
- No symbol-day was excluded.

Outputs in `results/t66-saving-oot/`: `report.json`, `gains.csv`,
`curve.csv`, `run_info.json`, `models/hashes.json` and the logs.

**Primary.** The frozen `f2f4__contract` teacher zero rule, F2+F4 at contract
fees, 1 µs pessimistic. The gain is over always-post, in half price(4) ×
shares per covered candidate, pooled over 111 symbol-days on 6 days.

| Statistic | Value |
|---|---:|
| Pooled mean gain | **+1,559** |
| Day-clustered bootstrap 95% (6 days) | [1,131, 2,218] |
| t interval over the 6 day means (df 5) | [700, 2,486] |
| t interval over symbol-days | [1,000, 2,119] |
| Symbol-day sign-flip p | < 0.0001 (Monte Carlo floor 1e-5) |
| Positive symbol-days | 105 of 111 (94.6%) |
| Always-post saving | +1,502 |
| Rule saving | +3,061 |
| Post rate | 57% |

The day means are 1,198, 1,290 and 3,277 on 2026-05-15, 05-18 and 06-12,
and 1,031, 1,128 and 1,633 on 2019-03-27, 2019-07-30 and 2021-08-13.

**Verdict: confirmed** (`report.json` `verdict`). The day-clustered
interval excludes zero, and 94.6% of symbol-days are positive, above the
70% bar.

**Secondary.**

| Group | n | Gain | Day-clustered 95% | t over day means | Positive | Post rate | INT8 tree (retention) |
|---|---:|---:|---:|---:|---:|---:|---:|
| All | 111 | +1,559 | [1,131, 2,218] | [700, 2,486] | 105 | 57% | +1,541 (0.99) |
| 2026 (3 days) | 48 | +1,922 | [1,198, 3,277] | [−997, 4,840] | 46 | 60% | +1,874 (0.97) |
| 2019-2021 (3 days) | 63 | +1,283 | [1,031, 1,633] | [460, 2,067] | 59 | 55% | +1,288 (1.00) |

- **Per period.** Both periods are positive on every day. The 2026 t
  interval over its 3 day means includes zero, because 2026-06-12 is high
  (3,277). With three clusters the day bootstrap interval is only the range
  of the day means.
- **By symbol status** (gain, t interval over symbol-days, positive):

  | Period | Status | n | Gain | t interval | Positive |
  |---|---|---:|---:|---:|---:|
  | 2026 | trained | 36 | +1,623 | [828, 2,418] | 34 |
  | 2026 | held-out v1 | 12 | +2,818 | [−1,685, 7,321] | 12 |
  | 2019-2021 | trained | 11 | +658 | [217, 1,100] | 9 |
  | 2019-2021 | held-out v1 | 8 | +1,846 | [−2,146, 5,837] | 6 |
  | 2019-2021 | new | 44 | +1,337 | [1,072, 1,602] | 44 |

  - The 2026 held-out v1 symbols are positive on 12 of 12 (sign-flip
    p = 0.0005).
  - The 44 symbol-days on symbols never in the v1 universe are positive on
    44 of 44.
  - The 6 non-positive symbol-days are all CETX (4) and SOXL in 2019
    (2; −2,758 and −4,224).
- **Breakdown.** All symbol-days pooled, the rule avoids a loss of 4,381 by
  taking now and gives up 2,822 of saving it would have earned by posting.
- **Latency curve.** The table gives the gain at each latency, all
  symbol-days pooled, pessimistic (optimistic in brackets):

  | Latency | 100 ns | 1 µs | 30 µs | 10 ms |
  |---|---:|---:|---:|---:|
  | Gain | +1,565 (+1,972) | +1,559 (+1,972) | +1,497 (+1,972) | +691 (+699) |

  - The gain is flat from 100 ns to 30 µs and falls by more than half at
    10 ms.
  - Always-post falls with latency too: +1,516, +1,502, +1,143 and +955
    pessimistic.
- **Fee regime ($0.0010, $0.0008).** The frozen `f2f4__cap10_rebate8` fit,
  under its own regime:
  - the gain is +1,713, day-clustered [1,259, 2,440], with 106 of 111
    symbol-days positive;
  - by period it is +2,122 in 2026 and +1,400 in 2019-2021;
  - always-post is +932;
  - the INT8 tree gains +1,600 (retention 0.93).
- **Validation-threshold rules.** The teacher threshold rule gives +1,553.
  The tree's validation threshold is 0, so its threshold rule is the same
  as its zero rule.

**What this settles and what it does not.**
- The held-out claim no longer rests on n = 4. The frozen model beats
  always-post on 105 of 111 out-of-time symbol-days across six days, two
  periods and 44 never-seen symbol-days. Its INT8 tree keeps 99% of that
  gain.
- The gain is about 85% of the 12-12 seen value under the same scenario
  (+1,841). It is larger than the 12-12 held-out value (+1,068).
- The open caveats are T64's: the depth walk ignores hidden liquidity and
  market impact, and the view is of one venue. The result is
  research-model-one-week evaluated frozen out of time, not a profitability
  claim.
- Six days are few clusters. The per-period day-level intervals rest on
  three days each.

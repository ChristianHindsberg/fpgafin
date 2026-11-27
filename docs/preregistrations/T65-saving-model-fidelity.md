---
id: T65
title: Does the saving model survive simulator fidelity, fee regimes and a second sealed day?
depends: T62, T64
---

# T65: The saving model under simulator fidelity, fee regimes and a second sealed day

**Question.** T62 confirmed H1: a model trained on the must-complete saving
label beats always-post by +2,747 per seen candidate and by +1,799 held-out
on 2025-12-12. The whole gain comes from taking now instead of posting, on
about 42% of candidates. The label prices take-now at the far touch at the
decision event, with zero latency and unlimited depth, which is T64's F4.
That makes taking too cheap. Does the gain survive the following?
- T64's F2 (`sweep_cap`) and F4 (take-now at decision + L, both takes walking
  the displayed depth), applied to both the training label and the
  evaluation;
- T64's fee regimes;
- a second sealed day, 2025-11-28.

This is a secondary analysis next to the frozen contract. Nothing in the
`itch-v1` labels, dataset files, frozen models or bundle changes.

## Pre-registration (written 2026-10-26, before any T65 run)

**Data and fits.**
- Components come from T64's `sim_fidelity.build_fidelity_day`, which gives
  every candidate's saving and fills under the frozen simulator
  (`baseline`) and under `sweep_cap` with depth-walked takes (`f2f4`). The
  latencies are 100 ns, 1 µs, 30 µs and 10 ms; both bounds are kept.
- Train days 12-08..10 and validation day 12-11 use the seen symbols only.
  The sealed days 2025-12-12 and 2025-11-28 use all 16 symbols. 11-28 is
  not in the split: it was never used for fitting and is evaluated frozen.
- **The fees change the label.** Each filled share moves the saving by
  `taker + rebate - $0.0050`. So the model is **refitted per regime**, not
  re-scored. There are 7 fits:
  - `baseline__contract`, the T62 label. This is a reproduction check: it
    should reproduce T62's sealed-day numbers.
  - `f2f4__<regime>` for each of T64's six `FEE_REGIMES`: contract
    ($0.0030 / $0.0020), tape default, top tier ($0.0030 / $0.00305), and
    ($0.0010 / $0.0008), ($0.0010 / $0.0005) and ($0.0010 / $0).
- Each fit uses T62's recipe: the same teacher and student settings and
  seeds, the 1 µs pessimistic reference cell, and thresholds chosen on
  validation.
- The tape default uses T64's `tapes.json`, read from the 2025-12-12 Stock
  Directory. It is applied to every day; T64 found 2025-11-28 agrees.
- The frozen T62 model is also scored under every scenario, as a secondary
  result.

**Primary rule and statistic.** The rule is the retrained teacher's zero
rule, `saving_teacher_zero`, evaluated under its own scenario at 1 µs
pessimistic. The statistic is that rule's per-symbol-day saving per covered
candidate minus always-post's, on the same scenario.

**Predictions.** On each sealed day (12-12 and 11-28), under F2+F4 at
contract fees (`f2f4__contract`) and at ($0.0010, $0.0008)
(`f2f4__cap10_rebate8`), all of the following hold:
1. on the 12 seen symbol-days the mean gain is positive and its 95% Student-t
   interval (`paired_tests.t_interval`) excludes zero;
2. the gain is positive on at least 3 of the 4 held-out symbol-days.

That is four checks (2 days × 2 scenarios), recorded as
`report.json` `predictions`.

**Verdicts.**
- **Refuted** iff the seen mean gain is ≤ 0 on 2025-12-12 under
  `f2f4__contract`.
- **Supported** iff all four checks pass.
- **Partly supported** otherwise, listing which checks fail. If none pass and
  the refutation condition does not hold, the status is "not supported".

**Reported, not predicted.**
- Every other regime, the INT8 tree, and the validation-threshold rule.
- The frozen T62 model under each scenario.
- The other cells: 100 ns, 30 µs and 10 ms, and the optimistic bound.
- Depth-walk diagnostics.
- What the model does: its post rate, and the breakdown of its gain
  (`must_complete_saving.gain_decomposition`):
  - `avoided_loss`, the saving from taking now where posting would have
    lost;
  - `forgone_saving`, the saving given up where posting would have won;
  - their difference, which is the gain;
  - `posted_saving`, the rule's own saving from the candidates it posts.

## Code

`src/research/must_complete_saving.py`, `src/commands/itch_saving_fidelity.py`
(stages `day`, `train`, `report`), `tests/test_saving_fidelity.py`.

## Run

```sh
split=manifests/itch-split-v1.json out=results/t65-saving-fidelity
for day in 2025-12-08 2025-12-09 2025-12-10 2025-12-11 2025-12-12 2025-11-28; do
  uv run --locked python -c "import json,sys
from src.commands.itch_saving_fidelity import symbols_for
print('\n'.join(symbols_for(json.load(open(sys.argv[1])), sys.argv[2])))" "$split" "$day" \
    | sed "s/^/$day /"
done | xargs -P 4 -L 1 sh -c 'uv run --locked python -m src.commands.itch_saving_fidelity day \
    data/itch/derived --day "$1" --symbol "$2" --split manifests/itch-split-v1.json \
    --output-dir results/t65-saving-fidelity > "results/t65-saving-fidelity/logs/$1-$2.log" 2>&1' sh
uv run --locked python -m src.commands.itch_saving_fidelity train --split "$split" \
  --models results/itch-models --tapes results/t64-fidelity/tapes.json --output-dir "$out"
uv run --locked python -m src.commands.itch_saving_fidelity report --split "$split" \
  --tapes results/t64-fidelity/tapes.json --frozen results/itch-must-complete-saving \
  --day 2025-12-12 --day 2025-11-28 --output-dir "$out"
```

## Acceptance

`baseline__contract` reproduces T62.

**Fixed after this point.** Do not change the T62 rule, the regimes or the checks after
seeing `report.json`. Do not pool the two sealed days.

## Results

**Run.** 2026-10-26 (UTC 2026-10-27) on clean commit `1abede0`
(`run_info.json`: `git_dirty` false). All three stages ran in about 7.5
minutes:
- `day`: 80 symbol-days, 4 at a time with 2 threads each. TQQQ took 14 s and
  3.6 GB.
- `train`: 7 fits, about 4 minutes in total.
- `report`: 1 min 51 s, 0.8 GB.

Outputs in `results/t65-saving-fidelity/`: `report.json`, `gains.csv`,
`run_info.json`, `models/fits.json` and each fit's `saving-policy.json`.

**Checks.**
- The depth walk had zero short walks and zero empty touches in every
  group.
- `baseline__contract` reproduces T62 exactly: the same thresholds and
  validation values, a sealed-day gain of +2,747 seen and +1,799 held-out,
  and identical results for the frozen and the retrained model.
- The fees change the label, so every regime was **refitted**, as
  pre-registered.

**Predictions.** The rule is the retrained teacher's zero rule; the numbers
are its gain over always-post at 1 µs pessimistic, in half price(4) × shares
per covered candidate. Brackets are 95% t intervals.

| Day | Scenario | Seen gain | Seen positive | Held-out gain | Held-out positive | Check |
|---|---|---:|---:|---:|---:|---|
| 2025-12-12 | F2+F4, contract | +1,841 [672, 3,011] | 12 of 12 | +1,068 [311, 1,826] | 4 of 4 | pass |
| 2025-12-12 | F2+F4, $0.0010/$0.0008 | +1,992 [820, 3,165] | 12 of 12 | +1,292 [616, 1,969] | 4 of 4 | pass |
| 2025-11-28 | F2+F4, contract | +3,402 [−1,239, 8,043] | 12 of 12 | +694 [170, 1,218] | 4 of 4 | **fail** (seen t) |
| 2025-11-28 | F2+F4, $0.0010/$0.0008 | +3,707 [−1,253, 8,667] | 12 of 12 | +787 [131, 1,443] | 4 of 4 | **fail** (seen t) |

**Verdict: partly supported** (`predictions.status`). The refutation
condition does not hold: the seen gain on 12-12 under F2+F4 at contract fees
is +1,841. Both checks on 12-12 pass. Both checks on 11-28 fail only the seen
t-interval criterion. On that day the gain is positive on 12 of 12 seen and
4 of 4 held-out symbol-days. However, TWG's half session (always-post
−35,737, gain +26,494) makes the 12-value t interval too wide to exclude
zero.

Not pre-registered: without TWG, the 11-28 seen gain is +1,302
[821, 1,784] over 11 symbol-days. This is reported only to locate the
failure and does not change the verdict.

**What survives the fixes.**
- F2+F4 cuts the 12-12 gain by about a third on seen symbols (+2,747 to
  +1,841) and by about 40% held-out (+1,799 to +1,068).
- It also lifts always-post (+811 to +1,160 seen, +1,432 to +1,602
  held-out), because take-now becomes dearer.
- The frozen T62 model, not refitted, keeps +1,461 seen and +853 held-out.
  Refitting on the F2+F4 label recovers about a quarter of the loss.
- Lower fees do not hurt the rule. At ($0.0010, $0.0008) always-post falls
  to +547 seen, but the rule's gain rises to +1,992, because a cheaper take
  makes taking now relatively better.
- The INT8 tree keeps 89% of the teacher's seen gain under F2+F4 at contract
  fees: +1,643 against +1,841.

**What the model does** (12-12, F2+F4, contract fees, seen symbols; means
over symbol-days of per-covered-candidate values):
- It posts 60% of covered candidates. Always-post posts 100%; the oracle
  posts 22%.
- Its gain comes entirely from taking now. It avoids a loss of 3,612 on
  candidates where posting would have lost, and gives up 1,771 on candidates
  where posting would have saved: 3,612 − 1,771 = 1,841.
- Posting adds nothing over always-post by construction: the rule posts a
  subset of always-post's candidates.
- Held-out the same split is 3,223 avoided and 2,155 forgone.

**Status.** T62's H1 survives the simulator fixes and the fee regimes on
the sealed day it was tested on. On the second sealed day the direction
holds on every symbol-day, but the pre-registered seen t interval does not
exclude zero. The evidence stays research-model-one-week and is not a
profitability claim. The open caveats are T64's: the depth walk ignores
hidden liquidity and market impact, and the view is of one venue.

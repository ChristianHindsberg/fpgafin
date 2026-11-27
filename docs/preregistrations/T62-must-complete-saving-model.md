---
id: T62
title: Must-complete saving model, a post-vs-take rule trained on the saving label
depends: must-complete framing study
---

# T62: Must-complete saving model

**Goal.** The must-complete framing study scored the must-complete framing
with the frozen Gate A models. They rank candidates by Gate A value, not by
the saving, and their top 10% lost to always-post (`docs/RESULTS_ITCH.md`,
"Must-complete framing"). That study left "a model trained on the saving
label" to a follow-up; this is that follow-up. Fit a model directly on the
per-candidate saving and use it to decide between posting and taking now.
Compare it with always-post on the sealed day. This is a secondary analysis
next to the frozen contract: the `itch-v1` labels, dataset files, features,
bundle and contract hash do not change.

## Pre-registration (written 2026-10-26, before any data run)

**H1.** A model trained directly on the per-candidate saving label beats
always-post on the sealed day 2025-12-12 when it is used as a post-vs-take-now
rule. The label is `cost_take - cost_post`, `saving_half` from
`src/research/must_complete.py`, taken at the reference cell
(`REFERENCE_LATENCY_NS` = 1 µs, `REFERENCE_BOUND` = pessimistic, from
`src/research/contract_itch.py`).

- **Data.** `manifests/itch-split-v1.json`. Training uses the train days
  2025-12-08..10 and the 12 seen symbols. The validation day 2025-12-11
  (seen symbols) is used only to choose the `_threshold` variants. Testing
  uses the sealed day 2025-12-12, both the 12 seen and the 4 held-out
  symbols. Held-out symbols are never replayed on a fitting day; the `day`
  stage refuses them.
- **Features.** The same 20 `itch-v1` features. They are quantized with the
  frozen shifts in `results/itch-models/policy.json`, which were fitted on
  the same train days.
- **Rows and label.** The training rows are every candidate covered at the
  reference cell. A rejected candidate counts as covered, with saving 0. The
  label is `saving_half` in half price(4) units times shares.
- **Teacher.** `HistGradientBoostingRegressor`, the library and settings of
  the Gate A teacher in `src/research/itch_models.py`: `max_iter=200`,
  `learning_rate=0.08`, `max_leaf_nodes=31`, seed 43. The loss is
  `squared_error`, so the prediction estimates the mean saving and "post iff
  predicted saving > 0" is the expected-saving rule.
- **Student.** One integer tree head is distilled from the teacher's
  predictions with the settings of `distill_tree`: 32 trees, depth 4, 400,000
  sampled covered rows, seed 31. It is exported with
  `src/deployment/tree.export_tree_head` (`output_shift` 8). The output scale
  maps the 0.999 quantile of the absolute teacher prediction to 127. The
  student's score is its exact INT8 output.
- **Policies** (per model): `_zero` posts iff the score is > 0 and is the
  **primary** rule. `_threshold` posts iff the score is above the threshold
  that maximizes the total validation saving (`itch_models.choose_threshold`).
  `_top25/50/75/90` post that top fraction by score, pooled per group. Each
  is compared with `always_post`; `never_post` and the oracle are shown for
  context.
- **Primary statistic.** For each symbol-day, take the saving per covered
  candidate of `saving_teacher_zero` minus that of `always_post`, at 1 µs
  pessimistic. Pair these differences over symbol-days with
  `src/research/paired_tests.paired_test` (10,000 bootstrap resamples, seed
  `DEFAULT_SEED`).
- **Confirmed** (`h1.status == "confirmed"`) iff all of these hold:
  1. On the 12 seen symbol-days the mean difference is positive and its 95%
     bootstrap interval excludes zero.
  2. The difference is positive on at least 3 of the 4 held-out symbol-days.
  3. The INT8 tree student keeps at least 70% of the teacher's gain, where
     retention is (`saving_tree_int8_zero` minus `always_post`) divided by
     (`saving_teacher_zero` minus `always_post`), both seen means.
- **Refuted** (`h1.status == "refuted"`) iff the seen mean difference is ≤ 0.
- **Inconclusive** otherwise: positive on seen symbols, but the interval
  includes zero, or fewer than 3 held-out symbol-days are positive, or the
  student keeps less than 70%.
- **Not primary.** The `_threshold` and top-fraction variants, the other
  cells of the latency grid and the optimistic bound are reported as
  secondary results. None of them can turn a refuted or inconclusive H1 into
  a confirmed one.
- **Reporting.** `h1.status` is reported with the seen and held-out paired
  differences, the student's retention and the number of symbol-days,
  whatever the outcome; a refuted H1 is reported as refuted. `run_info.json`
  records the commit and states the hypothesis, `confirms_if` and
  `refutes_if`.

**Do not.** Do not change the `itch-v1` labels, dataset files, frozen models,
bundle or generated RTL; the contract hash stays unchanged. Do not run
`report-saving`, or look at any sealed-day saving, before `train-saving` has
written its thresholds. Do not move the pre-registered rule or thresholds
after looking at `report.json`.

### Design choices (made before any data was read)

- The primary rule is the zero rule, the one H1 states. The validation
  threshold is secondary. If the validation threshold is chosen at the top
  score (post nothing), that variant equals `never_post`.
- The student's zero rule is INT8 output > 0. Teacher predictions below
  about half an output LSB (`output_scale / 2`) therefore round to 0 and
  take.
- Squared-error loss, not the absolute-error loss of the Gate A markout head.
  The saving is heavy-tailed, so the median and the mean can differ in sign,
  and the rule needs the mean.

## Design

1. `src/research/must_complete_saving.py` (plain values in and out):
   `reference_cell`, `training_arrays`, `fit_saving_teacher`,
   `saving_teacher_score`, `distill_saving_tree`, `saving_tree_score`,
   `saving_policy_masks`, `gain_tests` and `h1_verdict` (the criteria above).
2. `src/commands/itch_must_complete.py`:
   - `day` also runs on train and validation days, for seen symbols only.
     `day_symbols` refuses a held-out symbol there and any day that is not
     in the split.
   - New stage `train-saving`. It fits on the train-day components, picks
     each threshold on the validation-day components, and writes
     `saving-policy.json`, `saving-tree-int8.json`, `saving-model.joblib` and
     `run_info.json` under `--saving-dir`. It fails if any fitting component
     is missing.
   - New stage `report-saving`. It scores the sealed day's components and
     writes `report.json` (per group the saving of every policy in every cell
     with bands, `gain_vs_always_post`, and `h1`), `saving.csv`, `curve.png`
     and `run_info.json` under `--saving-dir`. The must-complete framing
     outputs in `--output-dir` are never written.
   - `group_section` is split into `group_cells`, which both reports share.
     The framing study's `report` output is unchanged.
3. `tests/test_must_complete_saving.py`, on synthetic arrays and component
   files, runs in seconds. It checks that the teacher learns the sign of the
   saving and that uncovered rows are not fitted; that the student equals
   `tree_head_reference` row by row; the masks; the confirmed, refuted and
   inconclusive verdicts; `day_symbols`; and `train-saving` then
   `report-saving` end to end, including the requirement that every
   component is present.

## Run

```sh
# 1. Components: 3 train days + validation (12 seen symbols each) + sealed day (16 symbols).
#    The sealed day is re-run too, so every component comes from the same commit.
split=manifests/itch-split-v1.json out=results/itch-must-complete
mkdir -p "$out/logs"
for day in 2025-12-08 2025-12-09 2025-12-10 2025-12-11 2025-12-12; do
  uv run --locked python -c "import json,sys
from src.commands.itch_must_complete import day_symbols
print('\n'.join(day_symbols(json.load(open(sys.argv[1])), sys.argv[2])))" "$split" "$day" \
    | sed "s/^/$day /"
done | xargs -P 6 -L 1 sh -c \
  'uv run --locked python -m src.commands.itch_must_complete day data/itch/derived \
     --day "$1" --symbol "$2" --split manifests/itch-split-v1.json \
     --models results/itch-models --output-dir results/itch-must-complete \
     > "results/itch-must-complete/logs/$1-$2.log" 2>&1 || { echo "failed: $1 $2"; exit 255; }' sh
# 2. Fit on train days, thresholds on validation.
#    --models is the canonical results/itch-models/; its policy.json provides the feature shifts.
uv run --locked python -m src.commands.itch_must_complete train-saving --split "$split" \
  --models results/itch-models --output-dir "$out" \
  --saving-dir results/itch-must-complete-saving
# 3. Sealed-day evaluation and the H1 verdict.
uv run --locked python -m src.commands.itch_must_complete report-saving --split "$split" \
  --models results/itch-models --output-dir "$out" \
  --saving-dir results/itch-must-complete-saving
```

## Results

**Run.** 2026-10-26, from clean `b230b0f`. `run_info.json` has `git_dirty`
false; its UTC date is 2026-10-27. The three stages ran exactly as above,
at `-P 4`, against the canonical `results/itch-models` (hashes checked).
Outputs in `results/itch-must-complete-saving/`: `report.json`,
`saving.csv`, `curve.png`, `run_info.json`, `saving-policy.json` and
`saving-tree-int8.json`.

**Fit.**
- Training used 2,091,492 covered candidates; 84 were uncovered and
  excluded. Validation used 669,772.
- The student has 32 trees, with an output scale of 944 half units × shares
  per INT8 step.
- The validation thresholds are 7.3 for the teacher, almost the zero rule,
  and 0 for the student, exactly its zero rule.
- On validation, always-post saves +1,170 per covered candidate and the
  teacher's zero rule +3,319, posting 57%.

**Sealed day 2025-12-12, 1 µs pessimistic** (`report.json` `h1` and
`gain_vs_always_post`). Units are half price(4) × shares per covered
candidate. Brackets give the 95% bootstrap interval, then the t interval.

| | always-post | teacher zero rule | difference | INT8 tree zero rule | difference |
|---|---:|---:|---:|---:|---:|
| Seen (12) | +811 | +3,558 (posts 58%) | **+2,747** [1,752, 4,008]; t [1,411, 4,083]; 12 of 12 | +3,438 (57%) | +2,626 [1,660, 3,863]; 12 of 12 |
| Held-out (4) | +1,432 | +3,231 (57%) | **+1,799** [1,421, 2,177]; t [1,060, 2,538]; 4 of 4 | +3,188 (57%) | +1,756; 4 of 4 |

- The sign-flip p is 0.0005 on seen symbols and 0.125 held-out, which is
  the floor at n = 4.
- The student keeps 0.956 of the teacher's seen gain.
- The oracle saves +7,450 seen and +7,418 held-out, posting 22-29%.
- Every top-fraction variant beats always-post on all 12 seen symbol-days.
  The best is top 50%: +2,704 seen and +1,727 held-out.
- At 10 ms the teacher's zero rule still saves +3,075 seen and +2,564
  held-out. The gain is not a latency effect.

**Verdict: H1 confirmed** (`h1.status`). All three pre-registered criteria
hold. The verdict is **provisional**, for the following reason:
- The label and the evaluation both use the `itch-v1` simulator, in which
  take-now is priced at the far touch at the decision event, with zero
  latency and unlimited depth. [T64](T64-simulator-fidelity-and-fee-regimes.md)
  finding F4 is exactly this.
- The model's whole gain comes from taking now, on about 42% of candidates,
  where post-then-take would have cost more. Every share it does not post
  is taken at that idealized price.
- F4 therefore makes take-now too cheap and flatters any policy that takes
  more often than always-post. T64 measured F4 raising always-post's own
  seen saving by +432.
- T65 re-tests H1 with T64's F2 and F4 options on, under its fee regimes,
  and on the second sealed day.

**T65 outcome (2026-10-26): partly supported.**
- With F2+F4 on 12-12, the refitted rule still gains +1,841 seen (t
  [672, 3,011]) and +1,068 held-out (4 of 4).
- On 11-28 every symbol-day is positive, but the seen t interval includes
  zero.

See [T65](T65-saving-model-fidelity.md).

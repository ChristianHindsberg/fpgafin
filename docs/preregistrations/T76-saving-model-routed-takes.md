---
id: T76
title: Does the saving result survive routed takes across Nasdaq, BX and PSX?
depends: T73, T74
---

# T76: The saving model with takes routed across venues

**Question.** Every saving number so far prices the take on one venue's displayed book. A real
must-complete order would take the best displayed price across venues, which can be cheaper. Does
the frozen model still beat always-post when every take routes across Nasdaq, BX and PSX?

**Why.**
- Cheaper takes make "take now" more attractive and always-post's deadline take cheaper. So routing
  can shrink, or flip, the gain the model earns by taking now.
- T73 found large gains on BX and PSX that partly measured how costly a stuck order is on a thin
  venue. Routing removes that artifact.
- 2019-03-27 and 2019-07-30 are the only days with all three venues' order-by-order books. The
  symbols are the same on all three.

## Method (code `book_depth.walk_consolidated`, `itch_saving_fresh day --route`)

- **The post and its fills** stay on the posting venue, exactly as before.
- **Both takes** walk the consolidated displayed book: the take now (at decision + L) and the
  deadline take (the unfilled shares at the end of the life).
  - Each venue's book is read at its last event at or before the take's timestamp. Venue clocks
    are taken as aligned.
  - The first 32 displayed levels of each venue are merged, and the walk takes them best price
    first.
  - A shortfall is priced as in T68 (`shortfall_ticks` 1).
- **Fees.** The contract taker fee is charged on every take, whatever the venue. BX's 2019 taker
  rebate is not modelled.
- **Unchanged:** fills, coverage, the candidate grid and the features. The day stage checks this
  against the components.
- **Checked equal to the single-venue walk** when there are no other venues
  (`tests/test_book_routing.py`).

## Pre-registration (written 2026-10-28, before any routed number)

### Data, model, scenario, statistic

- **Days:** 2019-03-27 and 2019-07-30.
- **Symbols:** the v1 universe symbols present (T70's primary set).
- **Model:** the frozen T65 `f2f4__contract` teacher, zero rule (pinned hashes). The INT8 tree is
  reported beside it.
- **Scenario:** `short_k0.5`, with routed takes and a 0.5-tick haircut on every take.
- **Statistic:** the per-symbol-day gain over always-post; the day mean is the equal-weight mean of
  the day's symbol-days.

### Tests

- **(a) Nasdaq posting, takes routed across Nasdaq, BX and PSX.**
  - **Confirmed** iff the mean of the day means is > 0 and both days are positive.
  - **Refuted** iff the mean of the day means is ≤ 0.
  - **Not confirmed** otherwise.
- **(b) PSX posting, routed takes.** The same rule.
- **(c) BX posting, routed takes.** The same rule.

### Descriptive

- **Comparison.** T73's single-venue numbers for the same venue-days, against the routed ones:
  the change in always-post and in the gain.
- **Routing activity.** The share of takes whose consolidated cost beats the posting venue's own
  book.

### Prediction, stated now

- (a) is confirmed, with a smaller gain than single-venue Nasdaq on these days (+391).
- (b) and (c) shrink far below T73's single-venue sizes. Whether they stay positive is uncertain.

## Run

For each posting venue V in {nasdaq, psx, bx}, in `results/t76-routed/V/`:
1. the frozen models;
2. T73's components for V;
3. `itch_saving_fresh day --route <other two venues' derived folders>`;
4. `report --day 2019-03-27 --day 2019-07-30`. The report registers routed runs on these days as
   `T76`.

**Fixed after this point.** After any routed number is seen, do not change the venues, days, symbols, levels,
fees, scenario, model or verdict rule.

## Results

**Run.** 2026-10-28 at the pre-registration commit `1965df4`
(`results/t76-routed/run.sh`).
- All 40 symbol-days per venue were rebuilt with routed takes and checked against T73's
  components.
- The excluded symbol-days are T73's.

**Verdicts (frozen teacher, zero rule, `short_k0.5`, primary symbols):**

| Posting venue | Routed: mean of day means | Day means (03-27, 07-30) | Positive symbol-days | Weighted | Single-venue (T73) | Verdict |
|---|---:|---|---:|---:|---:|---|
| Nasdaq | **+200** | +193, +207 | 7 of 11 | +172 | +391 | **(a) confirmed** |
| PSX | +246 | +1,456, −964 | 6 of 10 | −506 | +22,183 | **(b) not confirmed** |
| BX | −1,351 | −1,566, −1,136 | 5 of 9 | −1,695 | +5,050 | **(c) refuted** |

- **INT8 tree:** Nasdaq +396, PSX +429 (03-27 +1,750, 07-30 −891), BX −863.
- **Routing activity** (the share of covered reference cells whose take cost changed):

  | Posting venue | Cells changed |
  |---|---:|
  | Nasdaq | 1.3% |
  | PSX | 26% |
  | BX | 43% |

**Reading.**
- **On Nasdaq the gain survives routing, at about half its size.** Nasdaq's own book is usually the
  best, so only 1.3% of takes change. Those few cases carry about half the single-venue gain.
- **T73's BX and PSX confirmations do not survive routing.** Their large single-venue gains came
  from pricing every take on the venue's own thin book. With the takes routed:
  - posting on BX loses to always-post;
  - posting on PSX is mixed, one day each way.
- **What transfers is narrower than T73 suggested.** The model was trained on Nasdaq order flow.
  It keeps its edge where it posts on Nasdaq, but not as a rule for posting on other venues.
- **Caveats.** Two days. Venue clocks are taken as aligned. Displayed liquidity only. The contract
  taker fee is charged on every venue.

---
id: T77
title: Does the 2025 saving result survive takes routed to IEX behind its speed bump?
depends: T75, T76
---

# T77: The saving model with takes routed across Nasdaq and IEX (2025-12-12)

**Question.** T76 routed the takes across Nasdaq, BX and PSX on two 2019 days. On Nasdaq the gain
survived at about half its size. Every 2025-2026 saving number still prices the take on Nasdaq's
book alone. Does the frozen model still beat always-post on 2025-12-12 when the take may also hit
IEX's displayed book, reached through IEX's 350 µs inbound speed bump?

**Why.**
- 2025-12-12 is the only day outside the frozen model's training week with both Nasdaq ITCH and IEX
  DEEP+ order-by-order books for the v1 symbols (`docs/DATA.md`; 2025-12-08 is a training day).
- IEX delays every inbound order by 350 µs. A take routed there meets IEX's book 350 µs after it was
  sent, so displayed liquidity can be gone by then. T76's walk read every venue at the same instant.
- This is a robustness check on a day the frozen model has already been scored on (T65, T75's
  descriptive column: +1,408 single-venue). It is not a fresh-day test.

## Method (code `book_depth.Route`, `itch_saving_fresh day --route --route-delay-ns`)

- **As T76**: the post and its fills stay on Nasdaq; the take now and the deadline take walk the
  consolidated displayed book (32 levels per venue, best price first, `shortfall_ticks` 1); the
  contract taker fee is charged on every take; fills, coverage, candidates and features are checked
  against the T65 components.
- **New**: a route may carry an inbound delay. IEX's book is read at its last event at or before the
  take's time + 350,000 ns. Nasdaq's book is read at the take's time, as before.
- **Checked** by `tests/test_book_routing.py`: liquidity cancelled inside the delay is not taken.
- **Clocks.** DEEP+ epoch nanoseconds are converted to nanoseconds after US Eastern midnight
  (`src/data/iex_deep.py`), the ITCH clock. Clock offsets between the two venues' stamps are not
  modelled.

## Pre-registration (written 2026-10-28, before any routed 2025 number)

### Data, model, scenario, statistic

- **Day:** 2025-12-12. **Symbols:** the 16 v1 symbols (T65's 12 seen and 4 held-out; the primary
  group of `itch-split-v1`).
- **Model:** the frozen T65 `f2f4__contract` teacher, zero rule (pinned hashes). The INT8 tree is
  reported beside it.
- **Scenario:** `short_k0.5` with routed takes. **Statistic:** the per-symbol-day gain over
  always-post.

### Test (registered in the report as `T77`, with route delays exactly (350000,))

- **Confirmed** iff the day mean is > 0 and the 95% t interval over the 16 symbol-days is above 0.
- **Refuted** iff the day mean is ≤ 0.
- **Not confirmed** otherwise.

T70's day rule is reported as well (with one day it only asks for a positive day mean).

### Descriptive (exploratory)

- The same run with IEX read at the take's time (delay 0), to show what the speed bump costs a
  router.
- The change against the single-venue number (+1,408) and in always-post.
- Routing activity: the share of covered reference cells whose take cost changed.

### Prediction, stated now

- Confirmed, with a gain below the single-venue +1,408. IEX's displayed book is thin for most of
  these symbols, so few takes change; T76 found 1.3% of cells changed when Nasdaq was the posting
  venue.
- The delay-0 run's gain is within 10% of the delayed run's. The speed bump can only remove IEX
  liquidity, which makes both the take now and always-post's deadline take dearer, so its effect
  on the gain is small when few takes route.

## Run

In `results/t77-iex-routed/` (`run.sh`), for delay D in {350000 (registered), 0 (descriptive)}:
1. the frozen models (`itch_saving_oot models --source results/t65-saving-fidelity/models`);
2. T65's components for 2025-12-12;
3. `itch_saving_fresh day data/itch/derived --day 2025-12-12 --route data/venues/iex/derived
   --route-delay-ns D` for each symbol;
4. `itch_saving_fresh report --split manifests/itch-split-v1.json --day 2025-12-12`.

**Fixed after this point.** After any routed number is seen, do not change the day, symbols, delay, levels, fees,
scenario, model or verdict rule.

## Results

**Run.** 2026-10-28 at the pre-registration commit `abd4782`
(`results/t77-iex-routed/run.sh`). All 16 symbol-days were rebuilt with routed takes and checked
against T65's components; none was excluded. The report registers the delayed run as `T77`.

**Verdict: confirmed.** Frozen teacher, zero rule, `short_k0.5`, takes routed across Nasdaq and IEX:

| Run | Gain over always-post | t over 16 symbol-days | Positive | Median, weighted | INT8 tree | Cells changed |
|---|---:|---|---:|---|---:|---:|
| **IEX behind the 350 µs bump (registered)** | **+1,326** | **[430, 2,223]** | 15 of 16 | +829, +931 | +1,161 [380, 1,943] | 13.9% |
| IEX read at the take's time (descriptive) | +1,486 | [593, 2,379] | 15 of 16 | +973, +1,095 | +1,344 | 15.1% |
| Nasdaq only (T75's frozen column) | +1,408 | | | | | |

- Always-post's own saving (per covered candidate) is 2,322 single-venue, 2,248 routed behind the
  bump and 2,074 routed without it.
- Without CETX the registered gain is +1,338 [374, 2,303], 14 of 15 positive.

**Predictions.**
- Confirmed, with a gain below single-venue: **held** (+1,326 against +1,408).
- "Few takes change": **wrong**. 13.9% of covered cells change cost, against 1.3% on T76's 2019
  Nasdaq days. IEX's displayed book often improves on Nasdaq's for these 2025 symbols.
- Delay-0 within 10% of the delayed gain: **narrowly wrong**. It is 12% higher (+1,486).

**Reading.**
- **The 2025 gain survives routing to IEX.** It moves by −6% with the speed bump, +6% without it.
  T76's halving on 2019 Nasdaq days does not recur here.
- **The speed bump matters for the router.** Reading IEX 350 µs later shrinks the share of cells
  whose take cost changes from 15.1% to 13.9% and lowers the gain by 160. Ignoring the
  bump would have overstated the routed gain.
- **Caveats.** One day, already scored by T65 and T75, so this is a robustness check, not a fresh
  test. Two venues of the many a router would reach. Displayed liquidity only; IEX's large hidden
  midpoint volume is not modelled. The contract taker fee is charged on IEX too. Clock offsets
  between the venues are not modelled.

---
id: T79
title: Do IEX-routed takes keep the saving gain on 2025-11-28, and over five days?
depends: T78
---

# T79: IEX-routed takes on 2025-11-28, and the five-day pool

**Question.** T78's four-day routed pool is confirmed, but its interval only just clears zero
([51, 3,011]). 2025-11-28 is the last day with Nasdaq ITCH and the frozen model's components
(T65's second sealed day) for which IEX DEEP+ is published (DPLS, 4,313,169,306 bytes). Does the
routed gain hold there, and does the five-day pool stay above zero?

**Why.**
- It is the only remaining day that can add to the routed pool without new paid data.
- 2025-11-28 is a half session (the day after Thanksgiving, close 13:00). It was scored by T65 under
  its own scenarios but never under `short_k0.5` or with routed takes. No IEX file for it has been
  downloaded or read.

## Method

Exactly T77's and T78's: post and fills on Nasdaq; both takes walk the consolidated displayed book
of Nasdaq and IEX, IEX read 350,000 ns after the take is sent; 32 levels per venue,
`shortfall_ticks` 1, contract taker fee on every take; checked against T65's components. The IEX
file is fetched, size-checked, hashed, extracted for the 16 v1 symbols and deleted as in T78, with
T78's extraction checks; a failed check makes the day missing.

## Pre-registration (written 2026-10-28, before the IEX file for 2025-11-28 is downloaded)

- **Model:** frozen T65 `f2f4__contract` teacher, zero rule (pinned hashes); INT8 tree beside.
- **Scenario:** `short_k0.5`, routed. **Statistic:** per-symbol-day gain over always-post; the day
  mean is the equal-weight mean of the day's 16 primary symbol-days.
- **(a) 2025-11-28 alone** (registered as `T79`): T77's rule.
  - **Confirmed** iff the day mean is > 0 and the 95% t interval over the 16 symbol-days is above 0.
  - **Refuted** iff the day mean is ≤ 0. **Not confirmed** otherwise.
- **(b) Five-day pool** with T77's and T78's routed days (registered as `T79 pooled`): T72's rule.
  - **Confirmed** iff the 95% t interval over the 5 day means is above 0.
  - **Refuted** iff the mean of the day means is ≤ 0. **Not confirmed** otherwise.

### Descriptive

- The single-venue `short_k0.5` gain on 2025-11-28 (a day stage without `--route`; exploratory).
- Routing activity: the share of covered reference cells whose take cost changed.

### Prediction, stated now

- (a) confirmed. In T65 the seen symbols' interval on this day included zero under its walk
  scenario, so (a) is the less certain of the two.
- (b) confirmed, with an interval narrower relative to its mean than T78's four-day pool.

## Run

`results/t79-iex-11-28/run.sh`: download and extract; models; T65's components for 2025-11-28;
`day --route data/venues/iex/derived --route-delay-ns 350000` (`routed/`) and without `--route`
(`single/`); `report --day 2025-11-28` for each; `report` on the five days with T77's and T78's
extras linked (`pooled/`).

**Fixed after this point.** After any routed number is seen, do not change the day, symbols, delay, levels, fees,
scenario, model or verdict rules.

## Results

**Run.** 2026-10-28 at the pre-registration commit `1923d49`
(`results/t79-iex-11-28/run.sh`).
- **Data.** DPLS 2025-11-28: 4,313,169,306 bytes (matches the listing), SHA-256 `03b0663a…2256`;
  121,986,236 packets, 148,115,121 messages, 5,122,532 kept; 0 sequence gaps, 0 truncated segments,
  0 unknown references, 0 overfills, every book empty at the end. The pcap was deleted.
- All 16 symbol-days were rebuilt (routed and single-venue) and checked against T65's components;
  none was excluded.

**Verdicts (frozen teacher, zero rule, `short_k0.5`, IEX read 350 µs late):**

| Test | Gain | Interval | Positive | Verdict |
|---|---:|---|---:|---|
| (a) 2025-11-28, routed | +2,455 | t over 16 symbol-days [−970, 5,880] | 16 of 16 | **not confirmed** |
| (b) five-day pool, routed | **+1,716** | t over 5 day means **[592, 2,840]** | 5 of 5 days, 72 of 80 symbol-days | **confirmed** |

- **(a) not confirmed:** the day mean is positive and every symbol-day gains, but one symbol-day
  (TWG, +26,465) is so much larger than the rest (next largest +2,361) that the symbol-day
  interval reaches zero. The median is +693.
- **(b) confirmed:** day means +2,455 (11-28), +1,326 (12-12), +745, +1,176, +2,876 (2026).
  The interval is far tighter than T78's four-day [51, 3,011].
- **INT8 tree:** (a) +2,655 [−1,332, 6,642]; (b) +1,678 [512, 2,844].
- **Without CETX:** (b) +1,794 [681, 2,907].
- **Descriptive:** the single-venue gain on 2025-11-28 is +2,537, so routing keeps 97% of it.
  Routing changes the take cost on 10.1% of covered cells. Always-post's own saving is near zero
  on this half session (−134 routed, −14 single-venue).

**Predictions.** (a) confirmed: **wrong** (positive on every symbol-day, but the interval is too
wide). (b) confirmed with a relatively narrower interval: **held**.

**Reading.**
- **Over the five 2025-2026 days the routed gain is +1,716 with a day-level interval well above
  zero.** This is now the strongest single statement of the result: frozen model, conservative
  pricing, takes routed to IEX behind its speed bump, five days not used in training.
- **One day cannot carry a symbol-day interval when one symbol dominates.** The unanimous signs on
  2025-11-28 (16 of 16) say more than its interval; the pre-registered rule, though, is the
  interval, so (a) stays not confirmed.
- **Caveats.** 2025-11-28 is a half session; two venues; displayed liquidity only; the contract
  taker fee on IEX; all five days were scored single-venue before, so only the routing is new.

**Addenda (2026-10-30, after review; no verdict changes).**
- **Order of events** (`results/t79-iex-11-28/STATUS`, UTC; the commit time is EDT, UTC−4). The
  card was committed at 21:03:18. The run started at the pre-registration commit at 21:03:48,
  downloaded the 4.3 GB file by 21:04:37, extracted it by 21:05:56, and wrote the pooled report
  at 21:07:58. So the IEX file was downloaded after the card was committed.
- **More data checks.** 0 clamped timestamps. The `replay_book` anomaly counters are all zero,
  including 0 crossed-book events.
- **Nasdaq alone on the five days** (descriptive, `results/t79-iex-11-28/pooled-single/`): +1,782,
  t over the day means [675, 2,888], 73 of 80 symbol-days positive. The routed pool (+1,716) keeps
  96% of it.

---
id: T78
title: Does the saving gain survive IEX-routed takes on the 2026 days?
depends: T77
---

# T78: IEX-routed takes on the 2026 out-of-time days

**Question.** T77 confirmed the gain with takes routed across Nasdaq and IEX on one day,
2025-12-12, which the frozen model had already been scored on. Does it hold on the three 2026 days
(2026-05-15, 05-18, 06-12), five to six months after the training week, with the same routing?

**Why.**
- T77 is a single day. Three more days make the routed result a day-level test, and pooled with
  T77's day an interval over four day means.
- IEX DEEP+ is published for these days (`https://iextrading.com/api/1.0/hist`, feed `DPLS`):
  11,905,260,029, 14,210,389,328 and 14,691,476,825 bytes. No IEX file for them has been
  downloaded or read before this card.

## Data

For each day, one at a time: fetch the `DPLS` pcap with a fresh pre-signed link; check its size
against the listing; record its SHA-256; extract the 16 v1 symbols with `iex_extract extract`
into `data/venues/iex/derived/<day>/`; delete the pcap (as in T59). IEX's Historical Data Terms of
Use apply; the derived files are not redistributed. `docs/DATA.md` records sizes, hashes and the
extraction counters afterwards.

## Method

Exactly T77's: the post and fills on Nasdaq; both takes walk the consolidated displayed book of
Nasdaq and IEX, IEX read 350,000 ns after the take is sent; 32 levels per venue, `shortfall_ticks`
1, the contract taker fee on every take; checked against T66's components for these days.

## Pre-registration (written 2026-10-28, before any IEX file for these days is downloaded)

- **Model:** the frozen T65 `f2f4__contract` teacher, zero rule (pinned hashes); INT8 tree beside.
- **Scenario:** `short_k0.5` with routed takes. **Statistic:** the per-symbol-day gain over
  always-post; the day mean is the equal-weight mean of the day's primary symbol-days.
- **(a) Three 2026 days** (registered as `T78`, route delays (350000,)): T70's rule.
  - **Confirmed** iff the mean of the day means is > 0 and all 3 day means are positive (the 75%
    share needs 3 of 3).
  - **Refuted** iff the mean of the day means is ≤ 0. **Not confirmed** otherwise.
- **(b) Four-day pool** with T77's 2025-12-12 (registered as `T78 pooled`): T72's pooled rule.
  - **Confirmed** iff the 95% t interval over the 4 day means is above 0.
  - **Refuted** iff the mean of the day means is ≤ 0. **Not confirmed** otherwise.
- A day whose IEX extraction fails a check (sequence gaps, unknown references, overfills, a book
  not empty at the end) is reported as missing and counts against both verdicts. It is not
  replaced.

### Descriptive

- The single-venue frozen day means for the same days (T75's descriptive column: +906, +1,141,
  +2,916) against the routed ones, and always-post's saving.
- Routing activity: the share of covered reference cells whose take cost changed.

### Prediction, stated now

- (a) and (b) confirmed. Each routed day mean is within 15% of its single-venue value, as on
  2025-12-12 (−6%).

## Run

`results/t78-iex-2026/run.sh`: download and extract each day; `itch_saving_oot models`; link T66's
components; `itch_saving_fresh day ... --route data/venues/iex/derived --route-delay-ns 350000`;
`report` on the three days (`three/`) and on the four days with T77's 2025-12-12 extras linked
(`pooled/`).

**Fixed after this point.** After any routed number is seen, do not change the days, symbols, delay, levels, fees,
scenario, model or verdict rules.

## Results

**Run.** 2026-10-28 at the pre-registration commit `dfc0637`
(`results/t78-iex-2026/run.sh`).
- **Data.** All three DPLS files matched the listing's byte count and passed every extraction check
  (0 sequence gaps, 0 truncated segments, 0 unknown references, 0 overfills, every book empty at
  the end). Sizes and SHA-256 values are in `docs/DATA.md`. The pcaps were deleted after
  extraction.
- All 48 symbol-days were rebuilt with routed takes and checked against T66's components; none was
  excluded or missing.

**Verdicts (frozen teacher, zero rule, `short_k0.5`, IEX read 350 µs late):**

| Day | Routed gain | Single-venue (T75 frozen) | Change | Takes changed by routing |
|---|---:|---:|---:|---:|
| 2025-12-12 (T77) | +1,326 | +1,408 | −6% | 13.9% |
| 2026-05-15 | +745 | +906 | −18% | 11.3% |
| 2026-05-18 | +1,176 | +1,141 | +3% | 8.3% |
| 2026-06-12 | +2,876 | +2,916 | −1% | 13.2% |
| **(a) three 2026 days** | **+1,599**, 3 of 3 positive | +1,654 | | |
| **(b) four-day pool** | **+1,531**, t **[51, 3,011]** | +1,593 [151, 3,034] | | |

- **(a) confirmed:** mean of day means > 0 and 3 of 3 days positive. 41 of 48 symbol-days are
  positive; median +465, candidate-weighted +1,285.
- **(b) confirmed:** the t interval over the four day means is above zero, though only just.
  56 of 64 symbol-days are positive.
- **INT8 tree:** (a) +1,525; (b) +1,434 [30, 2,838].
- **Without CETX:** (a) +1,693; (b) +1,604 [155, 3,053].

**Prediction.** Both confirmed: **held**. Each day within 15% of single-venue: **wrong on
2026-05-15** (−18%). The drop is CETX's: its loss deepens from −1,195 single-venue to −3,606 routed
(the day is +1,035 without it).

**Reading.**
- **The routed gain holds out of time.** On the four 2025-2026 days, routing to IEX behind its speed
  bump changes 8-14% of takes and leaves the frozen model's gain at 96% of its single-venue size
  (+1,531 against +1,593).
- **The pooled interval is tight against zero** because the day means range from +745 to +2,876
  over only four days. That spread, not routing, is the main uncertainty.
- **Caveats.** Two venues of the many a router reaches; displayed liquidity only; the contract
  taker fee on IEX; venue clocks taken as aligned; 2026-05-15 to 06-12 were already scored
  single-venue by T66 and T75, so only the routing is new.

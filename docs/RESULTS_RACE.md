# Race timing from public ITCH: competing reaction times

This file measures how fast other participants react to a sweep on Nasdaq,
using public ITCH sample data, and what that means for an order that arrives
at a given latency.

**Main result.** After a sweep that empties the touch, cancels come mostly
20–200 µs later, with a peak at 33.5 µs. Replayed against that distribution,
the benefit of the learned cancel stays within 1% of its zero-latency value
up to 13 µs [9, 26] and within 5% up to 107 µs [66, 192]. This is the
minimum sufficient latency (MSL).

**Status:** exploratory research output on public sample data. It is not a
race-win probability for any strategy, and it is not a latency claim for our
hardware. The sections up to "Limits" measure competitors' reaction times on
the primary week; the last section uses them for the probabilistic race
replay and the minimum sufficient latency.

**Sources** (regenerable; `results/` is not in Git):
- per symbol-day: `python -m src.commands.itch_race_timing <day>/<SYMBOL>.npz`,
  all 16 symbols on all 5 sample days (80 symbol-days);
- pooled: `python -m src.commands.race_timing_summary <reports> --output-dir
  results/race-timing-summary`, which writes `summary.json`,
  `after_share.csv`, `density.csv`, `windows.csv` and `event_pairs.csv`.

**Method** (`src/research/race_timing.py`). Triggers are sweeps that empty the
touch, with bursts at one timestamp merged, per side: 847,585 over the 80
symbol-days. Responses are the first cancel at the new touch on the same side,
the first cancel at the touch on the other side, and the next same-side sweep.
The life-table hazard of the first response at each lag after a trigger,
censored at the next same-side sweep, is taken minus the hazard after placebo
anchors: *jitter* (triggers shifted by ±1–5 ms) or *uniform* (random times).
That difference, as a density, is the reaction-time distribution of whoever
responds because of the trigger. An injected synthetic agent with a known
latency is recovered (`tests/test_race_timing.py`). Pooling is
trigger-weighted over symbol-days, with 1,000 bootstrap resamples of
symbol-days.

## Results

**Excess responses per trigger, by lag window.** Both placebo kinds are
shown; they agree up to 200 µs.

| Window | Same-side cancel, jitter / uniform | Other-side cancel, jitter / uniform | Next sweep, jitter / uniform |
|---|---|---|---|
| 0–1 µs | 0.004 / 0.004 | 0.004 / 0.005 | 0.000 / 0.000 |
| 1–20 µs | 0.086 / 0.090 | 0.040 / 0.045 | 0.008 / 0.009 |
| 20–50 µs | 0.303 / 0.305 | 0.176 / 0.181 | 0.027 / 0.028 |
| 50–200 µs | 0.199 / 0.205 | 0.297 / 0.305 | 0.034 / 0.039 |
| 0.2–2 ms | 0.147 / 0.178 | 0.304 / 0.316 | −0.044 / 0.118 |

**Share of triggered responses that come at a lag of L or later.** Pooled
over the jitter placebo, with the 95% bootstrap band over symbol-days.

| L | Same-side cancel | Other-side cancel |
|---|---|---|
| 1 µs | 0.994 [0.994, 0.995] | 0.995 [0.995, 0.996] |
| 10 µs | 0.937 [0.929, 0.944] | 0.972 [0.969, 0.975] |
| 30 µs | 0.754 [0.732, 0.773] | 0.910 [0.900, 0.920] |
| 100 µs | 0.297 [0.272, 0.326] | 0.497 [0.463, 0.533] |
| 1 ms | 0.020 [0.016, 0.026] | 0.106 [0.085, 0.128] |

The 1 µs row is dominated by coincident events (finding 2), not by
competitors anyone could beat.

Excess mass per trigger is 0.68 [0.62, 0.74] for the same side and 0.84
[0.81, 0.87] for the other side. Both densities peak at 33.5 µs.

## Findings

1. **Participants react to a sweep mostly 20–200 µs later, with a peak at
   about 34 µs.** This is order-by-order evidence near the ~29 µs mode that
   Noble, Rosenbaum and Souilmi (arXiv 2603.24137) report on aggregated MBP-10
   data, split by response type and net of a placebo baseline. The two placebo
   kinds agree to within about 0.005 per window up to 200 µs.
2. **The excess within 1 µs is small (0.4% of triggers) and is most likely not
   a reaction.** A participant receiving the feed and getting an order back to
   the matching engine within 1 µs is not physically plausible, so this
   residue is most likely coincident events.
3. **The share table is the competitors' exchange-to-exchange reaction
   distribution.** For same-side cancels, 94% come 10 µs or more after the
   trigger, 75% at 30 µs or more and 30% at 100 µs or more. Each lag includes
   the competitor's feed receipt, decision and order entry. A latency L of our
   own is comparable only if it is measured the same way. The on-chip
   0.44–0.58 µs (board guide, protection) is computation alone and is **not**
   such an L. No exchange-to-exchange latency of ours exists.
4. **The placebo gate passes.** Placebo "sweeps" (the triggers shifted by ±1–5
   ms, measured against a uniform-placebo baseline with the same censoring)
   show almost no microsecond excess. For same-side cancels at 20–50 µs the
   excess is 0.005 against 0.303 for real sweeps; on the other side it is
   0.007 against 0.176.
5. **Follow-on sweeps are only weakly excited by a sweep** (0.07 per trigger
   in the microsecond windows). At long lags the jitter placebo's own excess
   dominates, so the total mass is negative (−0.59). Do not use that row's
   shares.

## By symbol

Same-side cancels after real sweeps, trigger-weighted over each symbol's five
days (jitter placebo). The reaction is in every symbol. The placebo gate in
the 20–50 µs band stays at or below 0.010 everywhere. The median peak lag is
21.5–36.5 µs (TWG, the thinnest, is 50.5 µs).

## Limits

- **Exchange time.** Lags are measured between Nasdaq exchange timestamps, so
  each one is a competitor's full loop: feed receipt, decision and order
  entry. Comparing our hardware needs our own loop measured the same way,
  which needs co-location, a feed handler and order entry.
- **Not a win probability.** This measures who reacts to a visible trigger and
  when, not who would win a specific race. Responses to signals that the ITCH
  feed does not show, such as other venues, are not measured.
- **Sample.** One week, 16 symbols. Censoring at the next sweep shortens the
  observable window in busy periods.

## Probabilistic race replay and minimum sufficient latency

Source: `results/race-replay/SUMMARY.md` (`p_win.csv`,
`value_curve.csv`, `msl.csv`, `paired_tests.csv`, `validation.csv`). Sealed
test day 2025-12-12 (12 seen, 4 held-out symbol-days); the P(win) population
curves pool all 80 symbol-days and nothing is fitted to the test day.

The excess-reaction density above gives P(win | L) for an arrival at
exchange-to-exchange latency L; the INT8 tree cancel (the protection model of
[RESULTS_PROTECTION.md](RESULTS_PROTECTION.md)) is replayed at L.

| Quantity | 1 µs | 10 µs | 30 µs | 100 µs |
|---|---:|---:|---:|---:|
| P(win), same-side cancel | 0.993 | 0.921 | 0.689 | 0.113 |
| P(win), other-side cancel | 0.992 | 0.952 | 0.847 | 0.143 |
| P(win), follow-on sweep | 1.000 | 0.969 | 0.706 | 0.208 |
| Tree-cancel benefit over keep (seen) | 1133 | 1130 | 1107 | 1080 |

The minimum sufficient latency (MSL) is the first crossing of the benefit out
of a two-sided band of relative width p around its L = 0 value, log-linearly
interpolated on the latency grid. On the benefit it is 13 µs [9, 26] at 1% and
107 µs [66, 192] at 5% (seen; held-out 11 µs and 80 µs). A paired value test
gives 1 vs 10 µs at +6.1 (sign-flip p 0.002).

**Caveats.** The validation gate passed (injected competitor recovered to
0.034; placebo and known-answer checks). P(win) values are still **estimated
bounds, not point-identified**: negative placebo bins are clipped, and our own
latency spread and invisible losing messages are not identified. The p-values
are unadjusted. L is exchange-to-exchange; the on-chip 0.44-0.58 µs
(protection) is one component of it.

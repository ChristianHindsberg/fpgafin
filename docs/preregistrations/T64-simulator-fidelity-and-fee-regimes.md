---
id: T64
title: Simulator fidelity and fee regimes, audit fixes F1-F5 as named options
depends: must-complete framing study
---

# T64: Simulator fidelity and fee regimes

**Question.** How much do the headline numbers move under the audit's
findings F2-F5, and does any sign change? The numbers are Gate A
always-post and tree top 10% (held-out, 1 µs, pessimistic), the protection
tree's cancel and move values (100 ns, pessimistic), and the must-complete
always-post saving (held-out, 100 ns, pessimistic).

**Findings (from an independent audit, each checked against the code).**
- **F2** (`src/replay/itch_queue_sim.py`): any same-side execution at a
  price worse than our order sets `fill = remaining` ("sweep-through"). The
  aggressor would have traded with us at most the shares it executed at the
  worse prices. Example: our buy at 9.995 with nothing ahead, real bid
  10.00 x 300; a 301-share sell takes 300 at 10.00 and 1 at 9.99, so we
  fill 1, not 100.
- **F3** (`src/research/itch_protection.py`): the "move" reposts
  `ORDER_SHARES` instead of the unfilled shares. Its price is the original
  price minus one tick, but its queue is that of one tick behind the touch at
  the trigger, as the docstring says. The two agree only while the touch has
  not moved.
- **F4** (`src/research/must_complete.py`): take-now is priced at the far
  touch at the decision event, with zero latency and unlimited depth. The
  deadline take also ignores depth.
- **F5** (`src/research/contract_itch.py`): the assumed $0.0020 rebate is
  above the Nasdaq default tiers ($0.0013 Tape C, $0.0018 Tapes A/B; top
  tier $0.00305; `docs/DATA.md`). The SEC's 2024 Reg NMS amendment caps
  access fees at $0.0010; compliance is reportedly November 2026, which is
  not verified here.
- **F1**: the held-out intervals are percentile bootstraps over n = 4
  symbol-days from one day; they are too narrow.

**Rule.** Every fix is a named option whose default reproduces `itch-v1`
bit for bit. The contract hash, labels, dataset files, models and generated
artifacts are unchanged.

## Implementation

- F2: `simulate_orders(..., sweep_cap=False)`. With the option on, a
  worse-price execution fills us for its own executed shares. Summed over
  one sweep's messages, that is the cumulative worse-price amount, still
  capped by what remains of our order.
- F3: `protection_value(..., move_fix=False, sweep_cap=False)`.
  `build_protection_day` also returns `row_move_price`, one tick behind
  the touch at the monitoring event. With the option on, the move reposts the
  unfilled shares at that price, with its displayed queue.
- F4: `saving_half(..., take_now_half=None, deadline_take_half=None)`
  overrides the two take legs. `src/replay/book_depth.py` walks the
  displayed far-side depth, and `src/research/sim_fidelity.walked_takes`
  prices take-now after the last event before `decision + L`. That is the
  posted order's own race bounds: optimistic 30 µs early and ahead of
  same-timestamp events, pessimistic 30 µs late and behind them. Both takes
  walk the depth: take-now for `ORDER_SHARES`, the deadline take for the
  unfilled shares.
- F5: `sim_fidelity.FEE_REGIMES`, (taker, rebate) pairs in half price(4)
  units:
  - (0.0030, 0.0020), the contract;
  - (0.0030, per-tape default);
  - (0.0030, 0.00305);
  - (0.0010, 0.0008), (0.0010, 0.0005) and (0.0010, 0).

  Every value is linear in the fees, so the regimes are applied after
  simulation:
  - Gate A and protection: `rebate2 * covered - adverse`;
  - must-complete: `+ filled * (taker2 + rebate2 - 100)`.

  The tape comes from the ITCH Stock Directory (`R`) Market Category, read
  from the start of the raw day file (`itch_fidelity tape`).
- F1: `paired_tests.t_interval` gives a Student-t interval and p-value
  (stdlib incomplete beta, no new dependency). It is reported next to the
  bootstrap and the exact sign-flip p.
- `src/commands/itch_fidelity.py`, stages `tape`, `day` and `report`.
  `report` writes `report.json`, `cells.csv`, `headline.csv` and
  `run_info.json`. It covers the variants `baseline`, `f2_sweep_cap`,
  `f3_move_fix`, `f4_take_latency` and `all`, crossed with every fee
  regime. Each cell is paired against baseline at contract fees.
- Tests: `tests/test_sim_fidelity.py`. They cover the 101-share example, a
  partly filled move, a take that walks two levels, take-now at arrival,
  bit-identical defaults, fee linearity, a tape read from a truncated gzip
  prefix, t quantiles, and a day-then-report command run.

## Pre-registered predictions (written 2026-10-26, before any run)

Held-out symbols, sealed day 2025-12-12, cells as above. Baseline (published):
Gate A always-post −862, tree top 10% −32.3; protection held-out keep
−1,257, tree cancel −34.4, tree move −520.5; must-complete always-post
+1,432.

- **P1 (F2).** Gate A always-post becomes less negative but stays
  negative, on held-out and seen symbols.
- **P2 (F5, Tape-C default).** The must-complete always-post saving falls
  by about 270 units per candidate: (0.0013 − 0.0020) is −14 half units
  per filled share, at about 19 filled shares per candidate.
- **P3 (F5, $0.0010 cap).** Under every cap regime the held-out
  must-complete always-post saving falls below +300 per candidate.

Not predicted, reported as found: F3 on the move value and F4 on the
must-complete saving.

## Run

```
# frozen inputs: the canonical results/itch-models and results/itch-protection (tree threshold 25)
python -m src.commands.itch_fidelity tape <S121225-v50.txt.gz prefix> --split manifests/itch-split-v1.json --output results/t64-fidelity/tapes.json
python -m src.commands.itch_fidelity day data/itch/derived --split manifests/itch-split-v1.json --models results/itch-models --protection results/itch-protection --symbol <S> --output-dir results/t64-fidelity   # 16 processes
python -m src.commands.itch_fidelity report --split manifests/itch-split-v1.json --models results/itch-models --tapes results/t64-fidelity/tapes.json --output-dir results/t64-fidelity
```

## Results

Run on 2026-10-26 from clean `7a363f0` (`run_info.json`: `git_dirty`
false). The 16 `day` processes ran 4 at a time, 2 threads each; the largest
(TQQQ) took 1 min 56 s and 6.6 GB. The run covered 2025-12-12 and the
second sealed day 2025-11-28. Outputs: `results/t64-fidelity/` and
`results/t64-fidelity-2025-11-28/` (`headline.csv`, `cells.csv`,
`report.json`, `run_info.json`, `tapes.json`).
- Tapes come from the Stock Directory in the first 1 MiB of a 16 MiB
  ranged download of each raw day file from `emi.nasdaq.com`. QBTS is N
  (Tape A); BMNR (A) and SOXL (P) are Tape B; the other 13 are Q, G or S
  (Tape C). Both days agree.
- Baseline reproduces the published cells exactly: must-complete +1,432.5
  held-out and +812.2 seen, Gate A −861.8, protection −1,256.6 / −34.4 /
  −520.5.
- Depth walk: zero touch mismatches and zero short walks in every
  symbol-day; take-now walks 1.0-1.5 levels on average.

Held-out, 2025-12-12, pessimistic. Each cell gives the mean, the t interval,
and the change against baseline with its sign-flip p:

| Cell | baseline | F2 | F3 | F4 | Tape default | $0.0010/$0.0008 | all + $0.0010/$0 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Gate A always-post, 1 µs | −862 [−1,954, 230] | −859 (+3, p 1.0) | = | = | −968 (−107, p .125) | −1,183 (−321) | −1,393 (−531) |
| Gate A tree top 10% | −32.3 [−72, 7] | = | = | = | −35.7 | −41.5 | −47.6 |
| Protection cancel − keep, 100 ns | +1,222 [−290, 2,734] | +1,217 (−5) | = | = | +1,375 | +1,673 | +1,968 |
| Protection move − keep, 100 ns | +736 [−125, 1,597] | +732 (−4) | +728 (−8, p .875) | = | +834 | +1,008 | +1,166 |
| Must-complete always-post, 100 ns | +1,432 [−1,446, 4,311] | +1,424 (−9, p .125) | = | +1,625 (+192, p .5) | +1,326 (−107) | +576 (−857) | +536 (−896) |

Verdicts:
- **P1, partly refuted.** Gate A always-post stays negative in every
  scenario on both days, but it does not become reliably less negative.
  The change is +3.3 held-out and −12.6 seen (9 of 10 changed seen
  symbol-days fall, sign-flip p = 0.006) on 2025-12-12, and +0.1 / +21.3
  on 2025-11-28.
- **P2, refuted.** The Tape-default rebate lowers must-complete always-post
  by 107 held-out and 113 seen, not about 270. About 8 shares fill per
  candidate, not 19.
- **P3, refuted.** Under the $0.0010 cap the held-out saving is +576, +496
  and +362 (rebates 8, 5 and 0), all above +300. With every fix it is
  +750 and +536.
- **Signs.**
  - Held-out on 2025-12-12: no headline sign changes in 30 scenarios.
  - Seen must-complete always-post turns negative only under F2 with
    ($0.0010, $0): −24.
  - 2025-11-28 seen must-complete is negative already at baseline (TWG,
    half session).
- **F1.** Every held-out t interval includes zero, although the bootstraps
  excluded it. At n = 4 the held-out signs are consistency checks, not
  findings. Seen t intervals still exclude zero for Gate A always-post and
  protection cancel − keep.
- **F4** is the largest simulator effect. It raises the must-complete saving
  (always-post +432 seen, t [98, 767]; tree top 10% −501 to −303 held-out,
  4 of 4).

Write-up: `docs/RESULTS_ITCH.md` "Simulator fidelity and fee regimes (T64)".

Open issues:
- The $0.0010 compliance date is not verified.
- The depth walk ignores hidden liquidity and market impact.
- F2 still credits fills from executions at worse prices that a real
  aggressor might not have routed through us (one-venue view).

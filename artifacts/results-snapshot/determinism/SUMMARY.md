# Determinism and shield cost (provisional-smoke-hardware)

From `python -m src.commands.determinism_report`. Board data: `provisional-smoke-hardware`,
c742fd2 (identical to d695697), 50 MHz; tables in results/determinism-c742fd2/. FPGA numbers are on-chip last-byte-to-verdict cycles, **not end-to-end latency**.

## FPGA on-chip cycles, pooled over days (RKLB excluded: failed-closed transcript)

| Mode / action | Decisions | min | p50 | p99 | p99.9 | max | Distinct cycles |
|---|---|---|---|---|---|---|---|
| Posting, all (37 days) | 1,288,630 | 22 (440 ns) | 22 (440) | 23 (460) | 27 (540) | 27 (540) | 22 23 24 25 27 |
| - post accepted | 554 | 24 | 25 | 25 | 25 | 25 | 24 25 |
| Protection, all (8 days) | 289,722 | 22 | 23 (460) | 25 (500) | 29 (580) | 29 (580) | 22 23 24 25 27 29 |
| - move (gate checked) | 68,733 | 24 | 24 | 25 | 29 | 29 | 24 25 29 |

The spread is 22-29 cycles (440-580 ns): bounded, set by the triggering message type
(22 delete/execute/cancel, 23 add, 27 replace) plus 2 cycles for a move through the gate (24, 25, 29 vs 22, 23, 27).

## CPU model-only per call (the lab machine, i7-13700, g++ -O2, taskset core 5, 500k calls, 3 runs)

Load average at start 4.5 (shared machine, uncontrolled).

| Model | p50 ns | p99 ns | p99.9 ns | max ns |
|---|---|---|---|---|
| tree | 357 / 357 / 357 | 459 / 457 / 455 | 512 / 479 / 478 | 4,677 / 5,393 / 4,601 |
| MLP | 1,004 / 995 / 1,001 | 1,500 / 1,407 / 1,415 | 2,880 / 2,456 / 2,649 | 6,199 / 12,602 / 5,135 |

**Different scopes, not a race.** CPU: one warm-cache model call, no feature extraction, no
network or I/O, on a shared machine. FPGA: parse, book, features, model and verdict from the
last ITCH byte. The CPU max is about 4-12x its p99 (tree 10.1-11.8x, MLP 3.6-9.0x) (OS/cache tail); the FPGA max is 1.2x its p50.
A `max` field was added to `model_benchmark.cpp`.

## Shield (risk gate) override cost

- Posting, 37 days: 554 posts, **0 refused**.
- Protection, 8 days: 68,733 moves reach the gate; **9,645 refused (14.0%)**. Cancels and
  keeps bypass it. All refusals fall on the four symbol-days whose accepted moves hit exactly
  10,000 (= 1,000,000 max position / 100 shares): BMNR 60, CIFR 1,993, IREN 787, SOXL 6,805.
  Under-cap days had none. The demo limits are not ~0 here: replay never fills, so exposure
  only grows. Reason codes are not stored; "position cap" is inferred from the exact-10,000.
- **Value cost: not computed.** Transcripts hold no per-decision value, the board protection
  thresholds are percentiles (a mechanism check, not a policy), and **no Python risk-gate
  reference exists in src/** (only inline test checks), so the realistic-limit simulation was skipped.

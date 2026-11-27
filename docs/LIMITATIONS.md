# Limitations: threats to validity and gaps in the run records

This page lists what is weak in the study. The first part covers the modelling
choices and sample limits that could change a conclusion. The second part covers
the run records: for some reported numbers, the record that ties the number to an
exact command at a clean commit is incomplete.

## Threats to validity

Each entry states the decision, what it could change, and what would settle it.
"Held-out" means the four held-out symbols on the sealed test day 2025-12-12; units
are half price(4) × shares per candidate. T64 numbers are from
`docs/RESULTS_ITCH.md`, "Simulator fidelity and fee regimes".

**1. Fills from worse-price executions and crossing adds ignore the queue ahead.**
In the `itch-v1` replay (`src/replay/itch_queue_sim.py:114-119`), an execution at a
price worse than our resting order, or a new opposite-side order that rests at a price
crossing ours, fills our order without first consuming the shares queued ahead of it.
This is the frozen `itch-v1` rule, pinned by `tests/test_itch_pipeline.py` and
`tests/test_pricing_pins.py`. It is optimistic about fill counts. The size has not
been measured and the sign of the effect on value is not known in advance: fills
during a sweep are usually adverse, which makes posting look worse, but they also
complete must-complete orders that would otherwise pay to take. The related quantity
rule was measured: T64's F2 (a worse-price execution fills only the shares it
executed) moved Gate A always-post from −862 to −859 held-out and by −12.6 seen, left
the tree's top-10% value at −32.3, and changed no held-out sign. To settle it, count
the share of fills, and of value, taken while the queue ahead is above zero; if that
share is material, rerun Gate A, the curve and the race replay with a rule that
consumes the queue first.

**2. Gate A, the latency-to-value curve and the race-window estimates were not rerun
under F2.** T64 measured Gate A under F2 (above; no sign change in 30 scenarios). The
latency-to-value curve and the race replay (P(win | L), the protection value curve and
the minimum sufficient latency) use the frozen rule. The saving-model results
(T65-T79) already use F2 and F4 (the `f2f4__contract` fit). Expected effect: small for
the curve, by analogy with Gate A at 1 µs; unknown for the race replay, whose value
comes from cancels and moves near sweeps, where F2 acts. Rerunning `itch_curve` and
`itch_race_replay` with the F2 option and reporting both versions would settle it.

**3. Four held-out symbol-days per day.** Held-out intervals rest on n = 4. In T64's
F1 analysis the percentile bootstrap excludes zero for the three held-out headline
cells, but the Student-t interval does not: Gate A always-post [−1,954, +230],
protection cancel − keep [−290, +2,734], must-complete always-post [−1,446, +4,311];
the exact sign-flip p is 0.125, 0.125 and 0.25. So the held-out signs are not
established at conventional levels. On the 12 seen symbols the t intervals exclude
zero for Gate A always-post ([−1,206, −297]) and protection cancel − keep ([+526,
+1,682]) but not for must-complete always-post ([−680, +2,304]). More sealed days with
the same frozen models would settle it; the saving-model results address this with
day-level tests over 4-7 days.

**4. The replay assumes no market impact.** Our simulated order never enters the real
book: other participants do not see it, react to it, or trade against it instead of
someone else, and our takes do not move later prices. For one 100-share order at a
time this is a common approximation, but it is untested here and it is optimistic
about both fills and markouts for any strategy that would trade often. It cannot be
settled by replay; it needs live or exchange-simulator evidence.

**5. One training week.** The `itch-v1` models were trained on three days of one week
(2025-12-08 to 12-10, with 12-11 for validation and 12-12 sealed) of free sample data
for 16 symbols. They are research models, not a market policy. Out-of-time days
(2019-2021, 2026, 2025-11-28) test transfer of the frozen models but do not widen the
training set; T75's era fit is the only refit on other years. Results may not hold for
other symbols, venues or market regimes. More training days, or a rolling refit, would
settle it.

## Gaps in the run records

Each run writes a record of its command, commit and tree state. The results below
have no recorded commit, a dirty tree, or no record. Their numbers were not rerun,
because a rerun needs the ITCH event files and long compute.

- **Latency-to-value curve:** no commit recorded; the record was written afterwards
  from the documented command. Its −32.3 and −862 agree with the clean T64 baseline.
- **On-chip capacity count (37 of 80 symbol-days exact):** no commit recorded. The
  board replays (37 of 37 exact) cross-check the count.
- **Frozen `itch-v1` models and Gate A:** dirty tree at `6c97c89`; the training
  options are not recorded. The models are not retrained, because retraining is not
  bit-stable for the MLP across OS and thread counts.
- **Determinism summary:** dirty tree at `c742fd2`; a clean record at the same
  commit is cited next to it.
- **T75 frozen comparison and era fit:** commands and times recorded, no commit. The
  T75 test (+693 [420, 967]) is clean at `e603d4e`.
- **Out-of-context synthesis numbers:** report files only, no run record (RTL commit
  `d695697`; order book at `c742fd2`). A second pass at clean `1551ae8` constrains
  the clock before synthesis and gives different numbers (tree 2,520 LUTs, +7.957 ns;
  book 11,524 LUTs, +2.703 ns); the reported numbers were left as reported.

Some records at a clean commit were written by hand after the run, with a
description in place of the exact command line: the full-day book check, the Vivado
directive sweeps, the value teachers and the date check. Nothing checks a hand-written commit against the outputs.

Extracted event files are loaded without checking their SHA-256 against the
extraction manifest (`src/commands/itch_extract.py:153`), so a stale or substituted
event file would go unnoticed.

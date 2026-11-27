---
id: T74
title: Rerun the shortfall-priced saving results after the depth-walk bug fix
depends: T68, T72
---

# T74: The shortfall-pricing bug and the corrected results

**What was wrong.** `src/replay/book_depth.py` `_walk` priced a depth
shortfall with a lot counter that reused `j`, the event index of its outer
loop.
- After the first short walk in a call, the query cursor compared against the
  corrupted index and never advanced again.
- So every later take-now and deadline walk in that call cost nothing: zero
  levels and zero notional, without being flagged short.
- Only `shortfall_ticks > 0` takes that branch: T68's `short*` scenarios and
  the fresh-day `short_k0.5` scenario (T70, T72, T73). T64, T65, T66 and every
  default walk are unaffected.
- **How it was found.** T73's day-stage consistency check stopped on PSX WVE
  2019-03-27: the shortfall saving changed although no counted walk was
  short. An isolated test of the kernel showed that only 87 of 552 identical
  queries were walked with `shortfall_ticks` 1.
- **Fix.** Commit `fca236f`. A regression test walks several queries in one
  call; it fails on the old kernel.

**Which results it touched.** A symbol-day whose shortfall saving equals its
walk saving cannot have hit the bug, because a skipped walk changes the
saving. Each report lists the others as `checks.changed_by_shortfall`:
- T68: CETX on 2026-05-15, 2026-05-18 and 2019-03-27;
- T72: CETX on 2019-01-30;
- T70: none, so T70 is unchanged.

**Rerun.** 2026-10-28 on `fca236f`.
- Those four symbol-days were rebuilt. Every other symbol-day file was
  reused.
- The T68, T72 and seven-day pooled reports were rerun.
- The pre-fix reports are kept as `before-fix/report.json` next to each
  result.
- Nothing else changed: same models, scenarios, statistics and verdict rules.

## Corrected results

**T68 (out of time, six days), teacher zero rule, gain over always-post.**

| Scenario | Before the fix | After the fix |
|---|---:|---:|
| walk, k = 0 / 0.5 / 1 | +1,559 / +1,338 / +1,117 | unchanged |
| short | +878 [−1,230, 2,840] | **+1,571 [716, 2,497]** |
| short_k0.5 (verdict b) | +657 [−1,443, 2,593] | **+1,350 [554, 2,200]** |
| short_k1 | +436 [−1,659, 2,350] | **+1,129 [387, 1,908]** |

- **Verdict (b), execution: "not confirmed" before, now confirmed.** In
  `short_k0.5`, 101 of 111 symbol-days are positive. The median is +734 and
  the weighted mean +1,144. The INT8 tree gains +1,308 [569, 2,089].
- Verdicts (a) baselines (confirmed) and (c) stream features (not confirmed)
  are unchanged.
- **CETX, corrected (`short_k0.5`, teacher):**

  | Day | Gain | Always-post |
  |---|---:|---:|
  | 2026-05-15 | −1,195 | +3,431 |
  | 2026-05-18 | +2,016 | −6,650 |
  | 2019-03-27 | −216 | +1,367 |

  - The "thin-book failure" (T68's CETX losses of tens of thousands per
    candidate) was an artifact of the bug.
  - T70's exploratory CETX guard figures (−61,352 and −86,217) came from the
    same files and are void.

**T72, teacher zero rule (`short_k0.5`):**

| Set | Before the fix | After the fix |
|---|---:|---:|
| Three new days | +5,917 [−6,900, 18,734], 3 of 3 | +2,511 [−2,100, 7,122], 3 of 3 |
| Seven fresh days | +4,502 [969, 8,035], 7 of 7 | **+3,042 [900, 5,184], 7 of 7** |

- **Both verdicts stay confirmed.** The pooled interval is still above zero.
- 2019-01-30 is now +1,373 (the tree +1,319). CETX on that day gains −1,040
  over an always-post of +860. Before the fix it showed +50,053 over
  −50,053.
- The median symbol-day is +869 and the weighted mean +836 (seven days).
- The INT8 tree, the rows without CETX and every symbol-day other than CETX
  2019-01-30 are unchanged. The tree's pooled interval stays [961, 4,953].

## Reading

- The saving model's gain now survives every pre-registered pricing,
  including the harshest (shortfall plus a 1-tick haircut), out of time and on
  fresh days.
- The open "thin-book failure" no longer exists in the corrected data.
- Two caveats are unchanged. The depth walk sees displayed liquidity only, and
  the haircut is a flat stand-in for impact.
- T73 (BX, PSX) was restarted on `fca236f` before any of its numbers existed.

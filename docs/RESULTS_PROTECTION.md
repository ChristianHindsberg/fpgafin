# Quote protection: the learned cancel and the same-cycle action on chip

This file holds the event-driven quote-protection model and two hardware
results: the same-clock-cycle action on chip and the 50 MHz timing finding.
The protection tree is the learned cancel whose benefit the race replay
measures ([RESULTS_RACE.md](RESULTS_RACE.md), minimum sufficient latency), and
the model that the board's protection mode runs.

**Main results.**
- An INT8 tree that cancels a resting order cuts the loss per order
  from about −1,250 to −35. Its value is latency-sensitive in the 30 µs to
  1 ms range.
- On chip, a cancel is decided in 22–23 core cycles, 0.44–0.46 µs at 50 MHz.
  The first 50 MHz build failed timing with a worst negative slack (WNS) of
  −42.3 ns; the current builds close at +1.635 ns and +1.327 ns.

**Sources** (all regenerable; `results/` is not in Git):
`results/itch-protection/report.json` and `curve.png`, from
`python -m src.commands.itch_protection`.

**Setup.** Same data, split (train 2025-12-08 to 12-10, validation 12-11,
sealed test 12-12), fees and race window (±30 µs) as
[RESULTS_ITCH.md](RESULTS_ITCH.md).

**Units.** Value is half price(4) units × shares per 100-share order. One
unit equals $0.00005 per order.

**Evidence status.** These are research results from one week of public
sample data, not a market policy.

## Event-driven quote protection

**Question.** An order rests at the touch for up to 1 s. At every
touch-changing event, should it stay, cancel, or move one tick back? A
cancel only helps if it reaches the book before the toxic fill, so the
value depends directly on latency.

**Model.** The same 20 INT8 features are computed at every monitoring event
(about 3 M training rows). The label is: this order's first fill is adverse
on net and happens within 50 ms.

| Model (validation) | AUC | Positive rate |
|---|---:|---:|
| teacher (gradient boosting) | 0.944 | 7.3% |
| INT8 tree (32 trees × depth 4) | 0.936 | 7.3% |

The cancel threshold is chosen on validation value at the 1 µs cell.

### Value per order, sealed test day, held-out symbols

P = pessimistic race bound, O = optimistic.

| Latency | 100 ns | 1 µs | 10 µs | 30 µs | 100 µs | 1 ms | 10 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| keep (no protection), P | −1256.6 | −1256.3 | −1253.4 | −1253.0 | −1245.8 | −1107.6 | −1017.8 |
| INT8 tree cancel, P | −34.4 | −35.4 | −43.5 | −52.4 | −67.2 | −117.4 | −131.7 |
| INT8 tree cancel, O | −11.1 | −11.1 | −11.1 | −11.1 | −52.5 | −120.3 | −130.5 |
| INT8 tree move, P | −520.5 | −520.9 | −528.0 | −531.2 | −537.6 | −556.0 | −539.7 |
| oracle cancel, P | −112.9 | −120.6 | −184.1 | −281.0 | −458.8 | −782.5 | −819.9 |
| oracle cancel, O | +633.0 | +633.0 | +633.0 | +633.0 | −310.9 | −783.6 | −820.0 |

Seen symbols show the same shape. Keep is −1136. Tree cancel is −32.4 at 100
ns, −37.3 at 30 µs, −44.3 at 100 µs and −114 at 1 ms.

**Findings.**

1. **Protection is worth a lot, but mostly by cancelling early.** The tree
   cuts the loss per order from about −1,250 to −35. It cancels most orders,
   long before a fill: the median gap from cancel to the fill it avoided is
   165–200 ms. So it is closer to "don't post" than to a race. No learned
   policy is profitable at the assumed fees.
2. **This value is latency-sensitive in the 30 µs to 1 ms range.** The tree's
   pessimistic value falls 52% from 100 ns to 30 µs (−34 to −52), doubles by
   100 µs, and is 3.4× worse at 1 ms.
3. **The real race is inside the replay ambiguity.** An oracle that cancels at
   the last event before each toxic fill would be strongly profitable (+633
   per order) if its cancel won every race. It is not profitable if it lost
   them (−113). Its median signal-to-fill gap is 45 µs. Most of that value is
   decided within 30 µs, inside our ±30 µs race window, where replay does not
   order our cancel against the sweep. Only live or venue-side data can tell
   which bound holds.
4. **Real participants pull orders before sweeps, mostly slowly.** Before the
   47,308 level-clearing sweeps on held-out symbols, 67,073 cancels at the
   swept level occurred within the preceding 10 ms: 6.7% within 30 µs and
   47.8% within 1 ms. These shares are raw counts: the background cancel rate
   at the level is not subtracted.
5. **Moving one tick back is worse than cancelling** (−520 against −34). The
   reposted order is still adversely selected.

## The same-clock-cycle action (hardware)

The decision engine chooses its action in the same clock cycle the model's
heads become valid. There is no separate decide state.

| Mode | Rule |
|---|---|
| Posting | post when `fill_q · (rebate_q − markout_q) > threshold` |
| Protection | cancel when head 0 > cancel threshold; move when it exceeds the move threshold; otherwise keep |

Cancels only reduce exposure, so they bypass the risk gate. Posts and moves
are risk-checked. `tests/test_nexys_eth.py::EthernetProtectionModeTests`
checks keep, cancel, and move bit-exactly against the Python rule. In
simulation, the latency from the last ITCH byte to the verdict is 22–23 cycles
for a skip or keep and 24–25 for a post or move.

**50 MHz builds.** Both `eth` and `uart_itch` run their system core at 50 MHz
from clean commit `c742fd2`; routed WNS is +1.635 ns and +1.327 ns
respectively, and all 10 directive-sweep variants close for both designs
(worst +0.984 ns and +0.671 ns; [HARDWARE.md](HARDWARE.md)). The full on-chip
path is 22–27 cycles in posting mode or 22–29 in protection mode, measured by
the board counter. The first routed `uart_itch` build at 50 MHz failed timing
with WNS −42.3 ns, so the first board test (2026-10-07) ran at 25 MHz.

**On the board** (`provisional-smoke-hardware`; all runs are in the [board
guide](../boards/nexys_a7/README.md#evidence-on-the-board)). The slice is QBTS
on 2025-12-12, the first 15 minutes after the open, with the tree model. In
protection mode the thresholds were the fill head's 75th percentile for cancel
and its median for move, a mechanism check, not a tuned policy. All 1,044
actions matched the Python rule:

| Action | Decisions | Cycles |
|---|---:|---|
| keep | 582 | 22 / 23 (27 after a replace) |
| cancel | 245 | 22 / 23, the same as keep |
| move | 217 | 24 / 25, two more for the risk gate |

A cancel costs no cycles beyond the decision itself: 22–23 core cycles,
0.44–0.46 µs at 50 MHz from the last ITCH byte. Over full trading days for the
8 symbols whose book fits on chip on 2025-12-12 (clean build `d695697`,
2026-10-09), all 289,722 decisions are bit-exact and all 289,722 actions match
the Python rule: 151,917 keep, 69,072 cancel and 68,733 move.

**The trained protection model on the board (2026-10-12).** With the
protection tree in the tree slot and the study's validation-chosen INT8
threshold (cancel above 25; move set equal, so keep or cancel only), the `eth`
design (clean `a66c11a`) matched Python on every action: QBTS's first 15
minutes, 1,044 of 1,044 (597 cancels, 447 keeps), and WVE's full day
2025-12-12, 11,872 of 11,872 (7,627 cancels, 4,245 keeps). It checks the
trained model and its rule on chip on the candidate quote at the decision
spacing, not the study's per-order value.

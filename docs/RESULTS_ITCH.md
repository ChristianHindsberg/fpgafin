# itch-v1 results: Gate A, the must-complete saving model and the latency-to-value curve

**Summary.** This study replays public Nasdaq order-book data and asks two questions: can a small
model that fits on an FPGA decide when to post a passive 100-share order, and is deciding faster
worth anything? Gate A is the first test of the study: does a model's posting policy beat always
posting under the pessimistic race bound, and does its value decay with latency?
- Whether a posted order fills is predictable: the teacher model cuts the Brier score by about 17%
  on seen symbols and 11% on held-out symbols, and the INT8 models keep most of that.
- No posting policy earns money under the assumed fees: on held-out symbols always posting is worth
  −862 per candidate and the tree's top 10% −32.3.
- Latency below about 30 µs makes no measurable difference to value; a hindsight oracle loses 17% of
  its value by 10 ms.
- For an order that must complete, a model that chooses between posting and taking now beats always
  posting by +1,559 per candidate over six out-of-time days (t interval over the day means [700,
  2,486]) and on 7 of 7 fresh days.

**Sources** (all regenerable; `results/` is not in Git): `results/itch-models/report.json`, from
`python -m src.commands.itch_train`; `results/itch-curve/curve.json` and `curve.png`, from
`src.commands.itch_curve`; `results/itch-models/cpu-benchmark.json`, from
`cpp/apps/model_benchmark`. Each later section names its own source and, where recorded, the clean
commit it ran at. Pre-registered tests link their card in
[preregistrations/](preregistrations/README.md).

**Contract:** `itch-v1` with a 30 µs race window (`docs/RESEARCH_CONTRACT.md`).

**Data:** Nasdaq TotalView-ITCH 5.0 samples, 2025-12-08 to 12-12. Training used 12 seen symbols on 3
days (2.09 M candidates) and validation 12-11 (0.67 M). The sealed test is 12-12: 12 seen symbols
(0.70 M candidates) and 4 held-out symbols (0.20 M).

**Units.** Value is half price(4) units × shares per candidate. One unit equals $0.00005 per order;
20,000 units = 1 cent per share. Candidates are 100-share orders, and unfilled candidates count as
zero.

**Evidence status.** These are research results on one week of public sample data, with assumed fees
(maker rebate $0.0020, taker $0.0030 per share). They are not live-trading or economic evidence.
Model-only hardware latencies are cycle counts. The on-chip ITCH path's latency was measured on the
board (2026-10-09, `provisional-smoke-hardware`). None of them is end-to-end.

## 1. Prediction (sealed test)

| Model | Fill Brier, seen | Climatology | Fill Brier, held-out | Climatology | Markout MAE, held-out | Median baseline |
|---|---:|---:|---:|---:|---:|---:|
| teacher (gradient boosting) | 0.0894 | 0.1083 | 0.1414 | 0.1587 | 100.4 | 100.4 |
| tree, INT8 (32 trees x depth 4 per head) | 0.0913 | 0.1083 | 0.1441 | 0.1587 | 100.5 | 100.4 |
| MLP, INT8 (20-16-8-1 per head) | 0.0935 | 0.1083 | 0.1444 | 0.1587 | 102.3 | 100.4 |
| logistic | 0.0971 | 0.1083 | 0.1530 | 0.1587 | 109.1 | 100.4 |

Fill is predictable, and both INT8 students keep most of the teacher's gain. These scores pool all
candidates. Conditional markout is barely predictable from these features.

## 2. Policy value and Gate A

- Always posting loses money. On held-out symbols, at 1 µs pessimistic, always-post is −862 [−1,520,
  −336] (95% symbol-day bootstrap, n = 4); on seen symbols it is −751 [−1,172, −403] (n = 12).
  Passive fills at the touch are adversely selected on average by more than the assumed rebate.
- The threshold policies post almost nothing, so their value is about zero.
- A hindsight oracle at the reference cell is worth +482 [161, 923] on held-out symbols, so
  profitable postings exist, but the features do not identify them.

Ranking at matched posting rates (held-out, 1 µs, pessimistic; random posting at the same rate has
expected value = rate × always-post):

| Posted fraction | tree INT8 | MLP INT8 | teacher | logistic | queue-imbalance rule | random |
|---|---:|---:|---:|---:|---:|---:|
| ~5% | −13.9 | −18.3 | −11.6 | −27.2 | −43.9 | ≈ −43 |
| ~10% | −32.3 | −35.6 | −22.1 | −42.5 | −103.0 | ≈ −86 to −113 |
| ~25% | −88.0 | −91.8 | −81.4 | −100.1 | −208.9 | ≈ −216 to −248 |

The models remove about 55–75% of the loss of random posting, so they rank toxicity well, but no
top-ranked subset is profitable.

**Gate A verdict.** The predictive part passes: fill is predictable out of sample on held-out
symbols, and the students preserve it in INT8. The economic part fails under the assumed fees: no
policy earns money. The rest of the study therefore measures latency on a policy that loses.

**A second sealed day (2025-11-28).** The frozen itch-v1 models and thresholds on a half session,
reported beside 2025-12-12 and not pooled with it. Source:
`results/sealed-2025-11-28/gate-a/gate_a.json` and `protection/summary.csv` (clean `99f32a9`).
- Brier skill stays positive: tree INT8 0.139 on seen and 0.124 on held-out symbols.
- Top-10% posting is still negative at 1 µs pessimistic (tree −9.2 seen, −14.4 held-out; always-post
  −754 and −469), so the Gate A verdict repeats.
- Protection: the frozen tree's cancel beats keep by +962 [628, 1,353] per order at 100 ns
  pessimistic, positive on 16 of 16 symbol-days.

## 3. Must-complete saving

A parent order that must be done chooses between taking now and posting passively, then taking
whatever is unfilled when the order's life ends. The saving of posting is `cost_take - cost_post` on
the same candidates, fills and latency grid (`docs/RESEARCH_CONTRACT.md`, "Secondary analyses"). The
saving model is a post-vs-take rule trained on that label. Its pre-registered tests are listed below
and in [preregistrations/](preregistrations/README.md).

Codes used below. H1 is T62's hypothesis: a model trained on the saving label beats always-post on
the sealed day. F2 and F4 are two simulator corrections from T64 ([Simulator fidelity and fee
regimes](#simulator-fidelity-and-fee-regimes-t64)): F2 caps a worse-price fill at the shares
actually executed, and F4 makes the take-now arrive at decision + L and walk the displayed depth.
`short_k0.5`, the scenario of T70 onwards, adds two execution haircuts on top of F2+F4: a depth
shortfall is priced one tick worse per missing level, and 0.5 tick per share is added to every take
(`src/replay/book_depth.py`, `src/research/saving_haircut.py`).

| Test | Days | Headline gain over always-post | Verdict |
|---|---|---|---|
| [T62](#saving-model-t62), itch-v1 simulator | 2025-12-12 | +2,747 seen, +1,799 held-out | H1 confirmed (provisional) |
| [T65](#saving-model-under-simulator-fidelity-fees-and-a-second-day-t65), F2+F4 | 12-12, 11-28 | +1,841 seen, +1,068 held-out (12-12) | partly supported |
| [T66](#saving-model-out-of-time-t66), out of time | 6 days, 111 symbol-days | +1,559, t over day means [700, 2,486] | confirmed |
| [T70](#saving-model-on-fresh-days-t70), fresh days | 4 days | +3,441, 4 of 4 days | confirmed |
| [T72](#saving-model-on-the-last-fresh-days-t72), fresh pool | 7 days | +3,042, t [900, 5,184] | confirmed |
| [T75](#saving-method-fitted-on-another-era-t75), era fit | 4 days | +693, t [420, 967] | confirmed |
| [T76](#saving-model-with-takes-routed-across-venues-t76), routed takes | 2 days per venue | Nasdaq +200, PSX +246, BX −1,351 | Nasdaq confirmed, PSX not confirmed, BX refuted |
| [T77](#saving-model-with-takes-routed-to-iex-behind-its-speed-bump-t77), IEX routing | 2025-12-12 | +1,326, t [430, 2,223] | confirmed |
| [T78](#iex-routed-takes-on-the-2026-days-t78) | 3 days; 4-day pool | +1,599; +1,531, t [51, 3,011] | both confirmed |
| [T79](#iex-routed-takes-on-2025-11-28-and-the-five-day-pool-t79) | 2025-11-28; 5-day pool | +2,455; +1,716, t [592, 2,840] | 11-28 not confirmed, pool confirmed |

All of these models are trained on one week of data and evaluated in replay with no hidden
liquidity, no market impact, and one venue unless the takes are routed.

### Must-complete framing

Source: `results/itch-must-complete/saving.csv` and `report.json` (clean `1551ae8`); 95% intervals
over symbol-days.

| Held-out (4 symbol-days) | 100 ns | 30 µs | 100 µs | 1 ms | 10 ms |
|---|---:|---:|---:|---:|---:|
| always-post, pessimistic | +1,432 [27, 2,878] | +1,388 | +1,352 | +981 | +670 [−721, 2,106] |
| oracle (posts 29%), pessimistic | +7,418 | +7,375 | +7,339 | +6,967 | +6,635 |
| tree INT8 top 10% (posts 13%), pessimistic | −501 [−601, −388] | −501 | −501 | −504 | −513 |

- Posting beats taking on average when the order must complete. The held-out interval at 100 ns only
  just excludes zero, so this is a direction, not a firm sign.
- Latency matters more here than in Gate A, and in the opposite direction. For always-post, 100 ns
  minus 10 ms is +763 [691, 821], while in Gate A the same difference is −135 [−229, −77]. Most of
  it lies between 100 µs and 10 ms; between 100 ns and 30 µs it is under 4% of the saving.
- The Gate A ranking is the wrong ranking here: the tree's top 10% does worse than always-post.

### Saving model (T62)

Pre-registration: [T62](preregistrations/T62-must-complete-saving-model.md). Rule: "post iff
predicted saving > 0". Source: `results/itch-must-complete-saving/report.json` (clean `b230b0f`).

On the sealed day at 1 µs pessimistic, the teacher's zero rule posts 58% of candidates. Its saving
minus always-post is +2,747 [1,752, 4,008] on seen symbols (12 of 12 symbol-days positive) and
+1,799 [1,421, 2,177] on held-out symbols (4 of 4). H1 is confirmed as pre-registered but is
provisional: the `itch-v1` simulator prices take-now at the far touch at the decision event, with
zero latency and unlimited depth, and the model's whole gain comes from taking now. T65 re-tests H1
with that fixed.

### Saving model under simulator fidelity, fees and a second day (T65)

Pre-registration: [T65](preregistrations/T65-saving-model-fidelity.md). The model is refitted on the
F2+F4 label; 2025-11-28 is evaluated with the models frozen. Source:
`results/t65-saving-fidelity/report.json` and `gains.csv` (clean `1abede0`). Zero rule's gain over
always-post at 1 µs pessimistic; brackets are 95% t intervals:

| Day, scenario | Seen (12) | Held-out (4) |
|---|---:|---:|
| 12-12, itch-v1 simulator, contract fees (T62) | +2,747 [1,411, 4,083] | +1,799 [1,060, 2,538] |
| 12-12, F2+F4, contract | +1,841 [672, 3,011], 12/12 | +1,068 [311, 1,826], 4/4 |
| 11-28, F2+F4, contract | +3,402 [−1,239, 8,043], 12/12 | +694 [170, 1,218], 4/4 |

Verdict: partly supported. The pre-registered checks pass on 12-12. On 11-28 they fail only on the
seen t interval: every symbol-day is positive, but TWG's half session (gain +26,494) widens the
interval past zero. Under F2+F4 the gain falls by about a third on seen symbols and 40% held-out.
The INT8 tree keeps 89% of the gain (+1,643).

### Saving model out of time (T66)

Pre-registration: [T66](preregistrations/T66-saving-model-out-of-time.md). The frozen T65 teacher
and INT8 tree, nothing refitted, on three 2026 days and three 2019-2021 days: 111 symbol-days, of
which 44 are on symbols never in the v1 universe. Source: `results/t66-saving-oot/report.json`,
`gains.csv` and `curve.csv` (clean `dccc29b`). Gain over always-post under F2+F4 at contract fees, 1
µs pessimistic; brackets are the day-clustered bootstrap 95% interval:

| Group | n | Gain | t over day means | Positive | Post rate | INT8 tree |
|---|---:|---:|---:|---:|---:|---:|
| All 6 days | 111 | +1,559 [1,131, 2,218] | [700, 2,486] | 105 (95%) | 57% | +1,541 (99%) |
| 2026 | 48 | +1,922 [1,198, 3,277] | [−997, 4,840] | 46 | 60% | +1,874 (97%) |
| 2019-2021 | 63 | +1,283 [1,031, 1,633] | [460, 2,067] | 59 | 55% | +1,288 (100%) |

- Verdict: confirmed. Every one of the six day means is positive, from +1,031 to +3,277.
- The unit of independence is the day, and there are only 6; the t interval over the 6 day means is
  the conservative statement. Half the days are earlier than the training week, so this is a
  transfer test across periods, not a purely forward one.
- The mean is driven by the tail. The median symbol-day gain is +920, and the five largest
  symbol-days supply 35% of the total gain.
- The 44 symbol-days on symbols never in the v1 universe gain +1,337 (t [1,072, 1,602]).
- Latency: the pooled pessimistic gain is +1,565 at 100 ns, +1,559 at 1 µs, +1,497 at 30 µs and +691
  at 10 ms. Below 30 µs the race bounds bracket the value without resolving it.
- In hardware (T69), the same INT8 tree is an RTL research core, bit-exact on 2,955 golden vectors,
  1,407 LUTs out of context at 20 ns ([HARDWARE.md](HARDWARE.md) "Saving tree in hardware").

### Saving model on fresh days (T70)

Pre-registration: [T70](preregistrations/T70-saving-model-fresh-days.md) (`f282867`): the frozen T65
model on four days no saving analysis had scored, in the `short_k0.5` scenario (27 symbol-days).
Source: `results/t70-fresh-days/report.json` and `gains.csv` (clean `639bca0`).

| Rule | Mean of day means | Day means (10-30, 12-30, 2020-01-30, 2021-07-13) | Positive days | t over day means (df 3) | Median | Weighted |
|---|---:|---|---:|---:|---:|---:|
| Teacher zero rule | +3,441 | +3,497, +2,477, +7,246, +543 | 4 of 4 | [−1,042, 7,924] | +805 | +799 |
| INT8 tree zero rule | +3,189 | +3,536, +2,253, +6,483, +486 | 4 of 4 | [−831, 7,210] | +763 | +685 |

Confirmed (the bar was 3 of 4 days positive). With four days the t interval includes zero. The
median and the weighted mean are a quarter of the mean of the day means; 2020-01-30 is driven by
SOXL. The days are from 2019-2021, so this is an across-years test, not a forward one. Correction
(2026-10-28, T74): an exploratory check that reported a depth guard moving CETX 2026-05-15 from
−61,352 to −86,217 used files corrupted by the depth-walk bug and is void.

### Saving model on the last fresh days (T72)

Pre-registration: [T72](preregistrations/T72-saving-model-last-fresh-days.md) (`8f17529`): T70's
test on the last three fresh days, plus a pooled test over all seven, confirmed iff the 95% t
interval over the day means is above zero. Source: `results/t72-fresh-days/report.json` and
`results/t72-pooled/report.json` (`fca236f`).

| Rule | Days | Mean of day means | Positive days | t over day means | Median | Weighted |
|---|---|---:|---:|---:|---:|---:|
| Teacher zero rule | 3 new | +2,511 | 3 of 3 | [−2,100, 7,122] | +933 | +890 |
| Teacher zero rule | 7 pooled | +3,042 | 7 of 7 | [900, 5,184] | +869 | +836 |
| INT8 tree zero rule | 7 pooled | +2,957 | 7 of 7 | [961, 4,953] | +767 | +742 |

Both tests: confirmed. Correction (2026-10-28, T74): the first run gave +5,917 (three days) and
+4,502 [969, 8,035] (seven days); the depth-walk bug had inflated CETX 2019-01-30. The pooled test
re-uses T70's four days, so the new information is three days. The size is tail-driven, and every
fresh day is from 2019-2021.

### Saving method fitted on another era (T75)

Pre-registration: [T75](preregistrations/T75-saving-model-era-transfer.md) (`e603d4e`). The T65
pipeline fitted on eight 2019-2020 days and tested on 2025-12-12 and the three 2026 days,
`short_k0.5`. Source: `results/t75-era/test/report.json`, and `test-frozen/` for the frozen T65
model.

| Model | Mean of day means | Day means (12-12, 05-15, 05-18, 06-12) | t over day means | Positive symbol-days |
|---|---:|---|---:|---:|
| Era fit (T75) | +693 | +921, +504, +667, +682 | [420, 967] | 54 of 64 |
| Era fit, INT8 tree | +402 | +512, +239, +427, +429 | [218, 586] | 55 of 64 |
| Frozen T65 (descriptive) | +1,593 | +1,408, +906, +1,141, +2,916 | [151, 3,034] | 57 of 64 |

Confirmed. A model that has seen nothing after 2020 beats always-post on every 2025-2026 test day,
at about 40% of the recent fit's gain. The saving edge belongs to the method, not to the one 2025-12
fit.

### Saving model with takes routed across venues (T76)

Pre-registration: [T76](preregistrations/T76-saving-model-routed-takes.md) (`1965df4`). Two
days per posting venue (2019-03-27 and 2019-07-30) with every take walking the consolidated displayed book of Nasdaq, BX and PSX, best price
first. The post stays on the posting venue. Source: `results/t76-routed/<venue>/report.json`.

| Posting venue | Routed gain (mean of day means) | Day means | Weighted | Takes changed by routing | Verdict |
|---|---:|---|---:|---:|---|
| Nasdaq | +200 | +193, +207 | +172 | 1.3% | confirmed |
| PSX | +246 | +1,456, −964 | −506 | 26% | not confirmed |
| BX | −1,351 | −1,566, −1,136 | −1,695 | 43% | refuted |

On Nasdaq the gain survives routing. An earlier single-venue run on the same days (T73, superseded
by this card and not kept in this repository) had confirmed BX and PSX; that was an artifact of
pricing every take on the posting venue's own thin book. Caveats: two days, venue clocks taken as
aligned, displayed liquidity only, and the contract taker fee on every venue.

### Saving model with takes routed to IEX behind its speed bump (T77)

Pre-registration: [T77](preregistrations/T77-saving-model-iex-routing.md) (`abd4782`). 2025-12-12,
posting on Nasdaq; both takes walk the consolidated displayed book of Nasdaq and IEX DEEP+, with
IEX's book read 350 µs after the take is sent. Source:
`results/t77-iex-routed/delay-350000/report.json`.

| Run | Gain | t over symbol-days | Positive | INT8 tree | Takes changed |
|---|---:|---|---:|---:|---:|
| IEX behind the bump (registered) | +1,326 | [430, 2,223] | 15 of 16 | +1,161 | 13.9% |
| Nasdaq only (T75, frozen) | +1,408 | | | | |

Confirmed. The gain survives routing to IEX, at −6% behind the speed bump. The day was already
scored by T65 and T75, so this is a robustness check, not a fresh test.

### IEX-routed takes on the 2026 days (T78)

Pre-registration: [T78](preregistrations/T78-saving-model-iex-routing-2026.md) (`dfc0637`). T77's
routing on the three 2026 days, alone (a) and pooled with 2025-12-12 (b). Source:
`results/t78-iex-2026/three/report.json` and `pooled/report.json`.

| Day | Routed gain | Single-venue (T75 frozen) | Takes changed |
|---|---:|---:|---:|
| 2026-05-15 | +745 | +906 | 11.3% |
| 2026-05-18 | +1,176 | +1,141 | 8.3% |
| 2026-06-12 | +2,876 | +2,916 | 13.2% |
| (a) three 2026 days | +1,599, 3 of 3 | +1,654 | |
| (b) four-day pool | +1,531, t [51, 3,011] | +1,593 [151, 3,034] | |

Both confirmed. Routing to IEX keeps 96% of the single-venue gain over the four days. The pooled
interval only just clears zero; the spread of the day means, not the routing, is the main
uncertainty.

### IEX-routed takes on 2025-11-28 and the five-day pool (T79)

Pre-registration: [T79](preregistrations/T79-saving-model-iex-routing-11-28.md) (`1923d49`). T78's
routing on 2025-11-28 (a half session). Source:
`results/t79-iex-11-28/{routed,single,pooled,pooled-single}/report.json`.

| Test | Gain | Interval | Positive | Verdict |
|---|---:|---|---:|---|
| (a) 2025-11-28 alone | +2,455 | t over 16 symbol-days [−970, 5,880] | 16 of 16 | not confirmed |
| (b) five-day pool (11-28, 12-12, three 2026 days) | +1,716 | t over day means [592, 2,840] | 5 of 5 days | confirmed |

(a) fails only on its interval: every symbol-day gains, but TWG's +26,465 dwarfs the rest (median
+693). (b) is the strongest routed result. Nasdaq alone on the same five days gains +1,782, t over
the day means [675, 2,888]; the routed pool keeps 96% of it.

## 4. Latency-to-value curve

Value curves of fixed decision vectors, varying only the latency at which the order reaches the
book. Held-out symbols, pessimistic bound (O = optimistic):

| Latency | 100 ns | 10 µs | 30 µs | 100 µs | 1 ms | 10 ms |
|---|---:|---:|---:|---:|---:|---:|
| always-post | −861.9 (O −867.5) | −860.4 | −860.2 | −856.9 | −783.2 | −727.2 |
| oracle at the reference cell | 482.2 (O 482.6) | 479.7 | 474.6 | 469.5 | 430.8 | 398.8 |
| tree INT8, top 10% | −32.3 | −32.3 | −32.3 | −32.3 | −32.0 | −29.8 |

1. No measurable value change below about 30 µs, and little below 100 µs. The oracle loses 1.6% of
   its value from 100 ns to 30 µs, 2.6% by 100 µs, 11% by 1 ms, and 17% by 10 ms. Every difference
   below 30 µs lies inside the replay race window, so this replay cannot rank implementations that
   differ by nanoseconds to microseconds.
2. Latency mostly changes how often we are filled, not how toxic each fill is. Because the average
   fill is toxic, always-post loses less at higher latency.
3. The model-ranked policy is flat to within 1% from 100 ns to 1 ms.

Implementations on the curve (`results/itch-curve/curve.png`; decision-compute latency only):

| Implementation | Latency | Source |
|---|---:|---|
| tree, FPGA, model only | 60 ns (3 cycles at 50 MHz) | generated RTL |
| pipelined MLP, FPGA, model only | 240 ns (12 cycles) | generated RTL |
| ITCH last byte to verdict, tree, FPGA (book update, features, model, risk gate) | 440–540 ns (22–27 cycles), measured on the board | on-chip counter, `eth` at 50 MHz (2026-10-09) |
| tree, CPU, C++ exact reference | 435 ns (batch p50; per-call p99 0.8 µs) | `model_benchmark` |
| MLP, CPU, C++ exact reference | 2.8 µs (batch p50) | `model_benchmark` |
| serial MLP, FPGA, model only | 25.2 µs (1,258 cycles) | generated RTL |

All six points fall where the curve is flat.

### Simulator fidelity and fee regimes (T64)

Pre-registration: [T64](preregistrations/T64-simulator-fidelity-and-fee-regimes.md). Four simulator
and fee assumptions are each made an analysis option, off by default, and the frozen models are
rerun with each option on:
- F2: a worse-price execution fills us only for the shares it executed;
- F3: the protection move reposts the unfilled shares one tick behind the touch at the trigger;
- F4: the must-complete take-now arrives at decision + L under the race bounds, and both takes walk
  the displayed far-side depth;
- F5: six (taker, rebate) regimes, including the Nasdaq default rebate by tape and the $0.0010 cap.

Source: `results/t64-fidelity/headline.csv`, `cells.csv` and `report.json`, and
`results/t64-fidelity-2025-11-28/` (clean `7a363f0`). Pessimistic bound.

| Held-out, 2025-12-12 (n = 4) | baseline | F2 | F3 | F4 | Tape default | $0.0010 / $0.0008 | all fixes + Tape default | all + $0.0010 / $0 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Gate A always-post, 1 µs | −862 | −859 | −862 | −862 | −968 | −1,183 | −965 | −1,393 |
| Gate A tree top 10%, 1 µs | −32.3 | −32.3 | −32.3 | −32.3 | −35.7 | −41.5 | −35.7 | −47.6 |
| Protection tree cancel − keep, 100 ns | +1,222 | +1,217 | +1,222 | +1,222 | +1,375 | +1,673 | +1,369 | +1,968 |
| Must-complete always-post, 100 ns | +1,432 | +1,424 | +1,432 | +1,625 | +1,326 | +576 | +1,499 | +536 |
| Must-complete tree top 10%, 100 ns | −501 | −501 | −501 | −303 | −505 | −526 | −307 | −334 |

- No held-out headline sign changes on 2025-12-12 in any of the 30 scenarios (5 variants x 6 fee
  regimes).
- The simulator fixes are small, except F4, which raises must-complete always-post by +192 held-out
  and +432 seen (t interval [98, 767]). Fees matter more than the simulator.
- The held-out signs are not established at n = 4: for each held-out headline cell the bootstrap
  interval excludes zero but the t interval does not. Gate A always-post is [−1,520, −336] by
  bootstrap and [−1,954, +230] by t; must-complete always-post is [+27, +2,878] and [−1,446,
  +4,311].
- The depth walk sees displayed liquidity only.

## 5. What this supports and what it does not

Supported:
- On public Nasdaq ITCH data with exact queue position, passive fills at the touch are adversely
  selected by more than the assumed rebate.
- A 20-feature, hardware-computable model ranks that toxicity well, and the ranking survives INT8
  quantization, bit-exactly across Python, C++, and RTL.
- In this replay, decision latency between about 60 ns and tens of µs makes no measurable difference
  to the value of these decisions. The first measurable decay appears between about 100 µs and 1 ms.
- For a must-complete order, a saving model beats always-post out of time and on fresh days, with
  day-level intervals above zero (section 3), as a research model in replay.

Not supported:
- Any profitable strategy, or any claim with real fees or rebate tiers.
- Any claim about latency effects inside the 30 µs race window. Replay cannot resolve them.
- Any end-to-end latency. The board measures core cycles from the last ITCH byte to the verdict
  (22–27 at 50 MHz), excluding the PHY, the UDP stack and the network.
- Any claim beyond the days and symbols evaluated here: one training week, the two sealed days, and
  the out-of-time and fresh days of section 3.

### Reproducibility of retraining

The study was rerun on Linux (Ubuntu 24.04) against the original Windows run. The teacher's and
every baseline's metrics, the INT8 tree, the oracle and the curve are identical. The INT8 MLP
student is not: its held-out fill Brier is 0.1555 on Linux against 0.1444 on Windows, and over 20
seeds it is 0.1458 ± 0.0062. The committed MLP artifact is the reference; C++, RTL and the board
reproduce it bit-exactly. Claims about the INT8 MLP's quality need a spread over retrainings; claims
about the INT8 tree do not.

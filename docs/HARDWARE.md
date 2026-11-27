# Hardware contract

This file describes what the RTL does, how each block is checked against its
Python reference, and what it costs in area and timing on the Nexys A7-100T.

**Main result.** Raw ITCH bytes become a risk-checked decision on chip in
22-27 core cycles in posting mode and 22-29 in protection mode, at 50 MHz.
The book is bit-exact against Python on the 37 of 80 symbol-days that fit on
chip (1,288,630 decisions). Both full designs meet 50 MHz, with a worst
negative slack (WNS) of +1.635 ns and +1.327 ns; WHS is the worst hold slack.

Cycle counts run from the last byte of the ITCH message to the verdict. They
are not an end-to-end latency.

## itch-v1 hardware path (current)

Raw ITCH bytes to a risk-checked posting decision, all on chip, and three
interchangeable model cores. Every block is checked bit-exactly against the
Python reference named next to it; simulation runs under iverilog.

| Block | Function | Reference and check |
|---|---|---|
| `rtl/itch_parser.sv` | Length-prefixed ITCH 5.0 bytes to decoded events; keeps S and one locate's H/A/F/E/C/X/D/U; rejects bad lengths; resyncs per datagram | `src/data/itch.py` scanner; `tests/test_itch_parser_rtl.py` (every field, malformed datagrams) |
| `rtl/itch_book.sv` | Single-symbol order book (two-choice hash table, 2 x 4,096 sets x 4 ways), 2,048-tick price ladder per side, decision sampling, 20 raw `itch-v1` features | `src/data/l3_book.py` `replay_book`; `tests/test_itch_book_rtl.py` (synthetic session and the first 20 minutes of QBTS on 2025-12-08, all four candidates, every decision and feature); full-day simulations of all 80 symbol-days for candidate 0 are bit-exact on the 37 days that fit on chip and fault on the other 43, as the capacity model predicts once its outside-touch rule, added after TWG 2025-12-08 diverged, is included (see the capacity rule below) |
| `rtl/itch_decision_engine.sv` | Parser, book, shift quantizer, model channel, integer posting rule, risk gate, decision record with last-byte-to-verdict cycles | Python chain in `tests/test_nexys_eth.py::EthernetItchPathTests`; decision-cycle bound with stubbed book and cores in `formal/run_formal.py` (job `itch_decision_bound`) |
| `rtl/risk_gate.sv` | Computed position and open-order exposure, size/notional/price-band checks, token-bucket rate, latched kill switch | `rtl/risk_gate_tb.sv` (directed) and `formal/run_formal.py` (BMC and k-induction of the exposure, kill, reset, rate, notional, price-band, and one-cycle-verdict properties at reduced widths and at the deployed parameters, assuming fill/cancel reports never exceed open orders; composed with `eth_engine`, that assumption is proven; see "Risk gate formal scope") |
| `rtl/generated/fpgafin_itch_serial.sv` | Serial INT8 MLP (ordered MACs, the existing `int8_two_head_mlp_3layer`) | `src/deployment/mlp.py` |
| `rtl/generated/fpgafin_itch_pipelined.sv` | Fully parallel constant-weight MLP, four stages per layer (group partial sums, bias plus partials, requantization product, rounding), 12 cycles, one input per cycle | `src/hardware/mlp_pipelined_rtl.py`; `tests/test_itch_rtl_models.py` |
| `rtl/generated/fpgafin_itch_tree.sv` | Weights-in-logic tree ensemble, three cycles, one input per cycle | `src/hardware/tree_rtl.py`; `tests/test_itch_rtl_models.py` |

The pipelined MLP generator sizes each accumulator to the worst case
`|bias| + sum(|w|) * 128` and refuses weights that could reach the signed-64
limits, so the narrow datapath never saturates and equals the reference.

**Saving tree in hardware** ([T69](preregistrations/T69-saving-tree-rtl.md)).
The must-complete saving tree, the model with the out-of-time gain
(`docs/RESULTS_ITCH.md` "Saving model out of time (T66)"), as a research core.
The input is the frozen T65 `f2f4__contract` single-head INT8 tree, file
SHA-256 `e884d29a…` (32 trees, depth 4, accumulator bound 198,414). It is not
refitted, and `rtl/generated` and the bundles do not change.
- **Generator.** `python -m src.commands.saving_tree_rtl` renders the posting
  tree's pipeline, three cycles and one input per cycle, with one output,
  `saving_score`. The rule is post iff `saving_score > 0`.
- **Exact.** 2,955 golden inputs give equal outputs in iverilog, each exactly
  3 cycles after its input, and in C++ (`model_benchmark`);
  `tests/test_saving_tree_rtl.py`.
- **Out of context**, Vivado 2025.2, clean `2b63104`
  (`results/nexys-a7-ooc-tree-t69-saving-tree-rtl-{20,10}ns/`):

  | Period | Slice LUTs | FFs | DSP/BRAM | WNS | WHS | Achievable period at this placement |
  |---|---:|---:|---:|---:|---:|---:|
  | 20 ns | 1,407 | 663 | 0/0 | +8.118 ns | +0.157 ns | 11.882 ns |
  | 10 ns | 1,436 | 663 | 0/0 | −1.000 ns (fails) | +0.157 ns | 11.000 ns |

  For comparison, the two-head Gate A tree (32 × 4) takes 2,520 LUTs and
  misses 10 ns by 0.41 ns (per-block table below).
- **On the board** ([T71](preregistrations/T71-saving-tree-on-the-board.md);
  rows 15-16 of the [board evidence
  table](../boards/nexys_a7/README.md#evidence-on-the-board),
  `provisional-smoke-hardware`), skips take 22-27 cycles, and posts, which
  pass the risk gate, take up to 29 cycles. The gate's rate limit refused 14
  posts in simulation and none on the board (all 700 accepted, on both
  transports). The limit is a token bucket (16 tokens, one refilled every
  5,000 core cycles), so refusals depend on the core cycles between posts,
  which differ between the simulated feed and the paced board replay (cause
  inferred from the RTL, not isolated by a run).
- **Not claimed.** The out-of-context builds are not board evidence, and
  nothing here adds to T66's economic claim.

**Per-block out-of-context builds.** Each block is synthesized, placed and
routed alone, without I/O, at a given clock (`boards/nexys_a7/build.sh
ooc-<core> [out_dir] [period_ns]`). The `engine` core is
`itch_decision_engine`: parser, book, quantizer, posting rule and gate,
without the model cores. Each period is its own build: the "achievable period
at this placement" is the period minus WNS of that build, not an Fmax.
Resources and power are those of the 20 ns build; power is Vivado's vectorless
estimate of dynamic power.

Current RTL (2026-10-12): Vivado 2025.2, clean `1551ae8`, part
xc7a100tcsg324-1. Every block closes at 20 ns; at 10 ns only the parser does.

| Core | RTL commit | Vivado | LUTs | FFs | BRAM tiles | DSPs | WNS at 20 ns | WNS at 10 ns | Achievable period at this placement (20 ns / 10 ns build) | Est. dynamic W |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `tree` | `1551ae8` | 2025.2 | 2,520 | 993 | 0 | 0 | +7.957 ns | −0.408 ns | 12.043 / 10.408 ns | 0.030 |
| `pipelined` | `1551ae8` | 2025.2 | 13,498 | 4,116 | 0 | 72 | +3.151 ns | −0.373 ns | 16.849 / 10.373 ns | 0.207 |
| `serial` | `1551ae8` | 2025.2 | 4,964 | 3,125 | 0 | 0 | +2.829 ns | −4.818 ns | 17.171 / 14.818 ns | 0.021 |
| `book` | `1551ae8` | 2025.2 | 11,524 | 6,777 | 70 | 9 | +2.703 ns | −3.587 ns | 17.297 / 13.587 ns | 0.119 |
| `parser` | `1551ae8` | 2025.2 | 142 | 632 | 0 | 0 | +9.913 ns | +1.132 ns | 10.087 / 8.868 ns | 0.003 |
| `risk-gate` | `1551ae8` | 2025.2 | 929 | 221 | 0 | 4 | +5.868 ns | −1.202 ns | 14.132 / 11.202 ns | 0.009 |
| `engine` | `1551ae8` | 2025.2 | 19,100 | 8,357 | 70 | 13 | +1.201 ns | −4.391 ns | 18.799 / 14.391 ns | 0.194 |

An earlier pass (2026-10-09, RTL at `d695697`, 20 ns only, with the clock
constrained after synthesis) gave different numbers. In it the order book had
+0.231 ns at `d695697` and +1.271 ns at `c742fd2`, after its second-best-level
search was pipelined.

**Full designs.** The routed `eth` and `uart_itch` builds (WNS, WHS, Vivado
version) are listed with their board runs in the [board evidence
table](../boards/nexys_a7/README.md#evidence-on-the-board).

**Directive sweeps of the full designs** (Vivado 2025.2). Each design was
placed and routed with 10 placement/routing directive combinations; there is
no placement seed option for this part. The default run reproduces the board
builds exactly. No sweep has been run with Vivado 2026.1. RTL of `c742fd2`
(2026-10-09, `results/vivado-sweep-50mhz-c742fd2/sweep.csv`):

| Design | Variants meeting 50 MHz | Worst WNS | Default WNS |
|---|---:|---:|---:|
| `eth` | 10 of 10 | +0.984 ns | +1.635 ns |
| `uart_itch` | 10 of 10 | +0.671 ns | +1.327 ns |

At `d695697`, before the book's second-best-level search was pipelined, one
`uart_itch` variant failed in that search (9 of 10, worst WNS −0.273 ns).

**Outside the ladder window.** Python keeps tracking orders outside the
2,048-tick window; the RTL marks the book not tradable while such an order
could be at the touch, and its flows and touch ages exclude them. The
equivalence above therefore holds while no order rests outside the window;
the capacity model below counts those adds per symbol-day.

**Capacity.** The order table fails closed when both candidate sets are full,
and the book fails closed on an off-grid price inside the window.
`src/hardware/itch_book_model.py` replays the exact placement policy and
window rules (`results/itch-capacity.json`, ladder base = median bid − 1,024
ticks). Over the five sample days BMNR, CIFR, FULC, QBTS, SOXL, WBD and WVE
are exact on all five days and IREN on two; CETX and TWG fault on off-grid
prices; RGTI, RKLB, SMCI, SOFI, INTC and TQQQ overflow the 32k-entry table,
with true peak live orders of about 18k (RKLB) to 115k (TQQQ). On-chip claims
are limited to symbol-days the model reports as exact.

**Full-day RTL simulation of the book** at `c742fd2` (iverilog, book RTL
against the Python reference): 37 of 37 exact symbol-days bit-exact
(44,633,319 book events, 1,288,630 decisions) and 43 of 43 others fault;
archived in `results/book-fullday-c742fd2/` (`run_info.json`).

**The capacity model on held-out days** (2026-10-12; clean `1551ae8`;
`results/book-heldout/summary.csv`). Six days the model was not developed on
(2026-05-15, 05-18, 06-12; 2019-01-30, 2020-01-30, 2021-07-13; 113
symbol-days) were run through the model, then through the RTL book over the
full day: every symbol-day the model calls exact, plus a sample of 10 it calls
faulty, drawn with seed 28.

| Model verdict | RTL bit-exact | RTL faulted | RTL diverged without fault |
|---|---:|---:|---:|
| exact (61 of 61 simulated) | **61** | 0 | **0** |
| faulty, seeded sample (10: 6 overflow, 4 off-grid) | 0 | 10 | 0 |
| outside-touch removal (2 of 2, simulated in addition) | 0 | 2 | 0 |

The 61 exact-called symbol-days are bit-exact over 2,172,735 decisions, and
none of the simulated symbol-days the model rejects is exact. On SOXL
2020-01-30 the 8th decision is already wrong before the fault, so the
outside-touch rule is needed, not only conservative.

**Latency.** In simulation, from the last byte of the triggering ITCH message
to the final verdict with the tree model, a skip or keep takes 22–23 cycles
and a post or move 24–25; adds take one cycle more than removals because of
the block-RAM ladder read. The action is chosen in the cycle the heads become
valid (see [RESULTS_PROTECTION.md](RESULTS_PROTECTION.md)). The cycles measured on the
board are in the [board evidence
table](../boards/nexys_a7/README.md#evidence-on-the-board)
(`provisional-smoke-hardware`).

**Determinism** (`results/determinism/SUMMARY.md`, from `python -m
src.commands.determinism_report`; FPGA tables from the `c742fd2` board runs in
`results/determinism-c742fd2/`). On-chip cycles, last byte to verdict: max/p50
27/22 in posting mode and 29/23 in protection mode, so the spread is bounded
by the triggering message type plus 2 cycles for a move through the gate. The
CPU model-only call (warm cache, no feature extraction or I/O, shared machine)
has a per-call maximum about 4-12x its p99. The two have different scopes and
are not a race.

**Book reset.** A reset (and every ITCH setup) zeroes the block-RAM order
table and ladders, one set per cycle, for 4,096 cycles. An event that arrives
while the previous one still waits for the book latches the fault.

## Clock-domain crossing

`rtl/async_ready_valid_fifo.sv` is a width- and
power-of-two-depth-parameterized CDC primitive for already framed beats:
binary pointers locally, reflected-Gray pointers through two-flop
synchronizers, and a shared active-low reset that releases through a two-cycle
synchronizer in each clock domain. Its bench uses unrelated 7 ns and 11 ns
periods and checks ordering, backpressure, reset with unread data, and clean
recovery. The Nexys `eth` design uses it in
`boards/nexys_a7/eth_core_bridge.sv`, and `eth_model.xdc` bounds the crossings
with `set_max_delay -datapath_only` and `set_bus_skew` (simulated; the routed
`eth` builds meet these bounds).

## INT8 affine-layer contract

`fpgafin-int8-layer-v1` is the reusable inference primitive for each
nonconstant exported student layer. For every output,
`rtl/int8_affine_layer.sv` loads its signed 64-bit bias and visits inputs in
ascending index order. Each signed INT8 by signed INT8 product is added with
immediate signed-64 saturation, matching `integer_layer_reference`. The
saturated accumulator is multiplied by the layer's positive signed-32
multiplier into a signed-96 product. Division by `2**shift` rounds to nearest
with exact ties away from zero. Optional ReLU follows requantization, then the
result saturates to signed INT8. Legal exporter shifts are 0 through 62 and
multipliers are 1 through `2**31 - 1`; these are immutable synthesis
parameters.

The block is single-clock, sequential and ready/valid. With no stall, one
layer's latency from acceptance to `out_valid` is `OUTPUTS * (INPUTS + 32)`
cycles. Python and iverilog checks on shared vectors cover both rounding ties,
ReLU, output clipping, positive/negative accumulator saturation, two-output
packing, and products that exceed 64 bits.

`rtl/int8_mlp_head_3layer.sv` composes three layers as ReLU/ReLU/identity, and
`rtl/int8_two_head_mlp_3layer.sv` executes the fill and conditional-markout
heads in parallel behind one ready/valid boundary. The generated
`fpgafin_provisional_student.sv` binds the current 50→16→8→1 weights and
scales to artifact SHA-256
`42f6b59f98ed4f0cf0a70aad95ac893a0e11c2723e329a7b36695f6fd474176b`. The exact
unstalled schedule is 1,738 cycles from accepted input to valid output and a
1,313-cycle minimum initiation interval. The active demonstration target is
the [Nexys A7-100T](../boards/nexys_a7/README.md).

## Implementation boundary

`src/deployment/mlp.py` can explicitly export and integer-replay both sklearn
heads. That infrastructure and the generated smoke checkpoint remain
provisional until the engineering corpus is processed and the full
chronological selection is run. Constant-head composition remains unsupported
and will be needed if a future selected checkpoint contains one.

A board shell must adapt its transport to the ready/valid interface. The Nexys
A7 shell currently does this only for the provisional two-head student over a
stop-and-wait UART packet ABI ([board guide](../boards/nexys_a7/README.md)). A
future PCIe or network card would add hard IP, MAC/PCS, register/DMA layout,
pins, and constraints from its own reference design.

## Risk gate reference model and co-simulation

`src/hardware/risk_gate_model.py` is a cycle-free Python integer model of
`rtl/risk_gate.sv`. `tests/test_risk_gate_model.py` co-simulates it against
the RTL with iverilog (5 tests; every verdict and reject reason matches;
skipped without iverilog). Replayed over the board's protection run (demo
limits, no reports), it reproduces the 9,645 refused of 68,733 moves exactly,
all position-cap refusals. It is a research tool, not a proof; the formal scope
follows.

## Risk gate formal scope

`formal/run_formal.py` (run by `scripts/check.sh`) checks `rtl/risk_gate.sv` with yosys-smtbmc,
through the wrapper `formal/risk_gate_props.sv` plus the properties inside the RTL under `ifdef
FORMAL`, and two compositions of the gate with the engines that use it. Each "proof" below is a
bounded model checking (BMC) base case and a k-induction step at the same depth, both PASS. Job
names are the `JOBS` keys in `formal/run_formal.py`. Results (2026-10-12): every job PASS with yices
2.7.0 and yosys 0.69+260 (Linux), and every default job PASS with yices 2.7.0 and yosys 0.66
(Windows). With z3 4.15.5 the runs of the two deployed-width jobs were stopped unfinished after
about 80 min.

**The gate alone.** Environment assumptions: the run starts in reset; the configuration is
constant; fill/cancel reports never exceed the open shares on that side; `max_position` <
2^(POSITION_BITS-3) and `max_order_shares` < 2^(SHARE_BITS-2).

- `risk_gate` (default job): reduced widths (SHARE 6, PRICE 6, POSITION 10, TOKEN 3, RATE_BURST 2,
  RATE_PERIOD 4), depth 12 (induction k=4): exposure and position within `max_position`; nothing
  accepted while killed; killed and silent after reset; kill clears only through `arm` with
  `kill_in` low; an accepted order satisfied `shares*price <= max_notional` and `|price - reference|
  <= price_band`; a request that breaks the notional or band limit (and no higher-priority check) is
  rejected with exactly that reason; `out_valid` is the request valid exactly one cycle later; and
  the rate bound below. A cover run shows the properties are not vacuous and the rate bound is
  tight.
- Rate bound: no RATE_PERIOD consecutive cycles after reset hold more than RATE_BURST + 1 accepts.
  The *sliding-window form* (a shift register of accepts) is generated only for RATE_PERIOD <= 64.
  The *counter form* covers all periods and is inductive in one step whatever RATE_PERIOD is.
- `risk_gate_rate5000`: the reduced widths with the deployed RATE_PERIOD of 5000, depth 4 (induction
  k=2), about 3 s: every property above except the sliding-window form.
- `risk_gate_deployed` (`--deployed`): 32/32/40/8 bits, RATE_BURST 16, RATE_PERIOD 20, depth 24 with
  both rate forms. BMC 1,626 s (27 min) and induction 91 s.
- `risk_gate_deployed_rate5000` (`--deployed`): the parameters of `rtl/itch_decision_engine.sv` and
  `boards/nexys_a7/eth_engine.sv` exactly (32/32/40/8 bits, RATE_BURST 16, RATE_PERIOD 5000), depth
  4, induction k=2. This is an unbounded proof at the deployed parameters of every property above
  except the sliding-window form (the counter form states the same bound), under the environment
  assumptions.

**The gate inside the engines.** With `RISK_GATE_COMPOSED` defined, the gate assumes nothing about
its configuration or reports: the report bound becomes an assertion, the configuration may change in
any cycle, and the exposure and position bounds are checked against the largest limit the
assumptions allowed (2^(POSITION_BITS-3) - 1, here 2^37 - 1) instead of the current `max_position`.

- `eth_report_composition` (default job): the committed `boards/nexys_a7/eth_engine.sv` with every
  input free in every cycle, so any packet sequence is covered. Depth 6 (induction k=2), about 7 s.
  Proven: **fill and cancel reports never exceed the open shares on that side**, so the gate's
  report assumption is an invariant of the engine and gate together; plus every composed-mode gate
  property, for any configuration sequence. Mutants that accept every report, compare against the
  other side, allow one share more, or repeat a report in the next cycle all fail.
- Configuration in the engine. `eth_engine` writes the limits from a 0x30 configure at any time, so
  the gate-alone assumption "configuration constant" does not hold on the board. The composed
  guarantee is: each accepted order left the worst-case exposure within the `max_position` in force
  when it was accepted. A configure that lowers `max_position` below the exposure already held does
  not reduce that exposure; the gate then refuses further orders on that side until fills or cancels
  bring it back.
- `itch_decision_bound` (default job): the decision-cycle bound. The committed
  `rtl/itch_decision_engine.sv` and its gate, with the parser and book replaced by free stubs and
  the three model cores by a stub that raises `model_done` once, after any delay from 1 to 2,047
  cycles after `model_start`. Depth 10 (induction k=6), about 4 s. Proven for every decision the
  engine accepts: no new decision starts while one is in flight; `record_valid` follows `model_done`
  by **exactly 4 cycles when the action goes through the risk gate** (post or move) and exactly 2
  when it does not (skip, keep, cancel); and **every accepted decision produces exactly one
  record**. The `--deployed` job `itch_decision_bound_tree` repeats this with a fixed 3-cycle model
  delay (the tree core) and proves `record_valid` exactly 7 cycles after `model_start` for a gated
  action and 5 otherwise.

**Not proven.**

- The gate's behaviour when a report exceeds the open shares. No such report reaches the gate on the
  board: `eth_engine` is proven never to send one, and the ITCH path sends no reports.
- The total cycle counts (22-27 in posting mode, 22-29 in protection mode). They depend on the real
  parser, book and model cores, which the decision-bound harness replaces with stubs; they are
  measured on the board, not proven. The harness also does not model `model_done` pulses caused by
  `eth_engine` 0x10 requests on the model channels it shares with the ITCH path, and a book reset
  (rst or 0x31 setup) aborts an in-flight decision without a record.
- The configuration-constant property set (exposure within the current `max_position`) on the board,
  where the configuration can change (see above).

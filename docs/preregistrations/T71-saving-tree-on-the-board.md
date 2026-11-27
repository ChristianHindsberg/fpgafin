---
id: T71
title: Measure the saving tree's decision path on the board
depends: T69
---

# T71: The saving tree on the board

**Goal.** [T69](T69-saving-tree-rtl.md) made the frozen T65 `f2f4__contract` INT8 saving tree (file
SHA-256 `e884d29a…`, 32 trees of depth 4) a bit-exact research core and
*inferred* that a saving-tree decision on the board's ITCH path takes the
posting-mode 22-27 cycles. This card puts the core on the Nexys A7 and
measures that count with the on-chip counter, and checks bit-exactness on
the golden vectors and on real data.

## Plan (written 2026-10-26, before any code, simulation, build or board run)

1. **Board cores, smallest change.** A new command
   `python -m src.commands.saving_board_rtl <mlp-int8.json> <saving-tree-int8.json>
   --output-dir results/t71-saving-board-rtl` writes a `GENERATED_DIR`:
   the serial and pipelined MLP cores rendered exactly as `generate_itch_rtl`
   renders them (byte-identical to `rtl/generated` for the canonical MLP), and
   `fpgafin_itch_tree.sv` holding the T69 single-head core (renamed
   `fpgafin_itch_saving_core`, otherwise the same rendering) plus a port
   adapter `fpgafin_itch_tree` with the posting tree's ports:
   `fill_probability = saving_score`, `conditional_markout = 0`. The engine
   is not changed. With `rebate_q = 1` and `threshold = 0` its posting rule
   `fill × (rebate_q − markout) > threshold` is exactly `saving_score > 0`
   (post), else skip (take now). `fpgafin_itch_models.json` records
   `tree_role: saving`, the saving file's SHA-256, the T69 golden inputs
   (2,955, the first 45 being the shared golden vectors) with the MLP heads
   and the tree slot's heads `[saving_score, 0]`. `rtl/generated/*`,
   `artifacts/` and the default build do not change; `build.sh`/`build.tcl`
   need no change.
2. **Host check.** `check_eth_model.py --saving <saving-tree-int8.json>`:
   the tree slot's reference becomes `[saving_tree_score, 0]` for the golden
   vectors and the replay, the configure command sends `threshold = 0`,
   `rebate_q = 1`, and every replayed action is compared with the Python
   saving rule (`post` iff `saving_tree_score > 0`, else `skip_or_keep`).
   The checker refuses a models file whose role or hashes do not match.
3. **Simulation first.** iverilog:
   - unit test: the generated cores drive the whole Ethernet core
     (`tests/test_nexys_eth.py`) on a synthetic session, every decision's
     features, heads and action equal to the Python rule;
   - the real core on the real slice: `itch_system_core` with the
     `results/t71-saving-board-rtl` cores, fed the QBTS 2025-12-12 first-15-
     minute payloads byte by byte, every decision compared with the Python
     chain and the saving rule, and its cycle histogram recorded.
   No build before both pass.
4. **Build.** From a clean commit,
   `GENERATED_DIR=results/t71-saving-board-rtl boards/nexys_a7/build.sh eth
   results/nexys-a7-eth-saving` (Vivado 2025.2, 50 MHz).
5. **Board.** Program the board; `check_eth_model.py --board
   192.168.1.128 --saving …` with the golden vectors and
   `--itch data/itch/derived/2025-12-12/QBTS.npz --minutes 15` (the slice
   every earlier board run used). Transcripts and `program.log` next to the
   manifest.

## Predictions (pre-registered)

- **P1, golden vectors.** All golden vectors (2,955) bit-exact on every core;
  the tree slot returns `[saving_score, 0]`.
- **P2, replay.** On the QBTS slice, every decision bit-exact (timestamp,
  20 INT8 features, heads) and every action equal to the Python saving rule,
  with no missing decisions and no count gaps.
- **P3, cycles.** The on-chip last-byte-to-verdict count is 22-27 cycles
  (T69's inference). Sub-prediction stated from the RTL before any run: a
  post passes through the risk gate, which earlier board runs measured as
  +2 cycles (moves at 24-25, `boards/nexys_a7/README.md`). So skips should
  take 22-27 and posts 24-29; if any post exceeds 27, P3 as stated is
  refuted for posts and T69's figure needs that correction.

**Evidence labels.** `provisional-smoke-hardware`. Cycle counts are the
board's core-clock counter from the last ITCH byte to the verdict, not
end-to-end latency. Board decisions are the candidate quote at the decision
spacing, not T65/T66's must-complete candidates: this checks the model and
the rule on chip, not the economic value; nothing adds to T66's claim.

## Acceptance

- Simulation tests pass before the build; the build is from a clean commit
  with a manifest; board transcripts recorded, pass or fail.
- `rtl/generated/`, `artifacts/` and the default build unchanged.

## Results

The simulation was done first (2026-10-27); the build and the board run
followed on 2026-11-08.

**Cores** (clean commit `cccd6ec`; `results/t71-saving-board-rtl/`).
`saving_board_rtl` on the canonical
`results/itch-models/mlp-int8.json` (`d20ce7ff…`) and the T69 saving tree
(`e884d29a…`). Serial and pipelined cores are byte-identical to
`rtl/generated`; the saving core's body is T69's under the name
`fpgafin_itch_saving_core`. `fpgafin_itch_tree.sv` SHA-256 `57b820da…`
(renderings on two machines are identical). 2,955 golden vectors.
`rtl/generated/`, `artifacts/` and the build scripts are unchanged.

**Simulation (iverilog; `rtl-simulation`, not board evidence).**
- Tests: `tests/test_saving_board_rtl.py`, `test_nexys_eth.py`,
  `test_saving_tree_rtl.py` and `test_nexys_uart_itch.py`: 26 passed and
  none skipped. These include the saving cores through the whole Ethernet
  core and through `itch_system_core` on a synthetic session, where every
  decision is exact and posts take 2 cycles more than skips.
- Real slice: `board_slice_sim` sent the checker's own payloads for QBTS
  2025-12-12, the first 15 minutes (54,337 messages), through
  `itch_system_core` with the real cores. A second copy of `QBTS.npz` has
  different bytes but identical arrays. 1,044 of 1,044 decisions were
  bit-exact (timestamp, features, heads `[saving, 0]`), and 1,044 of 1,044
  actions matched the saving rule (700 post, 344 skip), with no count gaps.
  Cycle histogram: 22: 187, 23: 154, 24: 480, 25: 212, 27: 3, 29: 8.
  Skips took 22-27 cycles. Posts took 24-25 cycles; 14 were refused by the
  gate's rate limit, and 8 accepted posts after a replace took 29.
  `results/t71-saving-board-rtl/slice-sim-qbts/slice-sim.json`.
- Reading against the predictions (in simulation only): P2 holds. P3 as
  stated (22-27) does not hold for posts: 8 took 29 cycles. The
  sub-prediction, posts at 24-29, holds. So T69's "22-27 cycles" is right
  for skips only; posts take 2 more, up to 29. The board run below confirms
this.

**Board, 2026-11-08 (`provisional-smoke-hardware`).** Built from clean
`b3e49ce` with `GENERATED_DIR=results/t71-saving-board-rtl`,
Vivado 2025.2, 50 MHz (`results/nexys-a7-{eth,uart_itch}-saving-b3e49ce/`,
`manifest.json`, `program.log`, `host-transcript-qbts.json`). The full check
suite passed with 0 skips the same day, so the simulation
tests ran before the build.
- Builds: `eth` WNS +0.899 ns, WHS +0.041 ns, 42,972 LUTs, 89 DSPs, bitstream
  `3c9638bc…`; `uart_itch` WNS +1.328 ns, WHS +0.032 ns, 42,363 LUTs,
  `763d9e6a…`. The manifests record the saving file `e884d29a…`.
- **P1 holds.** On both `eth` (Ethernet) and `uart_itch` (USB-UART): 2,955 of
  2,955 golden vectors bit-exact on every core (serial MLP 1,261 cycles,
  pipelined 14, tree 5); the tree slot returns `[saving_score, 0]`.
- **P2 holds.** QBTS 2025-12-12, first 15 minutes (54,337 messages): 1,044 of
  1,044 decisions bit-exact, 1,044 of 1,044 actions equal to the saving rule
  (700 post, 344 skip), no missing decisions, no count gaps, on both
  transports.
- **P3 as stated is refuted for posts; the sub-prediction holds.** Histogram
  22: 187, 23: 154, 24: 480, 25: 212, 27: 3, 29: 8, identical to the RTL
  simulation. Skips take 22-27 cycles; posts take 24-25, and 8 posts after a
  replace take 29 (0.58 µs at 50 MHz). T69's inferred 22-27 cycles holds for
  skips only.
- **Observation.** In simulation the gate's rate limit refused 14 posts; on
  the board it refused none, and all 700 posts were accepted on both
  transports. The gate's token bucket (16 tokens, one refilled every 5,000
  core cycles) depends on the core cycles between posts, which follow the
  byte arrival times of the simulated feed or the paced board replay. The
  cause is inferred from the RTL, not isolated by a run. The action compared
  is post or skip, so P2 is unaffected.
- Cycle counts are the board's core-clock counter from the last ITCH byte to
  the verdict, not end-to-end latency, and nothing here adds to T66's
  economic claim.

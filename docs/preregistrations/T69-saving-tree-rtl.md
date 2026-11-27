---
id: T69
title: The frozen T65 saving tree as an RTL research core, bit-exact and built out of context
depends: T66
---

# T69: The saving tree in hardware

**Goal.** The must-complete saving model is the project's first model with an
economic gain out of time (T66: +1,559 per covered candidate over always-post,
INT8 tree +1,541). Put its INT8 tree on the hardware path as a research core,
so that the hardware story and the money story refer to the same model.

**Model.** The frozen T65 `f2f4__contract` single-head INT8 tree,
`results/t65-saving-fidelity/models/f2f4__contract/saving-tree-int8.json`
(SHA-256 `e884d29a…`; its `saving-policy.json` is `484f83a5…`, as recorded in
`results/t66-saving-oot/run_info.json`). 32 trees of depth 4, bias 426,
output shift 8. Its feature order and the policy's `feature_shifts` equal the
Gate A MLP's and `results/itch-models/policy.json`'s, so the board's shift
quantizer already produces its inputs. Nothing is refitted.

This is a research core next to the frozen contract. `rtl/generated/*`, the
committed bundles and the `itch-v1` numerical contract do not change.

## Plan (written 2026-10-26, before any build)

1. **Generator.** `src/hardware/tree_rtl.py` gains a single-head renderer:
   the same comparator/multiplexer trees, sum, round-half-away shift and INT8
   saturation as `render_tree_rtl`, three cycles, one input per cycle, with
   one output `saving_score`. The two-head output of `render_tree_rtl` stays
   byte-identical: rendering `results/itch-models/tree-int8.json`
   must reproduce the committed `rtl/generated/fpgafin_itch_tree.sv`. A new command `src/commands/saving_tree_rtl.py`
   writes, into a `results/` directory:
   - `fpgafin_itch_tree.sv` (module `fpgafin_itch_tree`, so the existing
     `GENERATED_DIR=<dir> build.sh ooc-tree` flow builds it, as for the earlier
     alternative trees, among them the T61 trees);
   - `fpgafin_itch_models.json` with `tree_role: saving`, the source file
     hash and the golden vectors;
   - `bundle-tree/`: the head in both slots of an `fpgafin-tree-bundle-v1`
     (the `_two_slot` form T62 uses for validation), so the C++ tree oracle
     replays the same golden vectors.
2. **Golden vectors.** The bundle's default extremes (zero, all +127, all
   −128, alternating, ramp, one-hot extremes), a split-edge set (for every
   internal node, a row at `threshold` and at `threshold + 1` on that feature,
   clipped to INT8), and 2,000 seeded random rows. The expected outputs are
   `saving_tree_score` (the reference T65/T66 scored with), cross-checked
   against the scalar `tree_head_reference` on every row.
3. **Exactness checks.**
   - iverilog: the generated core reproduces every golden output,
     each exactly 3 cycles after its input, one input per cycle;
     the testbench `$fatal(1, ...)`s on any mismatch.
   - C++: `model_benchmark` loads the two-slot bundle, which replays every
     golden vector and fails on any mismatch.
   - A unit test on a synthetic single head (skips without iverilog), plus a
     test that runs the real core's directory when present.
4. **Builds.** `GENERATED_DIR=results/t69-saving-tree-rtl build.sh ooc-tree`
   at 20 ns and 10 ns, 2 Vivado jobs at most. Report LUTs, FFs,
   DSPs, WNS, WHS and the achievable period at the 20 ns placement.
5. **Decision path (claim only, no board run).** State the cycles a
   saving-tree decision would take on the board's ITCH path, from the measured
   Gate A figures and the core's latency.

**Evidence labels.** Out-of-context builds are research builds, not board
evidence. Cycle counts are not latency measurements. No economic claim beyond
T66's.

## Acceptance

- The core matches the Python integer reference on every golden vector in
  iverilog, and the C++ oracle replays the same vectors; or the mismatch is
  reported.
- 20 ns and 10 ns builds reported, pass or fail.

## Results

**Run.** 2026-10-26 on clean commit `2b63104`. The input file's
SHA-256 is `e884d29a…`, the value in `results/t66-saving-oot/run_info.json`;
`saving-policy.json` is `484f83a5…`. Structure: 32 trees, depth 4,
accumulator bound 198,414. The core, its description, the two-slot bundle
and `run_info.json` are in `results/t69-saving-tree-rtl/`.

**Unchanged contract.** `render_tree_rtl` of
`results/itch-models/tree-int8.json` still equals the committed
`rtl/generated/fpgafin_itch_tree.sv` byte for byte. Nothing under
`rtl/generated` or `artifacts/` changed.

**Exactness.** There are 2,955 golden inputs: 45 bundle extremes, 910
split-edge rows and 2,000 random rows (no duplicates). Their outputs run
from −128 to +127 (829 at −128, 11 at +127, 382 positive).
- iverilog (oss-cad-suite): the core reproduces all 2,955
  `saving_tree_score` values, each exactly 3 cycles after its input, one
  input per cycle (`RealSavingCoreTests`).
- Negative control: one expected value changed makes the testbench stop with
  `$fatal` ("row 1500").
- C++: `model_benchmark` loads the two-slot bundle and replays all 2,955
  vectors, giving `bit_exact_pass` (`results/t69/oracle/cpp-oracle.json`).
  A bundle with one flipped output byte is rejected.

**Out-of-context builds** (Vivado 2025.2, `GENERATED_DIR=results/t69-saving-tree-rtl
build.sh ooc-tree`, 2 jobs, manifests `git_tracked_dirty` false):

| Period | Slice LUTs | FFs | DSP | BRAM | WNS | WHS | Achievable period |
|---|---:|---:|---:|---:|---:|---:|---:|
| 20 ns | 1,407 | 663 | 0 | 0 | +8.118 ns | +0.157 ns | 11.882 ns |
| 10 ns | 1,436 | 663 | 0 | 0 | −1.000 ns | +0.157 ns | 11.000 ns |

- 10 ns fails by 1.0 ns. The critical path runs from a leaf register to the
  33-term sum (16 levels, 8 CARRY4).
- The two-head Gate A tree of the same size (32 × 4) takes 2,520 LUTs (T61).
- Vectorless dynamic power at 20 ns is 0.017 W.

**Decision path (inferred, not measured).** The core has the Gate A tree's
3-cycle latency, and its features and shifts equal the Gate A quantizer's.
The engine's rule `fill × (rebate − markout) > threshold` with
`fill = saving_score`, `markout = 0`, `rebate_q = 1` and `threshold = 0` is
the zero rule, decided in the same cycle. So a saving-tree decision should
take the measured posting-mode 22-27 cycles (0.44-0.54 µs at 50 MHz). This
was not run: the core needs a port adapter to enter `eth` or `uart_itch`.

**Checks.** `tests/test_saving_tree_rtl.py`,
`tests/test_itch_rtl_models.py`, `tests/test_cpp_tree.py` and
`tests/test_itch_student_sweep.py` (26 passed, none skipped).

**Labels.** These are research builds and simulations. They are not board
evidence, and cycle counts are not latency.

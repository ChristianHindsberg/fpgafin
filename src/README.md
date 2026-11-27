# Source layout

A map of the Python package under `src/`. Commands sit at the edge and do the
file and network I/O; the other packages take plain values and return plain
values.

| Package | Responsibility |
| --- | --- |
| `data/` | ITCH 5.0 and IEX DEEP+ decoding, order-by-order book replay, dataset files |
| `replay/` | Exact-queue passive-order simulation with race bounds |
| `research/` | The `itch-v1` contract, datasets, models, race and saving-model analyses |
| `deployment/` | INT8 export, reference arithmetic and the deployment bundle |
| `hardware/` | RTL generation, RTL simulation drivers, board protocol, Vivado report parsing |
| `commands/` | Command-line entry points |

Run a command as a module from the repository root:

```bash
uv run --locked python -m src.commands.itch_train --help
```

`scripts/reproduce.sh` runs the commands in order; see `docs/REPRODUCE.md`.

## Data (`data/`)

| Module | Purpose |
| --- | --- |
| `itch.py` | Nasdaq TotalView-ITCH 5.0 decoding into integer event arrays |
| `iex_deep.py` | IEX DEEP+ (`DPLS`) as the same event arrays |
| `l3_book.py` | Per-symbol order-by-order book replay and the raw `itch-v1` features |
| `synthetic_itch.py` | Random but valid single-symbol ITCH session for tests |
| `files.py` | Reading and writing extracted events and dataset files |

## Replay (`replay/`)

| Module | Purpose |
| --- | --- |
| `itch_queue_sim.py` | Exact-queue passive order simulation on a replayed book |
| `book_depth.py` | Walk the displayed far-side depth of a replayed book |

## Research (`research/`)

| Module | Purpose |
| --- | --- |
| `contract_itch.py` | The executable `itch-v1` research contract (`docs/RESEARCH_CONTRACT.md`) |
| `itch_dataset.py` | Examples and latency-grid outcomes for one symbol-day |
| `itch_models.py` | Teacher, INT8 students, posting policy, latency-to-value curve |
| `race_timing.py`, `race_replay.py` | Race timing and the probabilistic race replay |
| `itch_protection.py` | Event-driven quote protection (the learned cancel) |
| `must_complete.py`, `must_complete_saving.py` | Must-complete framing (post, then take the rest) and the model trained on its saving label |
| `saving_oot.py`, `saving_fresh.py`, `saving_haircut.py` | Saving-model out-of-time and fresh-day scoring, the execution haircut on takes |
| `sim_fidelity.py`, `simulator_mode.py` | Simulator-fidelity options and fee regimes |
| `extra_days.py` | Extra evaluation-only days (manifest, date check) |
| `day_stats.py`, `paired_tests.py`, `determinism.py` | Day-clustered statistics, paired tests over symbol-days, latency-histogram statistics |
| `preregistration.py` | Which pre-registered test a run is |

## Deployment (`deployment/`)

| Module | Purpose |
| --- | --- |
| `mlp.py` | INT8 export and reference for the two-head MLP student |
| `tree.py` | Integer tree-ensemble export, reference and bundle |
| `bundle.py` | Deterministic, fail-closed deployment bundles (`docs/DEPLOYMENT_BUNDLE.md`) |

## Hardware (`hardware/`)

| Module | Purpose |
| --- | --- |
| `tree_rtl.py`, `mlp_rtl.py`, `mlp_pipelined_rtl.py` | SystemVerilog generators for the tree and MLP models |
| `itch_book_model.py`, `book_heldout.py` | Capacity model of the on-chip book and its held-out test |
| `book_sim.py`, `system_sim.py`, `iverilog.py` | Drive the book and the board system RTL under iverilog |
| `risk_gate_model.py` | Integer reference model of `rtl/risk_gate.sv` |
| `eth_protocol.py` | Host side of the board's Ethernet protocol |
| `vivado_report.py` | Vivado report parsing |

## Commands (`commands/`)

| Commands | Purpose |
| --- | --- |
| `itch_extract`, `iex_extract`, `itch_extra_days`, `itch_dataset` | Extract per-symbol event files from raw days, manage the extra days, build datasets |
| `itch_train`, `itch_curve` | Fit, select, export and evaluate the `itch-v1` models; place each implementation on the latency-to-value curve |
| `itch_race_timing`, `race_timing_summary` | Race timing per symbol-day and pooled |
| `itch_race_replay` | Race replay and the minimum sufficient latency |
| `itch_protection` | Quote protection (the learned cancel the race replay uses) |
| `itch_must_complete` | Must-complete framing and the saving model (T62) |
| `itch_fidelity` | Simulator fidelity and fee regimes (T64) |
| `itch_saving_fidelity` | Saving model under the fidelity fixes, fee regimes and a second sealed day (T65) |
| `itch_saving_oot` | Frozen saving model out of time (T66) |
| `itch_saving_fresh` | Frozen saving model on fresh days and another era, and with routed takes (T70, T72, T75-T79) |
| `saving_tree_rtl`, `saving_board_rtl`, `board_slice_sim` | Saving tree as an RTL core (T69) and on the board (T71) |
| `determinism_report` | Latency determinism (board cycles, CPU calls) |
| `itch_capacity`, `itch_book_day`, `itch_book_heldout` | On-chip book capacity, full-day RTL book equivalence, held-out capacity test |
| `generate_itch_rtl`, `generate_student_rtl`, `export_deployment_bundle` | Model RTL, test vectors and deployment bundles from INT8 artifacts |
| `board_video_sim` | Record the board's VGA dashboard in RTL simulation |
| `snapshot_results`, `make_figures` | The hashed snapshot in `artifacts/results-snapshot/`, the README figures |
| `_run_info`, `_frozen_protection` | Shared helpers: `run_info.json` writer, frozen protection inputs |

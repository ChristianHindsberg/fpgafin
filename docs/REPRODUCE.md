# Reproducing the results

`scripts/reproduce.sh <stage>...` reproduces the study in stages; `--dry-run`
prints the commands and `--list` shows the stages. It runs on Linux and in Git
Bash on Windows. Every stage ends with an `EXPECTED:` line with the numbers to
compare. The repository ships scripts, manifests and hashes, not market data
(see [Data terms](#data-terms)).

## Quick check (laptop, no market data)

This needs only a laptop with the tools in the first four rows of
[Requirements](#requirements): no ITCH data, no board, no Vivado.
`scripts/check.sh` takes about 15 min on 24 cores.

```bash
uv sync --locked                 # Python 3.10 environment from uv.lock
scripts/check.sh                 # Python tests, C++ oracle, RTL testbenches, board sims, formal
uv run --locked python -m src.commands.make_figures \
    --results-dir artifacts/results-snapshot --out-dir results/figures-from-snapshot
uv run --locked python -c "import hashlib, json, pathlib; \
b = pathlib.Path('artifacts/results-snapshot'); \
p = json.loads((b / 'provenance.json').read_text(encoding='utf-8')); \
bad = [f['path'] for f in p['files'] \
       if hashlib.sha256((b / f['path']).read_bytes()).hexdigest() != f['sha256']]; \
print(len(p['files']) - len(bad), 'files match,', len(bad), 'differ:', bad)"
```

What to expect:
- `check.sh` ends with `ALL CHECKS PASSED`. A missing tool makes its suites
  skip with a message; a skip is not a pass.
- `make_figures` redraws the result figures from the committed results snapshot
  into `results/figures-from-snapshot/`; compare them with the committed `figures/`.
  A figure whose source file is not in the snapshot is skipped and named on stderr.
- The hash check prints `0 differ`. The snapshot is a hashed set of result tables,
  indexed by `provenance.json`.

The full run (the stages below) needs about 150 GB of disk and 32 GB RAM for the
data stages, many CPU-hours for `book` and `research`, and, for `board`, a
Nexys A7-100T, AMD Vivado and a USB-Ethernet adapter.

## Requirements

| Need | For |
|---|---|
| Python 3.10 and `uv` (`uv sync --locked`) | everything; never use another Python |
| gcc/g++ (C++17), cmake, ninja | C++ oracle (`check`) |
| iverilog (and vvp), verilator | RTL and board simulations, lint, `book` |
| yosys and yosys-smtbmc | formal proofs (`check`; skipped with a message if missing) |
| AMD Vivado 2025.2 or 2026.1 | `board` (bitstream build, JTAG programming) |
| Nexys A7-100T and a USB-Ethernet adapter (static 192.168.1.10/24 host address and neighbor entry for 192.168.1.128) | `board` replays |
| `curl`, `sha256sum`, about 150 GB of disk and 32 GB RAM for the data stages | `data`, `research` |

A missing tool makes its suites skip; a skip is not a pass. Read the log.

## Stages

| Stage | What it does | Disk / time | Expected result (source) |
|---|---|---|---|
| `data` | Resumable download of 8 day files, SHA-256 check against `manifests/itch-<day>.json`, scan, extraction of the 16-symbol universe (`manifests/itch-universe-v1.json`), datasets | about 100 GB raw (51 GB December week + 47 GB for the three 2026 days), about 9 GB derived per five days; download is hours, parsing 2-3 min per day on a laptop (`docs/DATA.md`) | all hashes equal the manifests; 12,102-12,138 directory symbols per December day (`docs/DATA.md`) |
| `models` | `itch_train` on the frozen split `manifests/itch-split-v1.json`, regenerates the model RTL and compares it byte for byte with `rtl/generated` | minutes to an hour; needs the datasets | identical RTL, Gate A holds (`docs/RESULTS_ITCH.md`, `results/itch-models/report.json`). Training is deterministic for this tree and dependency set (`uv.lock`); a different tree or library versions can change the bytes, and the script then warns instead of overwriting |
| `models-verify` | Prints SHA-256 of `rtl/generated/*` and the smoke bundle; no data | seconds | match `artifacts/fpgafin-smoke-bundle/model_manifest.json` and the board provenance in `boards/nexys_a7/README.md` |
| `check` | `scripts/check.sh` (Python, C++ oracle, RTL testbenches, board sims, lint, formal) | about 15 min on 24 cores | `ALL CHECKS PASSED` |
| `book` | `python -m src.commands.itch_book_day <day> <SYM>` on the 37 on-chip-exact symbol-days (iverilog, book RTL vs Python reference) | about 9.5 CPU-hours serial (34,200 s measured; run several processes by hand if needed); needs the extracted `.npz` files | 37 of 37 bit-exact, 1,288,630 decisions, 44,633,319 book events; the other 43 symbol-days fault because an order rests outside the ladder window (`results/book-fullday-c742fd2/run_info.json`) |
| `book-heldout` | `itch_capacity --days` on the six held-out days (2026-05-15, 2026-05-18, 2026-06-12, 2019-01-30, 2020-01-30, 2021-07-13; per-day universes), `itch_book_heldout select` (every exact-called symbol-day plus 10 faulty-called, seed 28), one `itch_book_day` per symbol-day under `xargs -P ${JOBS:-16}`, then `itch_book_heldout combine` | several CPU-hours (on the order of the `book` stage's 15 min per symbol-day); needs the held-out extracted `.npz` files (`DERIVED=` to point elsewhere) | run 2026-10-12 (clean `1551ae8`, about 25 CPU-hours at 10 jobs): 61 exact-and-bit-exact, 0 exact-but-diverged, 0 exact-but-faulted, 10 faulty-and-faulted, 0 missing; `claim holds: True`, conservatism 0.00, 2,172,735 bit-exact decisions (`results/book-heldout/summary.json`) |
| `research` | Race timing on the 80 symbol-days, the in-sample protection model, race replay and the minimum sufficient latency, determinism report | many CPU-hours; several steps need 3+ GB of RAM each, so do not run two at once; use a many-core machine | same-side cancel peak 33.5 us; MSL 1% of the learned-cancel benefit 13 us [9, 26], MSL 5% 107 us [66, 192] (`docs/RESULTS_RACE.md`, `results/race-timing-summary/density.csv`, `results/race-replay/msl.csv`) |
| `board` | `build.sh eth`, `program.sh`, full-day replays of the 37 symbol-days in posting mode and the 8 of 2025-12-12 in protection mode | Vivado build about 16 min or longer; the 46 full-day replays about 15 min over Ethernet (measured 2026-11-08) | 1,288,630 of 1,288,630 decisions bit-exact, 0 gaps, 22-27 core cycles posting and 22-29 protection (0.44-0.58 us), 289,722 of 289,722 protection actions, 50 MHz core (`boards/nexys_a7/README.md`, `docs/HARDWARE.md`) |

The other stages of `reproduce.sh --list`:

| Stage | What it does |
|---|---|
| `setup` | `uv sync --locked` |
| `data-extra` | The approved older and sealed days of `manifests/itch-extra-days.json`: download, hash, scan, universe, extraction, date check (the saving-model tests, `sealed` and `book-heldout` use their outputs) |
| `data-venues` | Download and hash-check the BX/PSX days (`manifests/itch-venues.json`) |
| `data-iex` | Download and hash-check the IEX DEEP+ pcaps (`manifests/iex-dpls-v1.json`, about 66 GB) |
| `train` | itch-v1 with the value teachers into `results/itch-models`, the models the research stages read; regenerates the model RTL and compares it with `rtl/generated` |
| `curve` | C++ oracle build, CPU latency benchmark, latency-to-value curve |
| `protection` | In-sample quote protection (the learned cancel the race replay uses) and the must-complete framing |
| `sealed` | Per sealed day: Gate A of the frozen models and the frozen tree |

The header of `scripts/reproduce.sh` (printed by `--list`) gives the stages,
their order and their outputs.

## Known gaps in the scripted flow

- **`models` is platform-bound.** On Windows it regenerates `rtl/generated/` byte
  for byte. On Linux the tree student still matches, but the MLP student's
  distillation (scikit-learn `MLPRegressor`, L-BFGS) depends on platform and thread
  count: Ubuntu 24.04 gives `artifact_sha256` `733cb4…` (default threads) and
  `136cfe…` (one thread) against the committed `66ef1e…`. The research stages use
  the committed models and are unaffected.
- The saving-model tests (T62-T79) are not a stage. Each pre-registration card and its section
  of `docs/RESULTS_ITCH.md` name the commands (`itch_must_complete`, `itch_fidelity`,
  `itch_saving_fidelity`, `itch_saving_oot`, `itch_saving_fresh`) and the `run_info.json` in
  `artifacts/results-snapshot/` records each run's command line.
- The `board` stage is not run as one script; the board runs are recorded per
  design in `boards/nexys_a7/README.md` with their transcripts.

## Not reproducible without the board

Everything under `board`: timing closure at 50 MHz (the margin is thin; see
`docs/RESULTS_PROTECTION.md`), the cycle counts from the last ITCH byte to the verdict,
the bit-exact replay of the real order-by-order stream on silicon, and the
determinism of the board latency. The simulations in `check` and `book` reproduce
the same bits in RTL simulation but are not hardware evidence. A finished
Vivado build is not evidence that the board works.

## Data terms

The repository ships no market data: no raw files, no extracted `.npz` files and no
datasets. No document found grants permission to redistribute the sample files or
data derived from them, so users download the files from the providers themselves.
Sources, hashes and each provider's terms are in [DATA.md](DATA.md), "Licences and
redistribution".

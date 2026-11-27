# FPGAFIN: what is a nanosecond of decision latency worth?

Slides from the talk: [What Is a Nanosecond Worth? (PDF)](docs/slides/what-is-a-nanosecond-worth.pdf)

**In short:** this project asks whether making a trading decision faster is
worth anything. It replays public Nasdaq stock-exchange data message by
message, and small models decide what to do with a waiting order. The same
models were built in Python, in C++ and as a circuit on an FPGA board (a
Digilent Nexys A7-100T), and on the board the FPGA matched the Python reference
on 1,288,630 of 1,288,630 decisions. The answer: on public data, latency below
about 100 µs is worth nothing measurable, while a model that chooses between
waiting and trading now saves about 0.1 ¢ per share in the replay.

FPGAFIN rebuilds the Nasdaq order book message by message from public
TotalView-ITCH 5.0 sample files, so the exact queue position of any
hypothetical order is known. On that replay, small models decide what a passive
(resting) order should do. The same models run bit-exactly as Python, C++,
SystemVerilog simulation and on a Digilent Nexys A7-100T FPGA, and the replay
measures what each implementation's decision latency is worth, from 100 ns to
10 ms.

The short answer: for these decisions, on public data, latency below about
100 µs is worth nothing measurable. This is a research result, not a trading
result. Nothing here is a profit claim.

![Posting value against decision latency, with each implementation placed on the curve](figures/fig_value_curve_impl.png)

| Implementation | Decision latency |
|---|---|
| Decision tree in FPGA logic | 60 ns (3 cycles at 50 MHz) |
| Pipelined INT8 MLP, FPGA | 240 ns |
| Tree, CPU (per call, median over 1,000-call batches) | 435 ns |
| Whole on-chip path, last ITCH byte to verdict, measured on the board | 440–540 ns |
| MLP, CPU (same measure) | 2.8 µs |
| Serial INT8 MLP, FPGA | 25.2 µs |

<p align="center">
  <img src="figures/board_nexys_a7.jpg" width="320"
       alt="The Digilent Nexys A7-100T board, programmed, with Ethernet and USB connected">
</p>

## Reproduce in three commands

No market data is needed. With Python 3.10 and [`uv`](https://docs.astral.sh/uv/):

```bash
uv sync --locked                    # pinned environment
scripts/check.sh                    # Python, C++, RTL, lint and formal checks, incl. bit-exact comparisons
uv run --locked python -m src.commands.make_figures \
    --results-dir artifacts/results-snapshot --out-dir results/figures  # redraw the figures
```

`scripts/check.sh` also needs CMake, g++, `iverilog` and `verilator` (see
[Setup details](#setup-details)). With Python and `uv` alone,
`uv run --locked pytest` runs the Python tests; the hardware-tool tests skip.

The full study, from the ITCH downloads to the board replays, is in
[Reproducing the study](#reproducing-the-study).

## Findings

Values are in replay units per 100-share order; 20,000 units is one cent per
share. Brackets are 95% intervals. Details, caveats and every other number are
in [docs/RESULTS_ITCH.md](docs/RESULTS_ITCH.md) and
[docs/RESULTS_RACE.md](docs/RESULTS_RACE.md).

### 1. The value of a decision is flat from 60 ns to 100 µs

Every implementation, from the 60 ns FPGA tree to the 25.2 µs serial MLP, sits
on the flat part of the curve. Value starts to move between 100 µs and 1 ms.
Below 30 µs (shaded) public data cannot say who wins a race, because it shows
only the winners, so the curve there is bracketed by an optimistic and a
pessimistic bound rather than resolved. No claim is made that a faster core
earns more. The latencies of each implementation are in the table above.

### 2. Fills are predictable, but posting at the touch does not pay

The models predict whether a resting order fills (Brier 0.089 for the
gradient-boosted model against 0.108 for the base rate on seen symbols; 0.091
for the INT8 tree). At equal
posting rates they remove 55–75% of the loss of posting at random. But no
posting rule is profitable at the assumed fees ($0.0020 rebate, $0.0030 taker
fee per share): always posting loses 862 [336, 1,520] units per order on
held-out symbols, and the best-ranked 10% still loses 32. Orders that fill at
the best price are adversely selected by more than the rebate. A second sealed
day gives the same result.

### 3. Competitors react in about 34 µs

![Excess reaction density after a sweep, peaking at 33.5 µs](figures/fig_reaction_density.png)

After a sweep empties the best price, other participants' cancels arrive mostly
20–200 µs later, with a sharp peak at 33.5 µs that placebo triggers do not
show. A cancel has to reach the exchange within 13 µs [9, 26] of the trigger to
keep 99% of its benefit, and within 107 µs [66, 192] to keep 95%. These are
exchange-to-exchange times estimated from public data, not a measurement of
this hardware.

### 4. A model that chooses between posting and taking saves about 0.1 ¢ per share

![Gain of the saving model over always posting, per day](figures/fig_saving_days.png)

For an order that must execute, a model that chooses "post and wait" or "take
now" beats always posting. This is the strongest positive result, and every
test of it was written down in
[docs/preregistrations/](docs/preregistrations/README.md) before its data was
read.

| Test | Gain over always posting | Days positive |
|---|---|---|
| Six out-of-time days ([T66](docs/preregistrations/T66-saving-model-out-of-time.md)) | +1,559 [700, 2,486] | 6 of 6 |
| Seven fresh days ([T72](docs/preregistrations/T72-saving-model-last-fresh-days.md)) | +3,042 [900, 5,184] | 7 of 7 |
| Refit on 2019–20, tested on 2025–26 ([T75](docs/preregistrations/T75-saving-model-era-transfer.md)) | +693 [420, 967] | 4 of 4 |
| Takes routed across Nasdaq and IEX ([T79](docs/preregistrations/T79-saving-model-iex-routing-11-28.md)) | +1,716 [592, 2,840] | 5 of 5 |

A 1,407-LUT INT8 tree keeps almost all of the gain (+2,957 on the fresh days).
The gain comes from the tail: the median symbol-day is well below the mean. It
is a replay result with no market impact.

![Saving against taking now, in cents per share, by decision latency](figures/fig_saving_latency.png)

### 5. On the board

Over Ethernet at 50 MHz, the FPGA matched the Python reference on 1,288,630 of
1,288,630 decisions across 37 full symbol-days (44.2 million ITCH messages), in
22–27 clock cycles from the last ITCH byte to the verdict. Only 37 of 80
symbol-days fit the on-chip order book; the others are detected and refused.
The pre-trade risk gate (position limits, rate limit, kill switch) is proven
with bounded model checking and k-induction.

### 6. What did not work

- **Posting on other venues.** With takes routed to the best price across
  venues, posting on BX loses (−1,351) and PSX is not confirmed (+246)
  ([T76](docs/preregistrations/T76-saving-model-routed-takes.md)).
- **A directional taker.** Trading the same short-term price forecast as a
  taker lost money after spread and fees (pre-registered as T67; that side
  study is not part of this repository).

### Limits

- The models are trained on one week of public sample data. They are research
  models, not a market policy.
- Fees are assumed, and the replay has no market impact.
- Board latencies are on-chip cycle counts. There is no end-to-end
  tick-to-trade measurement.
- Latencies inside the 30 µs race window cannot be resolved by replay.

[docs/LIMITATIONS.md](docs/LIMITATIONS.md) lists the threats to validity and
where the record of a run is incomplete.

## Hardware

The target (pictured at the top) is a Digilent Nexys A7-100T (AMD Artix-7 `xc7a100tcsg324-1`). The
`eth` design takes ITCH over 100 Mb Ethernet (RMII/UDP), rebuilds the book on
chip, runs three INT8 model cores and the formally verified risk gate at
50 MHz, and reports each verdict back over UDP; `uart_itch` does the same over
the micro-USB UART with a VGA dashboard. Builds, programming and every board
run are in the [board guide](boards/nexys_a7/README.md); area and timing are
in [docs/HARDWARE.md](docs/HARDWARE.md).

![VGA dashboard in RTL simulation during an ITCH replay](figures/board_dashboard_sim.gif)

*The VGA dashboard in RTL simulation (not a camera recording), replaying the
first 15 minutes after the open of QBTS on 2025-12-12 at the 100 Mb/s wire
rate: 1,044 decisions over 11 VGA frames of 16.8 ms of board time each, shown
30x slower. Top: the last decision's 20 features and the tree's two outputs
(fill in green, markout in red); bottom: the latency histogram (last ITCH byte
to verdict, in clock cycles, log scale); a green border means the book is
valid and the risk gate armed. Made with
`python -m src.commands.board_video_sim --slowdown 30`, which needs the extracted ITCH data.*

## Setup details

No market data is needed for this. You need Python 3.10 and
[`uv`](https://docs.astral.sh/uv/); the C++, RTL and formal checks also need
CMake ≥ 3.20, g++, `iverilog`, `verilator` and Yosys with yosys-smtbmc and
yices or z3. Without `iverilog` or `g++` the Python tests that need them skip
with a message (a skip is not a pass); the later C++, RTL and board steps of
`scripts/check.sh` need `cmake`, `iverilog` and `verilator` and fail without
them. Some tests read the Git commit, so run them in a clone, not an unpacked
archive. Tested on Windows 11 with Python 3.10 (via uv) and no hardware tools:
321 Python tests passed and 49 skipped; the C++, RTL and formal steps were not run.
On Ubuntu 22.04 (WSL) with the OSS CAD Suite build of 2026-11-27, `scripts/check.sh`
ended with `ALL CHECKS PASSED`: 367 Python tests (3 skipped, they need local
`results/` or ITCH data), 4 C++ tests, every RTL and board testbench, `verilator`
lint and 11 formal checks.

```bash
uv sync --locked
scripts/check.sh
```

`scripts/check.sh` runs the Python tests, the C++ integer reference against
every golden vector, the RTL and board testbenches, `verilator` lint and the
formal proofs. The Python tests include the Python/C++/RTL bit-exact
comparisons.

To redraw the figures from the committed results:

```bash
uv run --locked python -m src.commands.make_figures \
    --results-dir artifacts/results-snapshot --out-dir results/figures
```

The C++ reference on its own:

```bash
cmake -S . -B build && cmake --build build --target cpu_reference
./build/cpu_reference artifacts/fpgafin-smoke-bundle
```

It verifies the bundle and every golden vector before printing
`bit_exact_pass`. That bundle is a small synthetic model used to test the
toolchain, not one of the trained models.

### Windows

The project runs natively on Windows with the toolchain from winget and MSYS2:

```powershell
winget install astral-sh.uv ezwinports.make MSYS2.MSYS2
C:\msys64\usr\bin\bash.exe -lc "pacman -Syu --noconfirm"   # run twice
C:\msys64\usr\bin\bash.exe -lc "pacman -S --needed --noconfirm mingw-w64-ucrt-x86_64-{gcc,cmake,ninja,iverilog,verilator}"
```

Add `C:\msys64\ucrt64\bin` to `Path` and set `CMAKE_GENERATOR=Ninja`,
`VERILATOR=verilator_bin` and
`VERILATOR_ROOT=C:\msys64\ucrt64\share\verilator` (the MSYS2 `verilator`
wrapper is a Perl script that does not run under Git Bash's Perl). Then run the
two commands above in a new Git Bash terminal.

## Reproducing the study

The repository ships scripts, manifests and hashes, not market data. The ITCH
files are Nasdaq's free TotalView-ITCH 5.0 samples, downloaded from
<https://emi.nasdaq.com/ITCH/Nasdaq%20ITCH/> and checked against the SHA-256s
in `manifests/` (terms and days used: [docs/DATA.md](docs/DATA.md)).
[docs/REPRODUCE.md](docs/REPRODUCE.md) runs the whole study in stages with
`scripts/reproduce.sh`, from the download and hash check of the ITCH files to
the board replays, and lists each stage's disk, time and expected numbers.
Building bitstreams needs AMD Vivado; see the
[board guide](boards/nexys_a7/README.md).

## Layout

```text
src/           Python: ITCH parsing, order-book replay, features, models, experiments, INT8 export
cpp/           C++17 bundle loader and integer reference
rtl/           SystemVerilog: INT8 layers, generated models, ITCH parser, book, decision engine, risk gate
boards/        Nexys A7 designs and the Vivado build and programming scripts
formal/        Yosys/SMT proofs of the risk gate, the ITCH decision and the Ethernet report
tests/         Python tests and the Python/C++/RTL bit-exact comparisons
artifacts/     The synthetic test bundle with golden vectors, and a hashed snapshot of result tables
figures/       Result figures and their captions
manifests/     Day-file and split manifests (URL, size, SHA-256)
docs/          Documentation (below)
```

## Documentation

| File | What it holds |
|---|---|
| [RESULTS_ITCH.md](docs/RESULTS_ITCH.md) | Prediction, policy value, the latency curve, the saving model and its tests |
| [RESULTS_RACE.md](docs/RESULTS_RACE.md) | Competitor reaction times, race replay, minimum sufficient latency |
| [RESULTS_PROTECTION.md](docs/RESULTS_PROTECTION.md) | The quote-protection model (the learned cancel) and the same-cycle action on chip |
| [preregistrations/](docs/preregistrations/README.md) | One file per pre-registered saving-model test (`T62`–`T79`), with its verdict |
| [RESEARCH_CONTRACT.md](docs/RESEARCH_CONTRACT.md) | The frozen labels, queue rules, race bounds, features, splits and metrics |
| [DATA.md](docs/DATA.md) | Data sources, the days used and their limits |
| [DEPLOYMENT_BUNDLE.md](docs/DEPLOYMENT_BUNDLE.md) | The INT8 numerical contract that Python, C++, RTL and the board reproduce |
| [HARDWARE.md](docs/HARDWARE.md) | RTL behaviour, area and timing |
| [boards/nexys_a7/README.md](boards/nexys_a7/README.md) | Board builds, programming, the demo and board evidence |
| [REPRODUCE.md](docs/REPRODUCE.md) | Running the study stage by stage |
| [LIMITATIONS.md](docs/LIMITATIONS.md) | Threats to validity and gaps in the run records |
| [src/README.md](src/README.md) | Python module map |

## Licence and citation

Code, RTL and scripts are Apache-2.0 ([`LICENSE`](LICENSE), [`NOTICE`](NOTICE));
documentation and figures are CC-BY-4.0
([`LICENSES/CC-BY-4.0.txt`](LICENSES/CC-BY-4.0.txt)). To cite this work, use
[`CITATION.cff`](CITATION.cff). The ITCH data is Nasdaq's and is not covered.

### Credits

- [PicoJSON](https://github.com/kazuho/picojson) (BSD-2-Clause) and
  [PicoSHA2](https://github.com/okdshin/PicoSHA2) (MIT) are vendored in
  `third_party/`.
- Board pin constraints are transcribed from Digilent's
  [Nexys A7-100T master XDC](https://github.com/Digilent/digilent-xdc).
- Market data: Nasdaq TotalView-ITCH 5.0 sample files and IEX DEEP+. None is
  included. Data provided for free by IEX. By accessing or using IEX
  Historical Data, you agree to the IEX Historical Data Terms of Use.

Details are in [`NOTICE`](NOTICE) and [docs/DATA.md](docs/DATA.md).

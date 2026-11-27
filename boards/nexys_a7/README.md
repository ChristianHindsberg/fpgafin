# Nexys A7 board target

This directory is the AMD/Xilinx demonstration target. It contains the board
shell (UART, packet engine, top levels), the Digilent pin constraints, and the
Vivado batch flow. The numerical model is the RTL under `../../rtl`.

The default part is `xc7a100tcsg324-1` (Nexys A7-100T). Pins were transcribed
from Digilent's [Nexys A7-100T master XDC at commit
00a34049](https://github.com/Digilent/digilent-xdc/blob/00a3404901f35aa9567b01ecb3f2c233b6efe9f4/Nexys-A7-100T-Master.xdc).
The 50T uses the same pins. To build for it, pass its part as the third
argument to `build.sh`, and pass `xc7a50t*` to `program.sh`. Check the marking
on the physical board before you program it.

The [evidence table](#evidence-on-the-board) lists every board run. RTL
behaviour, per-block out-of-context builds and the Vivado directive sweeps are
in [docs/HARDWARE.md](../../docs/HARDWARE.md).

## Designs

| Design | Top | What it proves |
|---|---|---|
| `led` | `fpgafin_nexys_led_top` | Clock, reset, and pins: an 8-LED counter. LED0 toggles about every 0.34 s, and CPU_RESETN clears the counter. |
| `uart` | `fpgafin_nexys_uart_loopback_top` | 115200-baud byte echo through a buffer. LED0 is a heartbeat; LED1 latches if the buffer overflows. |
| `model` | `fpgafin_nexys_model_uart_top` | The provisional two-head INT8 student behind a framed, CRC-checked UART packet ABI (described below). Runs at 50 MHz from an MMCM (see below). |
| `uart_itch` | `fpgafin_nexys_uart_itch_top` | The itch-v1 system over the micro-USB UART (no Ethernet cable): the on-chip ITCH parser and book, three model cores, the same-cycle action, the formally verified risk gate, and a VGA dashboard, at 50 MHz. |
| `eth` | `fpgafin_nexys_eth_top` | The same system over 100 Mb Ethernet: RMII/UDP on the 50 MHz reference clock, and the system core on a second 50 MHz clock behind async FIFOs (`eth_core_bridge.sv`). |

The `led`, `uart` and `model` builds used Vivado 2026.1. The board runs of
`uart_itch` and `eth` are in the [evidence table](#evidence-on-the-board).

**Model clock.** At 100 MHz the routed `model` build misses timing (WNS −5.116
ns, 1,537 failing endpoints; Vivado 2026.1, 2026-10-05) on the serial MAC in
`rtl/int8_affine_layer.sv`. The board top therefore derives a 50 MHz clock
with an MMCM under `` `ifdef SYNTHESIS ``. The 1,738-cycle schedule is
unchanged, so one inference takes 34.8 µs on the board.

## Without Vivado: simulation and lint

```bash
make -C boards/nexys_a7 sim lint                 # LED + UART benches, verilator -Wall
uv run pytest tests/test_nexys_model_packet.py   # all 105 golden vectors through the packet engine
```

`scripts/check.sh` at the repository root runs these together with the Python,
C++, and RTL suites under `rtl/`. Set `FPGAFIN_KEEP_SIM=1` to keep the
simulation directories of the book and board tests for debugging.

## With Vivado: bitstreams

```bash
boards/nexys_a7/build.sh led       # -> results/nexys-a7-led/
boards/nexys_a7/build.sh uart      # -> results/nexys-a7-uart/
boards/nexys_a7/build.sh model     # -> results/nexys-a7-model/
boards/nexys_a7/build.sh ooc-tree "" 10   # one block out of context at 10 ns
                                          # -> results/nexys-a7-ooc-tree-10ns/
```

`ooc-<core>` (tree, pipelined, serial, book, parser, risk-gate, engine) runs
`ooc.tcl`: the block alone, no I/O, no bitstream, at the period given in ns
(default 20). It does not fail on negative slack. The results are in
`docs/HARDWARE.md` "Per-block out-of-context builds".

`build.sh` uses `$VIVADO`, then `vivado` on `PATH`, then, under WSL or Git
Bash on Windows, the newest install below `C:\AMDDesignTools`, `C:\AMD`, or
`C:\Xilinx`. On Windows, run the scripts from Git Bash. Vivado 2026.1 needs
its free BASIC license activated before batch mode starts.

The build runs Vivado in non-project mode from [`build.tcl`](build.tcl): synth
→ opt → place → phys_opt → route. **If routed setup or hold slack is negative,
the build fails before it writes a bitstream.** Otherwise the output directory
contains `fpgafin_nexys_<design>.bit`, the utilization, timing, DRC and power
reports, and `manifest.json`: the Vivado version, SHA-256 of every input and
output, the git commit and its dirty state, and the parsed slack and
utilization. `results/` is ignored by Git.

## Programming and board checks

```bash
boards/nexys_a7/program.sh results/nexys-a7-led/fpgafin_nexys_led.bit
```

The board's USB connection carries both JTAG and the UART. Keep it attached to
Windows; don't pass it through to WSL with `usbipd`. The UART is the FTDI "USB
Serial Port": find its `COMn` number in Device Manager.

On Windows, use the project venv (see the root README) and run from the
repository root:

```powershell
.venv\Scripts\python.exe boards\nexys_a7\check_uart.py --port <COMn> `
   --output results\nexys-a7-uart\host-transcript.json
.venv\Scripts\python.exe boards\nexys_a7\check_model.py --port <COMn> `
   --output results\nexys-a7-model\host-transcript.json
```

On a native Linux host, run `uv sync --group board`, then `uv run python
boards/nexys_a7/check_model.py --port /dev/ttyUSB1 --output ...`.

**A finished build is not evidence that the board works.** Record the board
revision, the programming log (`program.log`, written by `program.sh`), the
LED and reset observation, and the host transcript alongside the manifest.
Label all of these results `provisional-smoke-hardware`: on-chip evidence from
short board runs, meaning cycle counts and bit-exactness, not end-to-end
latency.

## Model packet ABI (`model` design)

The format is little-endian. Each packet is `A5 5A`, version `01`, type `u8`,
sequence `u16`, payload length `u16`, a payload of at most 64 bytes, and
CRC-16/CCITT-FALSE `u16`. The CRC covers version through payload, with initial
value `FFFF`, polynomial `1021`, and no final XOR. The host sends one request
and waits for the full response before sending the next.

| Request | Payload | Response |
|---|---|---|
| `01` echo | 0–64 bytes | `81`, identical bytes |
| `02` inference | receive timestamp `u64`, then 50 signed INT8 features | `82`, timestamp `u64`, fill INT8, markout INT8, core cycles `u32` |
| `03` identity | empty | `83`, raw 32-byte smoke-bundle SHA-256 |

Malformed requests get type `E0` with a one-byte error code: `01` length, `02`
CRC, `03` version, `04` type/shape. A request that declares more than 64 bytes
is drained before the `E0`/`01` response is sent, so the link stays in step.
Bytes that arrive during inference or transmission are discarded and counted,
and LED1 latches once any byte is dropped.

`check_model.py` replays all 105 smoke vectors. It requires bit-exact heads
and exactly 1,738 core cycles per inference, without UART wire time.

## itch-v1 system designs (`uart_itch` and `eth`)

### Designs and clocks

Both designs contain the same `itch_system_core.sv`: the command engine; the
on-chip ITCH parser, book and features; three model cores (serial MLP,
pipelined MLP, tree); the same-cycle action rule and the formally verified
risk gate; and an 8-entry reply FIFO. They differ only in transport and clock:

| Design | Transport | Clock |
|---|---|---|
| `uart_itch` | the micro-USB cable (FTDI UART), 1 Mbaud, framed | 50 MHz from an MMCM |
| `eth` | 100 Mb Ethernet, RMII/UDP | 50 MHz transport, 50 MHz core |

The system core runs at 50 MHz in both designs; the first board runs used a 25
MHz core. Vivado's placement varies with its directives
([docs/HARDWARE.md](../../docs/HARDWARE.md), "Directive sweeps of the full
designs"), so rebuild and check timing after any change to the core. Cycle
counts do not depend on the clock.

**RMII timing in `eth`.** The LAN8720A drives RX data 2–14 ns after its REFCLK
edge, so `eth_model.xdc` uses a setup-only multicycle path; do not add `-hold
1`. Both RMII margins rest on the datasheet window; timing closure does not
show that RMII works, only a board run can. Replies go to the sender of the
most recent frame, so the design serves one host at a time.

**Generate the model cores first.** They come from the selected `itch-v1`
artifacts (`results/itch-models/` after `python -m src.commands.itch_train`):

```bash
python -m src.commands.generate_itch_rtl results/itch-models/mlp-int8.json \
    results/itch-models/tree-int8.json --output-dir rtl/generated
make -C boards/nexys_a7 lint-eth      # lints both tops
boards/nexys_a7/build.sh uart_itch    # Vivado, about 16 minutes
```

Simulation without Vivado: `tests/test_nexys_eth.py` (RMII dibits through the
whole core), `tests/test_nexys_uart_itch.py` (the UART top) and
`tests/test_vga_dashboard.py` (a full VGA frame against a reference).

### Protocol, controls and how to check

**UART framing** (`uart_payload_link.sv`, both directions):
`A5 5A | length u16 LE | payload | CRC-16/CCITT-FALSE u16 LE`. The CRC covers
the length and the payload. The payloads are the UDP payloads below. The
host helpers are `eth_protocol.uart_frame` and `uart_payloads`.

**Ethernet link.** Connect the board's Ethernet jack to the host directly.
Give the host interface a static address on 192.168.1.0/24. The board does not
answer ARP, so add a static neighbor for it:

```powershell
netsh interface ipv4 add neighbors "Ethernet" 192.168.1.128 02-00-00-46-50-47
```

**Protocol** (UDP to board 192.168.1.128:5001, or UART frames; little-endian;
replies go to the sender). Encoders and decoders are in
`src/hardware/eth_protocol.py`.

| Command | Payload | Reply |
|---|---|---|
| `01` echo | any bytes | `81` + the same bytes |
| `10` infer | model and side, seq u16, ts u64, 20 INT8 features, price u32 | `90`, heads, post, accept, reason, latency cycles u32, model cycles u32 |
| `30` configure | threshold i32, rebate_q i8, order shares, size/position/notional limits, reference price, price band, arm/kill flags | `B0` |
| `31` ITCH setup | locate, ladder base, candidate side and offset, model, protection-mode flag, spacing, open exclusion, last decision time, max spread, 20 feature shifts, cancel and move thresholds | `B1`, sent after the book's clear sweep |
| `20` ITCH | length-prefixed ITCH 5.0 messages, as in the sample files | one `A0` per decision: timestamp, 20 INT8 features, heads, action, accept, reason, last-byte-to-verdict cycles, decision count |
| `40` report | fill or cancel, side, shares | `C0`, position, open buy, open sell (`C1`, unchanged, if shares exceed the open quantity) |

**Setup.** `31` resets the book and the streamed risk gate, which comes back
killed; re-arm it with `30`. The reset zeroes every order-table set and ladder
level in block RAM, which takes 4,096 cycles, and `B1` is sent only when that
sweep is done. If an ITCH event arrives while the previous one still waits for
the book, the event is lost, and that latches the book fault (LED4).

**Actions.** The action is chosen in the cycle the model's heads become valid.
In posting mode the engine posts when `fill_q · (rebate_q − markout_q)`
exceeds the threshold. In protection mode it cancels when the fill head
exceeds the cancel threshold, moves one tick back when it exceeds the move
threshold, and otherwise keeps. Cancels skip the risk gate; posts and moves go
through it. Latency in the replies counts system-clock cycles from the last
request or ITCH byte leaving the receiver to the final verdict. It excludes
wire time, the PHY or UART, and the reply transmission.

**Controls.**
- **Buttons:** BTNC kills the risk gate (latched); BTNU arms it.
- **Switches:** SW2 enables the switch model select SW1:0 for the ITCH path
  (0 serial MLP, 1 pipelined MLP, 2 tree). When SW2 is on, it overrides the
  model the host requests, so check the switches before a run. ON is pushed
  away from the board's bottom edge; SW0 is the rightmost.
- **LEDs on `uart_itch`:** LED0 heartbeat, LED1 a frame was received, LED2 a
  UART CRC error was seen, LED3 killed, LED4 ITCH book fault.
- **VGA (640x480):** the last decision's features and heads, a strip coloured
  by the model that ran it (serial white, pipelined magenta, tree cyan), and a
  log-scaled latency histogram with 1-cycle bins. The border is red while
  killed, green when the book is valid, grey on a book fault. BTNU also clears
  the histogram. The layout is documented in the header of `vga_dashboard.sv`.

**Check on hardware** (after programming):

```powershell
$env:PYTHONPATH = "."
.venv\Scripts\python.exe boards\nexys_a7\check_eth_model.py --serial <COMn> `
   --itch data\itch\derived\2025-12-12\QBTS.npz --minutes 15 `
   --output results\nexys-a7-uart_itch\host-transcript.json
```

Use `--board 192.168.1.128` instead of `--serial <COMn>` for `eth`. The first
five minutes after the open are excluded by contract, so `--minutes` must
exceed 5. `--protect` runs protection mode. The script runs every shared
golden vector through each model core, replays the slice through the on-chip
path, and matches decisions to the Python chain by timestamp. The host paces
by credit (`--window`, default 4).

**A different tree in the tree slot.** `rtl/generated` keeps the posting tree.
To run another tree, generate a second set of cores into `results/`, build
from it with `GENERATED_DIR`, and check against the same models file. For the
trained protection tree, with the report's thresholds:

```bash
python -m src.commands.generate_itch_rtl results/itch-models/mlp-int8.json \
    --tree-artifact results/itch-protection/protection-tree-int8.json \
    --output-dir results/itch-protection-rtl
GENERATED_DIR=results/itch-protection-rtl boards/nexys_a7/build.sh eth \
    results/nexys-a7-eth-protection
PYTHONPATH=. python boards/nexys_a7/check_eth_model.py --board 192.168.1.128 \
    --models results/itch-protection-rtl/fpgafin_itch_models.json \
    --protect --protection-report results/itch-protection/report.json \
    --itch data/itch/derived/2025-12-12/QBTS.npz --minutes 15 \
    --output results/nexys-a7-eth-protection/host-transcript-qbts.json
```

The checker refuses a models file whose `tree_role` or artifact hashes do not
match. Board decisions are the candidate quote at the decision spacing, not
the study's per-order monitoring rows, so this checks the model and rule on
chip, not the study's value.

For the saving tree (`docs/HARDWARE.md` "Saving tree in hardware"), build with
`GENERATED_DIR=results/t71-saving-board-rtl` and pass `--models
results/t71-saving-board-rtl/fpgafin_itch_models.json --saving
results/t69-saving-tree-rtl/saving-tree-int8.json` to the checker.

### Demo checklist (buttons, switches, LEDs, VGA)

A person presses the buttons and watches the LEDs and the VGA monitor. Add
`--controls` to the check command above: the script asks for each observation,
checks the replies, and stores both in its transcript (`--no-vga` skips the
VGA questions). The two MLP cores give the same heads, so the script tells
them apart by latency: only the serial core's decisions take more than its
1,258 model cycles.

Recorded on 2026-10-13 with `uart_itch` built by Vivado 2026.1 from `ff91b2c`
(bitstream SHA-256
`121a7ae141f439056c84fc24295b9de41e9fa349e7155b32a48c11ebc804cea3`), with a
VGA monitor: 20 of 20 steps ok, no failures.

| # | Check | Observed |
|---|---|---|
| 1 | VGA shows the last decision's 20 feature bars, the fill and markout heads, and the latency histogram during a replay | Observed: feature bars, the two heads and the latency histogram on the VGA during the SW2-off replay |
| 2 | BTNC kills: LED3 on, VGA border red | Observed: LED3 on, VGA border red |
| 3 | After BTNC, a post is refused with reason 1 (killed) in the `90` reply | Post refused, reason 1 (REASON_KILLED) |
| 4 | BTNU re-arms: LED3 off, border not red, the next post is accepted (reason 0) | Observed: LED3 off, border not red, post accepted again (reason 0) |
| 5 | SW2 off: the ITCH slice runs the requested tree (features and tree heads bit-exact) | 1044/1044 decisions, features and tree heads exact, 22-27 cycles |
| 6 | SW2 on, SW1:0 = 00: the ITCH slice runs the serial MLP (MLP heads, above 1,258 cycles) | Serial MLP selected: 1044/1044 decisions, features and MLP heads exact, 1278-1283 cycles (simulation 1278-1279) |
| 7 | SW2 on, SW1:0 = 01: the pipelined MLP (MLP heads, below 1,258 cycles) | MLP heads, 31-36 cycles |
| 8 | SW2 on, SW1:0 = 10 and 11: the tree | Tree, 22-27 cycles |
| 9 | With any switch setting, the `10` infer golden vector returns the requested tree's heads | Golden vector exact for serial MLP, pipelined MLP and tree |
| 10 | LED2 (CRC error) and LED4 (book fault) stay off through a clean replay | LED2 and LED4 off after the clean replay |
| 11 | Dashboard upgrade (model strip, SW2..SW0 squares, 1-cycle log histogram over 16..47+ cycles with ticks, BTNU clear) | Bitstream `d755b7cad8c832015fb4ae69aa81961694a1b6dbb4b6d7885baad4e67ae0cf1b`. Observed: tree replay strip cyan, squares grey, bars at 22-27 cycles; SW2 on (serial, 1278-1283 cycles) strip and SW2 square white, one bar in the overflow bin. Final RTL with the registered log height (bitstream `71f4e4c55455dc5923afafcc64cf7f9077235da70867d4a2e463f79e24b66de3`): tree replay 1044/1044 bit-exact; screen not re-inspected |

## Evidence on the board

Every run below is `provisional-smoke-hardware`: the itch-v1 models are
research models, and nothing is sent to a venue. Unless noted, the build is
from a clean commit, the slice is QBTS on 2025-12-12, the first 15 minutes
after the open (54,337 messages, 1,044 decisions), the model is the posting
tree, and golden vectors are the 45 shared vectors through each of the three
cores. "Full days" are the symbol-days whose book fits on chip, replayed from
the open to the close. Bit-exact means timestamp, 20 features and heads equal
the Python chain, with no missing decisions and no gaps in the board's
decision count. Cycles count core cycles from the last ITCH byte to the
verdict. `artifacts/results-snapshot/export/board_runs.csv` has one row per
Ethernet run of the `c742fd2` build (messages, decisions, bit-exact count,
cycle quantiles), flattened from the host transcripts.

| # | Date | Design (core clock) | RTL commit | Vivado | WNS / WHS | What was checked | Result |
|---|---|---|---|---|---|---|---|
| 1 | 2026-10-07 | `uart_itch` (25 MHz) | dirty tree | 2026.1 | +4.447 / +0.041 ns | echo; golden vectors; slice in posting mode, two sessions without reprogramming; slice in protection mode | all bit-exact; 1,044 of 1,044 in each session; 22–27 cycles; all 1,044 actions matched |
| 2 | 2026-10-08 | `eth` (25 MHz) | `6f348ee` | 2025.2 | +2.697 / +0.008 ns | echo; golden vectors; slice in posting and protection modes | all bit-exact; 1,044 of 1,044 in both modes; all 1,044 actions matched |
| 3 | 2026-10-09 | `eth` (25 MHz) | `6f348ee` | 2025.2 | as row 2 | full days, the 8 symbols of 2025-12-12, posting | **failed on 5 of 8**: lost replies and wrong feature bytes (reply-queue bug, fixed in `027ee35`) |
| 4 | 2026-10-09 | `eth` (25 MHz) | `027ee35` | 2025.2 | +2.697 / +0.048 ns | full days, the same 8 symbols, posting; RKLB as control | 289,722 of 289,722 bit-exact, 0 gaps, 22–27 cycles; RKLB fails closed |
| 5 | 2026-10-09 | `eth` (50 MHz) | `d695697` | 2025.2 | +0.227 / +0.024 ns | golden vectors; slice in both modes; 8 full days in both modes; all 37 exact symbol-days, posting | all bit-exact, 0 gaps; 1,288,630 decisions over 37 days; 22–27 cycles (0.44–0.54 µs) |
| 6 | 2026-10-09 | `uart_itch` (50 MHz) | `d695697` | 2025.2 | +0.159 ns WNS | golden vectors; slice in both modes | bit-exact |
| 7 | 2026-10-09 | `eth` (50 MHz) | `c742fd2` | 2025.2 | +1.635 / +0.017 ns | golden vectors; slice; 37 full days posting; 8 full days protection; RKLB | 1,288,630 of 1,288,630 and 289,722 of 289,722 bit-exact, 0 gaps; 22–27 cycles posting, 22–29 protection; RKLB fails closed |
| 8 | 2026-10-09 | `uart_itch` (50 MHz) | `c742fd2` | 2025.2 | +1.327 / +0.051 ns | golden vectors; slice in both modes | bit-exact; 1,044 of 1,044 in both modes, 22–27 cycles |
| 9 | 2026-10-12 | `eth` (50 MHz), protection tree in the tree slot | `a66c11a` | 2025.2 | +1.514 / +0.026 ns | golden vectors; slice in protection mode; WVE full day | 1,044 of 1,044 and 11,872 of 11,872 bit-exact, all actions matched, 0 gaps, 22–27 cycles |
| 10 | 2026-10-12 | `eth` (50 MHz) | `ff91b2c` | 2026.1 | +0.636 / +0.030 ns | golden vectors; slice in both modes | bit-exact; 1,044 of 1,044 in both modes, 0 gaps, 22–27 cycles |
| 11 | 2026-10-12 | `uart_itch` (50 MHz) | `ff91b2c` | 2026.1 | +1.310 / +0.015 ns | golden vectors; slice in both modes | as row 10 |
| 12 | 2026-10-13 | `uart_itch` (50 MHz) | `ff91b2c` | 2026.1 | as row 11 | buttons, switches, LEDs and VGA (`--controls`, with a monitor) | 20 of 20 steps ok ([demo checklist](#demo-checklist-buttons-switches-leds-vga)) |
| 13 | 2026-11-08 | `eth` (50 MHz) | `531526f` | 2025.2 | +1.009 / +0.032 ns | golden vectors; slice in both modes; the 46 full-day runs of row 7 | identical to row 7 on every compared field of all 46 runs |
| 14 | 2026-11-08 | `uart_itch` (50 MHz) | `531526f` | 2025.2 | +1.192 / +0.021 ns | golden vectors; slice in both modes | as row 8 |
| 15 | 2026-11-08 | `eth` (50 MHz), saving tree in the tree slot | `b3e49ce` | 2025.2 | +0.899 ns WNS | 2,955 golden vectors on every core; slice with the saving rule | 1,044 of 1,044 bit-exact, 1,044 of 1,044 actions equal to the saving rule, 0 gaps; up to 29 cycles |
| 16 | 2026-11-08 | `uart_itch` (50 MHz), saving tree | `b3e49ce` | 2025.2 | +1.328 ns WNS | as row 15 | as row 15 |

- **Cycles.** A decision takes 22 cycles after a delete, execute or cancel, 23
  after an add and 27 after a replace. Posts and moves pass the risk gate and
  take 24, 25 or 29. The 22–27 cycles are 0.44–0.54 µs at 50 MHz (0.88–1.08 µs
  at 25 MHz); 29 cycles are 0.58 µs. The distributions are in
  `docs/HARDWARE.md` "Determinism".
- **Full days.** Posting mode covers all 37 exact symbol-days: 44,211,499
  messages and 1,288,630 decisions. Protection mode covers the 8 symbol-days
  of 2025-12-12, cancelling above the fill head's 75th percentile and moving
  above its median: 151,917 keep, 69,072 cancel and 68,733 move, of which the
  gate refused 9,645, all at the position cap.
- **RKLB.** Its hash table overflows mid-day. The board sends 41,405 of 41,838
  decisions, all bit-exact, then stops deciding: it fails closed.
- **Row 9.** Cancel and move at 25 in INT8 units; the slice gave 597 cancels
  and 447 keeps.
- **Rows 15–16**
  ([pre-registration](../../docs/preregistrations/T71-saving-tree-on-the-board.md)).
  Slice actions: 700 post, 344 skip. The gate's rate limit refused 14 posts in
  the RTL simulation and none on the board (`docs/HARDWARE.md` "Saving tree in
  hardware" has the likely cause).
- **Resources.** The `c742fd2` builds use 43,941 LUTs (`eth`) and 43,322 LUTs
  (`uart_itch`), 70 BRAM tiles and 91 DSPs each. Each build's directory under
  `results/` holds its `manifest.json` and the host transcripts.

## What the board does not prove

- **The itch-v1 models are research models**, trained on one week of sample
  data, not a market policy. The `model` design still carries the synthetic
  smoke bundle.
- **No live orders.** Decisions and risk checks are computed on replayed
  ITCH. Nothing is sent to a venue, and fills come only from the replay
  simulator.
- **Timing comes from Vivado's routed reports.** Cycle counts come from the
  on-board counters, from the last ITCH byte to the verdict. They exclude the
  PHY, RMII, the UDP stack or UART, and the wire. Neither is an end-to-end
  (tick-to-trade) latency measurement.
- **Timing closure is not evidence that the board works**; only a board run
  is, and only for the commit, Vivado version and bitstream in its row.
- **One symbol and one candidate per session.** The book overflows on large
  symbols (see [HARDWARE.md](../../docs/HARDWARE.md)); on-chip claims are
  limited to symbol-days the capacity model reports as exact.

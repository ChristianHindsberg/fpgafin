"""Record the board's VGA dashboard during an ITCH replay, in RTL simulation.

Usage (from the repository root; tens of minutes of iverilog)::

    python -m src.commands.board_video_sim \\
        --itch data/itch/derived/2025-12-12/QBTS.npz --minutes 15 \\
        --output-dir results/board-video-sim/qbts-2025-12-12

The replay is the one ``board_slice_sim`` (and ``boards/nexys_a7/check_eth_model.py
--itch``) sends: the setup, configure and ITCH payloads, one byte every 4 cycles of
the 50 MHz system clock (the 100 Mb/s wire rate). The testbench wires
``itch_system_core`` to ``vga_dashboard`` exactly as ``uart_itch_top.sv`` does (switches
0, no clear) and records every 640x480 frame the dashboard draws, from the first frame
after reset until one frame after the last payload. Each recorded frame is one real
60 Hz frame of the simulated VGA output, so the frames cover the replay in board time.

Writes ``frames/frame_NNNN.png``, ``frames.csv`` (per frame: index, start cycle, ITCH
decisions so far), ``dashboard.gif`` and, when ffmpeg is installed, ``dashboard.mp4``
(both slowed by ``--slowdown``), plus ``run_info.json``. This is RTL simulation, not
board evidence.
"""

import argparse
import csv
import shutil
import subprocess
from pathlib import Path

import numpy as np

from ..hardware import eth_protocol as eth
from ..hardware.iverilog import sim_directory, simulate
from ..hardware.system_sim import (
    BOARD,
    CORES,
    ITCH_KINDS,
    SOURCES,
    slice_payloads,
    slice_reference,
)
from ._run_info import command_line, file_sha256, read_json, write_json, write_run_info

WIDTH, HEIGHT = 640, 480

TESTBENCH = """
module tb;
  logic clk = 0, rst = 1;
  logic payload_valid = 0, payload_first = 0, payload_last = 0;
  logic [7:0] payload_data = 0;
  logic tx_start, walking = 0;
  logic [6:0] tx_length, tx_index = 0, walk_length = 0;
  logic [7:0] tx_byte;
  logic killed, itch_fault, itch_killed, record_valid;
  logic [31:0] decisions, itch_decisions, record_latency;
  logic [159:0] record_features;
  logic signed [7:0] record_fill, record_markout;
  logic [1:0] record_model;
  logic [3:0] r, g, b;
  logic hs, vs, pe, done = 0;
  logic [9:0] ph, pv;
  longint cycle = 0;
  integer handle, out, code, flags, data, wait_cycles, frames = 0, after = -1;
  itch_system_core core (
      .clk, .rst, .payload_valid, .payload_data, .payload_first, .payload_last,
      .tx_start, .tx_length, .tx_index, .tx_byte, .tx_busy(walking), .kill_button(1'b0),
      .arm_button(1'b0), .model_override_enable(1'b0), .model_override(2'b00), .killed,
      .decisions, .itch_decisions, .itch_fault, .itch_killed, .record_valid,
      .record_features, .record_fill, .record_markout, .record_latency, .record_model);
  vga_dashboard #(.PIXEL_DIVIDE(2)) dashboard (
      .clk, .rst, .clear(1'b0), .record_valid, .record_features, .record_fill,
      .record_markout, .record_latency, .record_model, .switches(3'b000),
      .killed(itch_killed), .book_ok(!itch_fault), .vga_r(r), .vga_g(g), .vga_b(b),
      .vga_hs(hs), .vga_vs(vs));
  always #10 clk = ~clk;
  always @(posedge clk) cycle <= cycle + 1;
  // Replies are drained as eth_core_bridge drains them, then dropped.
  always @(posedge clk) begin
    if (rst) walking <= 1'b0;
    else if (!walking) begin
      if (tx_start) begin
        walking <= 1'b1;
        walk_length <= tx_length;
        tx_index <= '0;
      end
    end else begin
      if (tx_index + 7'd1 == walk_length) walking <= 1'b0;
      tx_index <= tx_index + 7'd1;
    end
  end
  // The VGA capture: the dashboard's delayed position and its outputs, one pixel per
  // pixel enable, visible area only. A frame starts at position (0, 0).
  always @(negedge clk) begin
    pe = dashboard.pixel_enable1;
    ph = dashboard.h1;
    pv = dashboard.v1;
  end
  always @(posedge clk) begin
    #1;
    if (!rst && pe) begin
      if (ph == 0 && pv == 0) begin
        if (done && after < 0) after = frames + 1;
        if (after >= 0 && frames >= after) begin
          $fclose(out);
          $display("DONE frames=%0d decisions=%0d itch_fault=%0d itch_killed=%0d",
                   frames, itch_decisions, itch_fault, itch_killed);
          $finish;
        end
        $fwrite(out, "F %0d %0d %0d\\n", frames, cycle, itch_decisions);
        frames = frames + 1;
      end
      if (frames > 0 && ph < 640 && pv < 480) begin
        $fwrite(out, "%h%h%h", r, g, b);
        if (ph == 639) $fwrite(out, "\\n");
      end
    end
  end
  initial begin
    out = $fopen("frames.txt", "w");
    handle = $fopen("stimulus.txt", "r");
    repeat (4) @(posedge clk);
    rst = 0;
    repeat (4) @(posedge clk);
    while (!$feof(handle)) begin
      code = $fscanf(handle, "%h %h %h\\n", flags, data, wait_cycles);
      if (code == 3) begin
        @(negedge clk);
        payload_valid = 1;
        payload_first = flags[0];
        payload_last = flags[1];
        payload_data = data[7:0];
        @(negedge clk);
        payload_valid = 0;
        repeat (wait_cycles) @(negedge clk);
      end
    end
    done = 1;
  end
endmodule
"""


def stimulus(payloads, *, byte_cycles=4, gap_cycles=64, first_gap_cycles=10000):
    """The run_system stimulus lines: flags, byte and idle cycles after it."""
    lines = []
    for number, payload in enumerate(payloads):
        for index, byte in enumerate(payload):
            flags = (index == 0) | ((index == len(payload) - 1) << 1)
            wait = byte_cycles - 1
            if index == len(payload) - 1:
                wait += first_gap_cycles if number == 0 else gap_cycles
            lines.append(f"{flags:x} {byte:02x} {wait:x}")
    return lines


HEX = np.full(256, 255, np.uint8)
HEX[np.frombuffer(b"0123456789abcdef", np.uint8)] = np.arange(16, dtype=np.uint8)


def parse_frames(path):
    """Yield ``(index, cycle, decisions, rgb uint8 array HxWx3)`` for each whole frame.

    Each frame is a header ``F <index> <cycle> <decisions>`` and 480 rows of 640 pixels,
    three hex digits (4-bit R, G, B) per pixel; a digit d becomes the 8-bit value 17 d.
    A frame cut short (or holding x/z) ends the iteration.
    """
    with open(path, encoding="ascii") as handle:
        header = handle.readline()
        while header.startswith("F "):
            _, index, cycle, decisions = header.split()
            rows = [handle.readline().strip() for _ in range(HEIGHT)]
            if any(len(row) != WIDTH * 3 for row in rows):
                return
            digits = HEX[np.frombuffer("".join(rows).encode("ascii"), np.uint8)]
            if (digits == 255).any():
                return
            image = (digits.reshape(HEIGHT, WIDTH, 3) * 17).astype(np.uint8)
            yield int(index), int(cycle), int(decisions), image
            header = handle.readline()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", type=Path,
                        default=Path("rtl/generated/fpgafin_itch_models.json"),
                        help="fpgafin_itch_models.json next to the three cores")
    parser.add_argument("--artifacts", type=Path, default=Path("results/itch-models"))
    parser.add_argument("--itch", type=Path, required=True, help="extracted <symbol>.npz")
    parser.add_argument("--minutes", type=float, default=15.0)
    parser.add_argument("--candidate", type=int, default=0)
    parser.add_argument("--window", type=int, default=4)
    parser.add_argument("--slowdown", type=float, default=20.0,
                        help="video plays this many times slower than the 60 Hz board time")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    from PIL import Image

    models = read_json(args.models)
    policy = read_json(args.artifacts / "policy.json")
    tree = read_json(args.artifacts / "tree-int8.json")
    if models.get("tree_role", "posting") != "posting" or \
            models["tree_artifact_sha256"] != tree["artifact_sha256"]:
        parser.error(f"{args.models} does not hold the posting tree in {args.artifacts}")
    rule = {"threshold": int(policy["thresholds"]["tree_int8"]),
            "rebate_q": int(policy["integer_rebate_q"]["tree_int8"])}
    reference = slice_reference(args.itch, policy, tree, candidate=args.candidate,
                                minutes=args.minutes, ladder_base=0)
    setup, configure, messages = slice_payloads(reference, policy, rule)
    kinds = np.isin(reference["events"]["kind"], ITCH_KINDS)
    decision_messages = (np.cumsum(kinds) - 1)[reference["replay"].decision_index].tolist()
    datagrams = eth.itch_datagrams(messages, decision_messages=decision_messages,
                                   max_decisions=args.window)
    cores = {name: args.models.parent / f"fpgafin_itch_{name}.sv" for name in CORES}
    lines = stimulus([setup, configure] + datagrams)

    out = args.output_dir
    (out / "frames").mkdir(parents=True, exist_ok=True)
    with sim_directory() as directory:
        root = Path(directory)
        (root / "stimulus.txt").write_text("\n".join(lines) + "\n")
        (root / "tb.sv").write_text(TESTBENCH)
        files = [str(path) for path in SOURCES] + [str(BOARD / "vga_dashboard.sv")]
        files += [str(Path(cores[name]).resolve()) for name in CORES] + ["tb.sv"]
        result = simulate(root, files)
        summary = [line for line in result.stdout.splitlines() if line.startswith("DONE")]
        if not summary:
            raise SystemExit(f"simulation did not finish:\n{result.stdout}{result.stderr}")
        table = []
        for index, cycle, decisions, image in parse_frames(root / "frames.txt"):
            Image.fromarray(image).save(out / "frames" / f"frame_{index:04d}.png")
            table.append({"frame": index, "start_cycle": cycle, "itch_decisions": decisions,
                          "board_time_ms": round(cycle * 20e-6, 3)})
    with open(out / "frames.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(table[0]))
        writer.writeheader()
        writer.writerows(table)

    frame_ms = 1000 / 60 * args.slowdown
    images = [Image.open(out / "frames" / f"frame_{row['frame']:04d}.png") for row in table]
    images[0].save(out / "dashboard.gif", save_all=True, append_images=images[1:],
                   duration=round(frame_ms), loop=0)
    if shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate",
                        f"{60 / args.slowdown:g}", "-i", str(out / "frames" / "frame_%04d.png"),
                        "-vf", "scale=1280:960:flags=neighbor", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", str(out / "dashboard.mp4")], check=True)

    inputs = [{"path": path.as_posix(), "sha256": file_sha256(path)}
              for path in [args.models, args.itch, args.artifacts / "policy.json",
                           args.artifacts / "tree-int8.json", BOARD / "vga_dashboard.sv",
                           BOARD / "itch_system_core.sv"]]
    write_run_info(
        out, command=command_line("src.commands.board_video_sim", argv),
        name="board-video-sim", title="Board VGA dashboard during an ITCH replay (RTL simulation)",
        inputs=inputs,
        hypothesis=("The dashboard shows the replay as the board would: the latency histogram "
                    "fills in the 22-27 cycle bins, the feature bars follow each decision, and "
                    "the border stays green (book valid, gate armed)."),
        how_to_analyse={"plots": ["frames/frame_NNNN.png: one 60 Hz VGA frame each",
                                  f"dashboard.gif: all frames, {args.slowdown:g}x slower",
                                  "dashboard.mp4: the same, 2x scaled (if ffmpeg was found)"],
                        "tables": {"frames.csv": "frame start cycle and ITCH decisions so far",
                                   "summary.json": "simulator summary, frame and payload counts"},
                        "confirms_if": "the frames show the expected panels and the final "
                                       "decision count matches board_slice_sim",
                        "refutes_if": "a fault or kill border, or no decisions"},
        evidence_label="rtl-simulation",
        caveats=["RTL simulation of itch_system_core and vga_dashboard, not the board.",
                 "The transport (RMII/UDP or UART) is skipped; payload bytes enter at wire rate.",
                 "Replies are drained and dropped; check decisions with board_slice_sim."])
    write_json(out / "summary.json", {
        "frames": len(table), "simulator": summary[0], "payloads": 2 + len(datagrams),
        "messages": len(messages), "decisions_expected": len(reference["timestamps"]),
        "symbol_file": args.itch.as_posix(), "minutes_after_open": args.minutes,
        "slowdown": args.slowdown, "label": "rtl-simulation"})
    print(summary[0], f"frames={len(table)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

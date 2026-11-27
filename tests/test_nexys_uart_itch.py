import unittest
from pathlib import Path

import numpy as np

from src.data.l3_book import BookConfig, replay_book
from src.deployment.mlp import integer_student_batch
from src.deployment.tree import tree_student_batch
from src.hardware import eth_protocol as eth
from src.hardware.mlp_pipelined_rtl import render_pipelined_mlp_rtl
from src.hardware.mlp_rtl import render_int8_student_rtl
from src.hardware.tree_rtl import render_tree_rtl
from src.research.contract_itch import fit_shifts, quantize_features
from tests.artifacts import mlp_artifact, tree_artifact
from tests.itch_fixtures import synthetic_day
from tests.rtl_sim import requires_iverilog, sim_directory, simulate

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "boards" / "nexys_a7"
CLOCKS_PER_BIT = 4
SOURCES = [BOARD / name for name in (
    "uart_rx.sv", "uart_tx.sv", "uart_payload_link.sv", "eth_engine.sv",
    "itch_system_core.sv", "vga_dashboard.sv", "uart_itch_top.sv")] + [
    ROOT / "rtl" / name for name in (
        "risk_gate.sv", "itch_parser.sv", "itch_book.sv", "itch_decision_engine.sv",
        "int8_affine_layer.sv", "int8_mlp_head_3layer.sv", "int8_two_head_mlp_3layer.sv")]


def run_top(test, models, frames, gap_cycles=3000):
    """Serialize frames onto UART_TXD_IN, decode UART_RXD_OUT, return replies.

    A frame given as ``(frame, gap)`` is followed by its own idle gap.
    """
    lines = []
    for frame in frames:
        frame, gap = frame if isinstance(frame, tuple) else (frame, gap_cycles)
        lines += [f"{byte:02x}" for byte in frame]
        lines.append(f"g{gap:x}")
    with sim_directory() as directory:
        root = Path(directory)
        for name, source in models.items():
            (root / f"{name}.sv").write_text(source)
        (root / "stimulus.txt").write_text("\n".join(lines) + "\n")
        (root / "tb.sv").write_text(f"""
module tb;
  logic clk = 0, resetn = 0, txd = 1, rxd;
  logic [3:0] vga_r, vga_g, vga_b;
  logic vga_hs, vga_vs;
  logic [4:0] led;
  integer handle, out, code, value;
  reg [8*16-1:0] token;
  fpgafin_nexys_uart_itch_top #(.CLOCKS_PER_BIT({CLOCKS_PER_BIT})) dut (
      .CLK100MHZ(clk), .CPU_RESETN(resetn), .BTNC(1'b0), .BTNU(1'b0), .SW(3'b000),
      .UART_TXD_IN(txd), .UART_RXD_OUT(rxd), .VGA_R(vga_r), .VGA_G(vga_g), .VGA_B(vga_b),
      .VGA_HS(vga_hs), .VGA_VS(vga_vs), .LED(led));
  always #10 clk = ~clk;
  task automatic send(input [7:0] data);
    txd = 0; repeat ({CLOCKS_PER_BIT}) @(posedge clk);
    for (int i = 0; i < 8; i++) begin txd = data[i]; repeat ({CLOCKS_PER_BIT}) @(posedge clk); end
    txd = 1; repeat ({CLOCKS_PER_BIT}) @(posedge clk);
  endtask
  // Receiver: sample mid-bit.
  initial begin
    reg [7:0] byte_value;
    out = $fopen("received.txt", "w");
    forever begin
      @(negedge rxd);
      repeat ({CLOCKS_PER_BIT // 2}) @(posedge clk);
      for (int i = 0; i < 8; i++) begin
        repeat ({CLOCKS_PER_BIT}) @(posedge clk);
        byte_value[i] = rxd;
      end
      repeat ({CLOCKS_PER_BIT}) @(posedge clk);
      $fwrite(out, "%02x\\n", byte_value);
    end
  end
  initial begin
    repeat (5) @(posedge clk);
    resetn = 1;
    repeat (10) @(posedge clk);
    handle = $fopen("stimulus.txt", "r");
    while (!$feof(handle)) begin
      code = $fscanf(handle, "%s\\n", token);
      if (code == 1) begin
        if (token[8*16-1 -: 8] == "g" || token[7 -: 8] == 0) ;
        if ($sscanf(token, "g%h", value) == 1) repeat (value) @(posedge clk);
        else if ($sscanf(token, "%h", value) == 1) send(value[7:0]);
      end
    end
    repeat (20000) @(posedge clk);
    $fclose(out);
    $display("DONE led=%b", led);
    $finish;
  end
endmodule
""")
        files = [str(path) for path in SOURCES] + [f"{name}.sv" for name in models] + ["tb.sv"]
        result = simulate(root, files)
        test.assertIn("DONE", result.stdout, result.stdout[-2000:] + result.stderr[-2000:])
        received = bytes(int(line, 16) for line in
                         (root / "received.txt").read_text().split())
        payloads, rest = eth.uart_payloads(received)
        test.assertEqual(rest, b"")
        return payloads


class UartFramingTests(unittest.TestCase):
    def test_payloads_survive_any_read_boundary(self):
        payloads = [bytes([0x81]) + b"abc", bytes([0xA5, 0x5A, 0xA5]), bytes(range(40))]
        stream = b"".join(eth.uart_frame(payload) for payload in payloads)
        for first in range(len(stream) + 1):
            for second in range(first, len(stream) + 1, 7):
                received, buffer = [], b""
                for chunk in (stream[:first], stream[first:second], stream[second:]):
                    found, buffer = eth.uart_payloads(buffer + chunk)
                    received += found
                self.assertEqual(received, payloads, (first, second))
                self.assertEqual(buffer, b"")

    def test_corrupt_frame_is_skipped(self):
        good = eth.uart_frame(b"\x01ok")
        bad = bytearray(eth.uart_frame(b"\x01xx"))
        bad[5] ^= 0xFF
        self.assertEqual(eth.uart_payloads(bytes(bad) + good), ([b"\x01ok"], b""))


@requires_iverilog
class UartItchTopTests(unittest.TestCase):
    def test_commands_and_streamed_itch_over_uart(self):
        mlp, tree = mlp_artifact(), tree_artifact()
        models = {
            "serial": render_int8_student_rtl(mlp, "fpgafin_itch_serial"),
            "pipelined": render_pipelined_mlp_rtl(mlp, "fpgafin_itch_pipelined")[0],
            "tree": render_tree_rtl(tree, "fpgafin_itch_tree")[0],
        }
        rng = np.random.default_rng(9)
        row = rng.integers(-128, 128, 20)
        events = synthetic_day(seed=41, events=400)
        spacing = 5_000_000
        replay = replay_book(events, BookConfig(open_exclusion_ns=0, close_exclusion_ns=0,
                                                decision_spacing_ns=spacing))
        raw = replay.decision_features[:, 0]
        shifts = fit_shifts(raw)
        quantized = quantize_features(raw, shifts).astype(np.int64)
        setup = eth.itch_setup_request(
            locate=1, ladder_base=100_000 - 500 * 100, buy=True, offset=False,
            model=eth.MODEL_TREE, spacing_ns=spacing, open_exclusion_ns=0,
            last_decision_ns=(1 << 48) - 1, max_spread=20, shifts=shifts)
        config = eth.configure_request(threshold=-10**6, rebate_q=10, order_shares=100,
                                       max_order_shares=500, max_position=10**6,
                                       max_notional=10**12, reference_price=100_000,
                                       price_band=100_000, arm=True)
        stream = eth.itch_datagrams(eth.encode_events(events), limit=600)
        # Two sessions without reprogramming: the second setup must clear the
        # block-RAM order table and ladders, or stale orders corrupt the book.
        payloads = [bytes([eth.ECHO]) + b"usb",
                    *(eth.infer_request(row.tolist(), model=model, buy=True, sequence=model,
                                        timestamp=7, price=100_000) for model in range(3)),
                    setup, config, *stream, setup, config, *stream]
        # The setup reply waits for the book's 4096-cycle clear sweep; a host
        # waits for it, so the stimulus idles long enough after each setup.
        replies = run_top(self, models, [(eth.uart_frame(payload), 6000) if payload == setup
                                         else eth.uart_frame(payload) for payload in payloads])
        self.assertEqual(replies[0], bytes([0x81]) + b"usb")
        expected = {0: integer_student_batch(mlp, row[None])[0],
                    1: integer_student_batch(mlp, row[None])[0],
                    2: tree_student_batch(tree, row[None])[0]}
        for model in range(3):
            reply = eth.parse_infer_reply(replies[1 + model])
            self.assertEqual((reply["fill"], reply["markout"]), tuple(expected[model].tolist()))
        self.assertEqual(replies[4], bytes([0xB1]))
        self.assertEqual(replies[5], bytes([0xB0]))
        count = len(raw)
        self.assertEqual(replies[6 + count:8 + count], [bytes([0xB1]), bytes([0xB0])])
        heads = tree_student_batch(tree, quantized)
        for session in (replies[6:6 + count], replies[8 + count:]):
            records = [eth.parse_itch_reply(payload) for payload in session]
            self.assertEqual(len(records), count)
            for index, record in enumerate(records):
                self.assertEqual(record["features"], quantized[index].tolist())
                self.assertEqual((record["fill"], record["markout"]),
                                 tuple(heads[index].tolist()))


if __name__ == "__main__":
    unittest.main()

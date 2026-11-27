"""Shared iverilog golden-vector check for the generated itch-v1 model cores.

Not a test module itself: ``tests/test_itch_rtl_models.py`` and
``tests/test_saving_tree_rtl.py`` import it. ``run_stream`` drives one
input per cycle whenever the core is ready (every cycle for the pipelined MLP
and the tree, after each result for the serial MLP), keeps ``out_ready`` high,
and requires every output to equal the integer reference, in order, exactly
``latency`` cycles after its input was accepted. ``check_generated_dir`` runs
it on every core of a directory written by ``generate_itch_rtl``
against the golden vectors in its
``fpgafin_itch_models.json``.
"""

import json
import tempfile
from pathlib import Path

import numpy as np

from tests.rtl_sim import simulate

ROOT = Path(__file__).resolve().parents[1]
SERIAL_SOURCES = tuple(ROOT / "rtl" / name for name in (
    "int8_affine_layer.sv", "int8_mlp_head_3layer.sv", "int8_two_head_mlp_3layer.sv"))
# core file stem -> (latency key, golden output key, extra RTL sources, offset).
# run_stream counts from the edge that accepts an input to the first edge that
# samples its out_valid. The tree and pipelined latencies are register counts
# and equal that number; the serial formula (int8_student_protocol_cycles,
# input_accept_to_output_valid) counts to the edge that raises out_valid, one
# fewer, so the serial check adds one.
CORES = {
    "tree": ("tree", "golden_tree_outputs", (), 0),
    "pipelined": ("pipelined_mlp", "golden_mlp_outputs", (), 0),
    "serial": ("serial_mlp", "golden_mlp_outputs", SERIAL_SOURCES, 1),
}


def hex_row(row):
    packed = 0
    for index, value in enumerate(row):
        packed |= (int(value) & 0xFF) << (8 * index)
    return f"{packed:0{len(row) * 2}x}"


TWO_HEADS = ("fill_probability", "conditional_markout")


def run_stream(test, module_source, module_name, inputs, expected, latency, *,
               extra_sources=(), ports=TWO_HEADS):
    """Simulate ``module_name``; fail ``test`` unless every output is exact and on time.

    ``ports`` names the core's signed INT8 outputs; each row of ``expected``
    has one value per port, in that order (a single-head core: ``("saving_score",)``).
    """
    inputs = np.asarray(inputs, dtype=np.int64)
    count, width = inputs.shape
    limit = count * (int(latency) + 64) + 200
    rows = np.asarray(expected, dtype=np.int64).reshape(count, len(ports))
    bits = 8 * len(ports)
    joined = ", ".join(ports)
    shown = "/".join("%0d" for _ in ports)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "dut.sv").write_text(module_source, encoding="utf-8")
        (root / "inputs.hex").write_text("\n".join(hex_row(row) for row in inputs) + "\n")
        (root / "expected.hex").write_text("\n".join(
            "".join(f"{int(v) & 0xFF:02x}" for v in row) for row in rows) + "\n")
        (root / "tb.sv").write_text(f"""
module tb;
  logic clk = 0, rst = 1, in_valid = 0, in_ready, out_valid, out_ready = 1;
  logic [63:0] in_timestamp = 0, out_timestamp;
  logic [{width * 8 - 1}:0] in_features = 0;
  logic signed [7:0] {joined};
  logic [{width * 8 - 1}:0] inputs [0:{count - 1}];
  logic [{bits - 1}:0] expected [0:{count - 1}];
  integer accepted_at [0:{count - 1}];
  integer sent = 0, received = 0, cycle = 0;
  {module_name} dut (.*);
  always #5 clk = ~clk;
  initial begin
    $readmemh("inputs.hex", inputs);
    $readmemh("expected.hex", expected);
    repeat (3) @(posedge clk);
    rst <= 0;
  end
  // Every edge: record an accepted input, present the next one (held until
  // accepted), and check an output against its input's acceptance edge.
  always @(posedge clk) begin
    if (in_valid && in_ready) begin
      accepted_at[sent] = cycle;
      sent = sent + 1;
    end
    if (!rst && sent < {count}) begin
      in_valid <= 1; in_features <= inputs[sent]; in_timestamp <= sent;
    end else in_valid <= 0;
    if (out_valid && out_ready) begin
      if ({{{joined}}} !== expected[received]
          || out_timestamp !== received)
        $fatal(1, "row %0d: got {shown} want %h", received, {joined},
               expected[received]);
      if (received >= sent || cycle - accepted_at[received] != {int(latency)})
        $fatal(1, "row %0d: latency %0d, want {int(latency)}", received,
               cycle - accepted_at[received]);
      received = received + 1;
      if (received == {count}) begin
        $display("PASS rows=%0d latency={int(latency)}", received);
        $finish;
      end
    end
    cycle = cycle + 1;
    if (cycle > {limit}) $fatal(1, "timeout after %0d outputs", received);
  end
endmodule
""", encoding="utf-8")
        sources = [str(path) for path in extra_sources] + ["dut.sv", "tb.sv"]
        result = simulate(root, sources)
        test.assertIn("PASS", result.stdout, result.stdout + result.stderr)
        test.assertIn(f"latency={int(latency)}", result.stdout)


def check_generated_dir(test, directory, cores=None):
    """Check every ``fpgafin_itch_<core>.sv`` in ``directory`` (or ``cores``) against
    the golden inputs and outputs of its ``fpgafin_itch_models.json``; returns the
    cores checked."""
    directory = Path(directory)
    description = json.loads((directory / "fpgafin_itch_models.json").read_text(
        encoding="utf-8"))
    inputs = np.asarray(description["golden_inputs"], dtype=np.int64)
    present = [core for core in CORES if (directory / f"fpgafin_itch_{core}.sv").exists()]
    checked = []
    for core in cores or present:
        latency_key, output_key, extra, offset = CORES[core]
        with test.subTest(directory=directory.name, core=core):
            run_stream(test, (directory / f"fpgafin_itch_{core}.sv").read_text(encoding="utf-8"),
                       f"fpgafin_itch_{core}", inputs, description[output_key],
                       description["latency_cycles"][latency_key] + offset,
                       extra_sources=extra)
        checked.append(core)
    return checked

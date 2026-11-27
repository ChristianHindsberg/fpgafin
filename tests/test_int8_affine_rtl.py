import tempfile
import unittest
from pathlib import Path

from src.deployment.mlp import int8_layer_golden_vectors
from tests.rtl_sim import requires_iverilog, simulate

ROOT = Path(__file__).resolve().parents[1]


def _packed(values, bits):
    packed = 0
    mask = (1 << bits) - 1
    for index, value in enumerate(values):
        packed |= (int(value) & mask) << (index * bits)
    return packed


def _affine_literal(width, value):
    digits = (width + 3) // 4
    return f"{width}'h{value:0{digits}x}"


def _affine_testbench(artifact):
    vectors = artifact["vectors"]
    lines = [
        "module generated_int8_affine_tb;",
        "  logic clk = 0, rst = 1;",
        "  always #5 clk = ~clk;",
        f"  logic [{len(vectors) - 1}:0] done = '0;",
    ]
    for index, vector in enumerate(vectors):
        layer = vector["layer"]
        inputs = int(layer["input_width"])
        outputs = int(layer["output_width"])
        flat_weights = [weight for row in layer["weights"] for weight in row]
        weights = _affine_literal(inputs * outputs * 8, _packed(flat_weights, 8))
        biases = _affine_literal(outputs * 64, _packed(layer["bias"], 64))
        features = _affine_literal(inputs * 8, _packed(vector["input"], 8))
        expected = _affine_literal(outputs * 8, _packed(vector["expected"], 8))
        relu = "1'b1" if layer["activation"] == "relu" else "1'b0"
        lines.extend([
            f"  logic in_valid_{index} = 0, in_ready_{index};",
            f"  logic out_valid_{index}, out_ready_{index} = 1;",
            f"  logic [{inputs * 8 - 1}:0] in_features_{index} = '0;",
            f"  logic [{outputs * 8 - 1}:0] out_features_{index};",
            f"  logic [63:0] out_timestamp_{index};",
            "  int8_affine_layer #(",
            f"    .INPUTS({inputs}), .OUTPUTS({outputs}),",
            f"    .WEIGHTS_PACKED({weights}), .BIASES_PACKED({biases}),",
            f"    .REQUANT_MULTIPLIER(32'sd{layer['requant_multiplier']}),",
            f"    .REQUANT_SHIFT({layer['requant_shift']}), .RELU({relu})",
            f"  ) dut_{index} (",
            f"    .clk, .rst, .in_valid(in_valid_{index}),",
            f"    .in_ready(in_ready_{index}), .in_timestamp(64'd{index + 1}),",
            f"    .in_features(in_features_{index}), .out_valid(out_valid_{index}),",
            f"    .out_ready(out_ready_{index}), .out_timestamp(out_timestamp_{index}),",
            f"    .out_features(out_features_{index})",
            "  );",
            "  initial begin",
            "    wait (!rst);",
            "    @(negedge clk);",
            f"    if (!in_ready_{index}) $fatal(1, \"input not ready {index}\");",
            f"    in_features_{index} = {features};",
            f"    in_valid_{index} = 1;",
            "    @(negedge clk);",
            f"    in_valid_{index} = 0;",
            f"    wait (out_valid_{index}); #1;",
            f"    if (out_timestamp_{index} !== 64'd{index + 1} ||",
            f"        out_features_{index} !== {expected})",
            f"      $fatal(1, \"vector {vector['name']} mismatch\");",
            f"    done[{index}] = 1;",
            "  end",
        ])
        # Observe the internal affine accumulator at each requantization
        # boundary. It is not duplicated in the production output interface.
        lines.extend(["  initial begin", "    wait (!rst);"])
        for column, accumulator in enumerate(vector["expected_accumulators"]):
            expected_acc = _affine_literal(64, int(accumulator) & ((1 << 64) - 1))
            lines.extend([
                f"    wait (dut_{index}.state == 2'd2); #1;",
                f"    if (dut_{index}.accumulator !== {expected_acc})",
                f"      $fatal(1, \"vector {vector['name']} accumulator {column}\");",
                f"    wait (dut_{index}.state != 2'd2);",
            ])
        lines.append("  end")
    lines.extend([
        "  initial begin",
        "    repeat (2) @(posedge clk);",
        "    @(negedge clk); rst = 0;",
        "    wait (&done);",
        "    $display(\"GENERATED_INT8_AFFINE_PASS\");",
        "    $finish;",
        "  end",
        "  initial begin",
        "    repeat (1000) @(posedge clk);",
        "    $fatal(1, \"generated vector timeout\");",
        "  end",
        "endmodule",
    ])
    return "\n".join(lines) + "\n"


class Int8AffineRtlTests(unittest.TestCase):
    @requires_iverilog
    def test_python_golden_vectors_match_rtl(self):
        artifact = int8_layer_golden_vectors()
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            testbench = directory / "generated_int8_affine_tb.sv"
            testbench.write_text(_affine_testbench(artifact), encoding="utf-8")
            result = simulate(directory, [ROOT / "rtl" / "int8_affine_layer.sv", testbench],
                              top="generated_int8_affine_tb", wall=True, check=True)
        self.assertIn("GENERATED_INT8_AFFINE_PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()

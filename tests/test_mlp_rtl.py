import copy
import json
import tempfile
import unittest
from pathlib import Path

from src.deployment.mlp import integer_student_reference
from src.hardware.mlp_rtl import (
    int8_student_golden_vectors,
    int8_student_protocol_cycles,
    render_int8_student_rtl,
)
from tests.rtl_sim import requires_iverilog, simulate

ROOT = Path(__file__).resolve().parents[1]


def _layer(inputs, outputs, weights, biases, *, relu, multiplier=1, shift=0):
    return {"input_width": inputs, "output_width": outputs,
            "weights": weights, "bias": biases,
            "input_scale": 1.0, "output_scale": 1.0,
            "requant_multiplier": multiplier, "requant_shift": shift,
            "activation": "relu" if relu else "identity"}


def _artifact():
    artifact = {
        "schema_version": "fpgafin-int8-mlp-v1",
        "feature_names": ["x0", "x1"],
        "heads": {
            "fill_probability": {"kind": "mlp", "output_scale": 1.0, "layers": [
                _layer(2, 2, [[2, -1], [1, 3]], [0, 1], relu=True),
                _layer(2, 2, [[1, 2], [-2, 1]], [1, 0], relu=True),
                _layer(2, 1, [[2], [1]], [-1], relu=False),
            ]},
            "conditional_markout_bps": {"kind": "mlp", "output_scale": 1.0, "layers": [
                _layer(2, 2, [[-1, 2], [2, 1]], [0, -1], relu=True),
                _layer(2, 2, [[3, -1], [1, 2]], [0, 2], relu=True),
                _layer(2, 1, [[-1], [2]], [3], relu=False),
            ]},
        },
    }
    from hashlib import sha256
    artifact["artifact_sha256"] = sha256(json.dumps(
        artifact, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return artifact


def _mlp_literal(values):
    packed = sum((int(value) & 0xff) << (8 * index)
                 for index, value in enumerate(values))
    return f"{len(values) * 8}'h{packed:0{len(values) * 2}x}"


def _mlp_testbench(vectors):
    def signed_literal(value):
        return f"-8'sd{-value}" if value < 0 else f"8'sd{value}"

    sends = []
    for index, values in enumerate(vectors):
        expected = integer_student_reference(_artifact(), values)
        fill = expected["fill_probability"]["quantized"][0]
        mark = expected["conditional_markout_bps"]["quantized"][0]
        sends.extend([
            "    while (!in_ready) @(negedge clk);",
            f"    in_features = {_mlp_literal(values)}; "
            f"in_timestamp = 64'd{index + 10}; in_valid = 1;",
            "    @(negedge clk); in_valid = 0;",
            "    while (!out_valid) @(negedge clk);",
            f"    if (fill_probability !== {signed_literal(fill)} "
            f"|| conditional_markout !== {signed_literal(mark)} "
            f"|| out_timestamp !== 64'd{index + 10})",
            f"      $fatal(1, \"vector {index} mismatch fill=%0d mark=%0d\", "
            "fill_probability, conditional_markout);",
            "    if (" + ("1" if index == 0 else "0") + ") begin",
            "      out_ready = 0; repeat (3) begin @(negedge clk); "
            "if (!out_valid) $fatal(1, \"stall dropped output\"); end",
            "      out_ready = 1;",
            "    end",
            "    @(negedge clk);",
        ])
    return "\n".join([
        "module generated_student_tb;",
        "  logic clk=0, rst=1, in_valid=0, in_ready, out_valid, out_ready=1;",
        "  logic [63:0] in_timestamp=0, out_timestamp;",
        "  logic signed [15:0] in_features=0;",
        "  logic signed [7:0] fill_probability, conditional_markout;",
        "  always #5 clk=~clk;",
        "  generated_student dut(.*);",
        "  initial begin",
        "    repeat (2) @(posedge clk); @(negedge clk); rst=0;",
        *sends,
        "    while (!in_ready) @(negedge clk); in_valid=1; in_timestamp=99;",
        "    @(negedge clk); in_valid=0; repeat (2) @(posedge clk); rst=1;",
            "    @(posedge clk); #1; "
        "if (out_valid || out_timestamp != 0) $fatal(1, \"reset did not flush\");",
        "    $display(\"INT8_TWO_HEAD_PASS\"); $finish;",
        "  end",
        "  initial begin repeat (2000) @(posedge clk); $fatal(1, \"timeout\"); end",
        "endmodule",
        "",
    ])


def _provisional_testbench(payload):
    width = len(payload["vectors"][0]["input"])

    def signed_literal(value):
        return f"-8'sd{-value}" if value < 0 else f"8'sd{value}"

    sends = []
    for index, vector in enumerate(payload["vectors"]):
        fill = vector["expected"]["fill_probability"]
        mark = vector["expected"]["conditional_markout_bps"]
        sends.extend([
            "    while (!in_ready) @(negedge clk);",
            f"    in_features={_mlp_literal(vector['input'])}; "
            f"in_timestamp=64'd{vector['timestamp']}; in_valid=1;",
            "    @(negedge clk); in_valid=0;",
            "    while (!out_valid) @(negedge clk);",
            f"    if (fill_probability !== {signed_literal(fill)} "
            f"|| conditional_markout !== {signed_literal(mark)} "
            f"|| out_timestamp !== 64'd{vector['timestamp']})",
            f"      $fatal(1, \"provisional vector {index} mismatch\");",
            "    @(negedge clk);",
        ])
    return "\n".join([
        "module provisional_student_tb;",
        "  logic clk=0, rst=1, in_valid=0, in_ready, out_valid, out_ready=1;",
        "  logic [63:0] in_timestamp=0, out_timestamp;",
        f"  logic signed [{width * 8 - 1}:0] in_features=0;",
        "  logic signed [7:0] fill_probability, conditional_markout;",
        "  always #5 clk=~clk;",
        "  fpgafin_provisional_student dut(.*);",
        "  initial begin",
        "    repeat (2) @(posedge clk); @(negedge clk); rst=0;",
        *sends,
        "    $display(\"PROVISIONAL_STUDENT_PASS\"); $finish;",
        "  end",
        "  initial begin repeat (20000) @(posedge clk); $fatal(1, \"timeout\"); end",
        "endmodule",
        "",
    ])


class MlpRtlTests(unittest.TestCase):
    def test_renderer_binds_hash_and_rejects_tampering(self):
        artifact = _artifact()
        rendered = render_int8_student_rtl(artifact, "generated_student")
        self.assertIn(artifact["artifact_sha256"], rendered)
        changed = copy.deepcopy(artifact)
        changed["heads"]["fill_probability"]["layers"][0]["weights"][0][0] += 1
        with self.assertRaisesRegex(ValueError, "hash"):
            render_int8_student_rtl(changed)

    def test_artifact_vectors_cover_signed_int8_edges(self):
        vectors = int8_student_golden_vectors(_artifact())
        self.assertEqual(vectors["artifact_sha256"], _artifact()["artifact_sha256"])
        inputs = {row["name"]: row["input"] for row in vectors["vectors"]}
        self.assertEqual(set(inputs["positive_extreme"]), {127})
        self.assertEqual(set(inputs["negative_extreme"]), {-128})

    def test_protocol_cycle_formula_matches_three_layer_serial_mapping(self):
        cycles = int8_student_protocol_cycles(_artifact())
        self.assertEqual(cycles["input_accept_to_output_valid"], 172)
        self.assertEqual(cycles["minimum_input_initiation_interval"], 69)

    @requires_iverilog
    def test_two_head_rtl_matches_integer_reference_with_stall_and_reset(self):
        artifact = _artifact()
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            generated = directory / "generated_student.sv"
            bench = directory / "generated_student_tb.sv"
            generated.write_text(render_int8_student_rtl(artifact, "generated_student"))
            bench.write_text(_mlp_testbench(((3, -2), (-128, 127), (0, 0))))
            result = simulate(directory, [
                ROOT / "rtl" / "int8_affine_layer.sv", ROOT / "rtl" / "int8_mlp_head_3layer.sv",
                ROOT / "rtl" / "int8_two_head_mlp_3layer.sv", generated, bench,
            ], top="generated_student_tb", wall=True, check=True)
        self.assertIn("INT8_TWO_HEAD_PASS", result.stdout)

    @requires_iverilog
    def test_frozen_provisional_weights_match_generated_edge_vectors(self):
        generated = ROOT / "rtl" / "generated" / "fpgafin_provisional_student.sv"
        vector_path = ROOT / "rtl" / "generated" / "fpgafin_provisional_student_vectors.json"
        payload = json.loads(vector_path.read_text())
        self.assertIn(payload["artifact_sha256"], generated.read_text())
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            bench = directory / "provisional_student_tb.sv"
            bench.write_text(_provisional_testbench(payload))
            result = simulate(directory, [
                ROOT / "rtl" / "int8_affine_layer.sv", ROOT / "rtl" / "int8_mlp_head_3layer.sv",
                ROOT / "rtl" / "int8_two_head_mlp_3layer.sv", generated, bench,
            ], top="provisional_student_tb", wall=True, check=True)
        self.assertIn("PROVISIONAL_STUDENT_PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()

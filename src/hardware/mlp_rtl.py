"""Render a frozen three-layer INT8 student as a synthesizable RTL wrapper."""

import re

from ..deployment.mlp import HEAD_ORDER, hash_artifact, integer_layer_reference

SHORT = {"fill_probability": "fill", "conditional_markout_bps": "mark"}


def check_module_name(module_name):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", module_name):
        raise ValueError("module_name is not a legal SystemVerilog identifier")


def _packed(values, bits):
    mask = (1 << bits) - 1
    packed = 0
    for index, value in enumerate(values):
        packed |= (int(value) & mask) << (index * bits)
    return packed


def _literal(values, bits):
    width = len(values) * bits
    digits = (width + 3) // 4
    return f"{width}'h{_packed(values, bits):0{digits}x}"


def _validate_head(head, input_width):
    if head.get("kind") != "mlp" or len(head.get("layers", ())) != 3:
        raise ValueError("RTL composition requires a three-layer MLP head")
    layers = head["layers"]
    if (layers[0]["input_width"] != input_width
            or layers[1]["input_width"] != layers[0]["output_width"]
            or layers[2]["input_width"] != layers[1]["output_width"]
            or layers[2]["output_width"] != 1):
        raise ValueError("exported head dimensions are not a continuous scalar MLP")
    if [layer["activation"] for layer in layers] != ["relu", "relu", "identity"]:
        raise ValueError("three-layer RTL requires ReLU, ReLU, identity activations")
    return tuple((layer["input_width"], layer["output_width"]) for layer in layers)


def _parameter_lines(prefix, head):
    lines = []
    for index, layer in enumerate(head["layers"]):
        weights = [value for row in layer["weights"] for value in row]
        lines.extend([
            f"    .{prefix}_L{index}_WEIGHTS({_literal(weights, 8)}),",
            f"    .{prefix}_L{index}_BIASES({_literal(layer['bias'], 64)}),"
            if index < 2 else
            f"    .{prefix}_L{index}_BIAS({_literal(layer['bias'], 64)}),",
            f"    .{prefix}_L{index}_MULTIPLIER(32'sd{layer['requant_multiplier']}),",
            f"    .{prefix}_L{index}_SHIFT({layer['requant_shift']}),",
        ])
    return lines


def _shared_topology(artifact):
    """Return ``(input_width, topology)`` after checking both heads agree."""
    input_width = len(artifact.get("feature_names", ()))
    if input_width <= 0 or set(artifact.get("heads", {})) != set(HEAD_ORDER):
        raise ValueError("artifact must contain features and exactly two named heads")
    topologies = [_validate_head(artifact["heads"][name], input_width)
                  for name in HEAD_ORDER]
    if topologies[0] != topologies[1]:
        raise ValueError("both heads must share one three-layer topology")
    return input_width, topologies[0]


def int8_student_protocol_cycles(artifact):
    """Return unstalled latency and initiation interval for the serial RTL."""
    _, topology = _shared_topology(artifact)
    layer_cycles = [outputs * (inputs + 32) for inputs, outputs in topology]
    return {
        "input_accept_to_output_valid": sum(layer_cycles) + len(topology) - 1,
        "minimum_input_initiation_interval": layer_cycles[0] + 1,
        "assumptions": ("no downstream stalls; each output uses ordered serial MACs, "
                        "31 shift-add multiplier cycles, and one requantization cycle"),
    }


def render_int8_student_rtl(artifact, module_name="fpgafin_provisional_student"):
    """Return an artifact-bound module around the generic two-head core."""
    check_module_name(module_name)
    if artifact.get("schema_version") != "fpgafin-int8-mlp-v1":
        raise ValueError("unsupported INT8 student artifact schema")
    artifact_hash = artifact.get("artifact_sha256")
    if artifact_hash != hash_artifact(artifact):
        raise ValueError("INT8 student artifact hash does not match its contents")
    input_width, topology = _shared_topology(artifact)
    fill = artifact["heads"]["fill_probability"]
    mark = artifact["heads"]["conditional_markout_bps"]
    protocol_cycles = int8_student_protocol_cycles(artifact)
    hidden_1 = topology[0][1]
    hidden_2 = topology[1][1]
    parameters = _parameter_lines("FILL", fill) + _parameter_lines("MARK", mark)
    parameters[-1] = parameters[-1].removesuffix(",")
    lines = [
        f"// Generated from fpgafin-int8-mlp-v1 artifact {artifact_hash}",
        "// Provisional until full-corpus selection and physical synthesis.",
        ("// Unstalled protocol cycles: input accept to output valid "
         f"{protocol_cycles['input_accept_to_output_valid']}; minimum initiation "
         f"interval {protocol_cycles['minimum_input_initiation_interval']}."),
        f"module {module_name} (",
        "    input logic clk, input logic rst,",
        "    input logic in_valid, output logic in_ready,",
        "    input logic [63:0] in_timestamp,",
        f"    input logic signed [{input_width * 8 - 1}:0] in_features,",
        "    output logic out_valid, input logic out_ready,",
        "    output logic [63:0] out_timestamp,",
        "    output logic signed [7:0] fill_probability,",
        "    output logic signed [7:0] conditional_markout",
        ");",
        "  int8_two_head_mlp_3layer #(",
        f"    .INPUTS({input_width}), .HIDDEN_1({hidden_1}), .HIDDEN_2({hidden_2}),",
        *parameters,
        "  ) core (.*);",
        "endmodule",
        "",
    ]
    return "\n".join(lines)


def int8_student_golden_vectors(artifact):
    """Build deterministic edge vectors for an artifact's exact frozen weights."""
    # Rendering performs the full schema, topology, and artifact-hash checks.
    render_int8_student_rtl(artifact)
    width = len(artifact["feature_names"])
    inputs = (
        ("zero", [0] * width),
        ("positive_extreme", [127] * width),
        ("negative_extreme", [-128] * width),
        ("alternating_extremes", [127 if index % 2 == 0 else -128
                                  for index in range(width)]),
        ("signed_ramp", [((index * 37) % 256) - 128
                         for index in range(width)]),
    )
    vectors = []
    for number, (name, values) in enumerate(inputs, start=1):
        expected = {}
        for head_name in HEAD_ORDER:
            current = tuple(values)
            for layer in artifact["heads"][head_name]["layers"]:
                current = integer_layer_reference(layer, current)
            expected[head_name] = current[0]
        vectors.append({"name": name, "timestamp": number,
                        "input": values, "expected": expected})
    return {
        "schema_version": "fpgafin-int8-student-vectors-v1",
        "artifact_sha256": artifact["artifact_sha256"],
        "status": "provisional_until_full_corpus_model_selection",
        "packing": "feature zero occupies the least-significant byte",
        "protocol_cycles": int8_student_protocol_cycles(artifact),
        "vectors": vectors,
    }

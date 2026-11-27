"""Render an `fpgafin-int8-mlp-v1` student as a fully parallel, pipelined RTL core.

Every neuron of every layer is computed in parallel with constant weights,
so there is no weight memory and the core accepts one input per cycle. Each
layer takes four registered stages:

1. partial sums ``sum(x_i * w_i)`` over groups of at most ``GROUP_TERMS``
   inputs, in the narrowest signed width that holds the worst case
   ``|bias| + sum(|w_i|) * 128`` (every partial is bounded by it too);
2. ``acc = bias + sum(partials)``;
3. ``product = acc * multiplier`` (constant, signed-32);
4. ties-away rounding shift, optional ReLU, and INT8 saturation.

Splitting the sum over two stages keeps each stage's adder tree short enough
for a 50 MHz clock; the integer result is the same exact sum.

Because the generator proves that no partial sum can reach the signed-64
limits, the reference's stepwise saturating accumulator never saturates and
the narrow datapath is bit-exact with ``integer_layer_reference``; artifacts
that could saturate are rejected. Latency is ``4 * layers`` cycles.
"""

from ..deployment.bundle import HEAD_ORDER, validate_source_artifact
from .mlp_rtl import SHORT, check_module_name

STAGES_PER_LAYER = 4
GROUP_TERMS = 5


def _signed(value, bits):
    return f"-{bits}'sd{-value}" if value < 0 else f"{bits}'sd{value}"


def accumulator_bits(layer):
    """Signed width that holds every partial sum of every neuron, or None."""
    widest = 0
    for column in range(layer["output_width"]):
        bound = abs(int(layer["bias"][column])) + sum(
            abs(int(layer["weights"][row][column])) for row in range(layer["input_width"])
        ) * 128
        widest = max(widest, bound)
    if widest >= (1 << 62):
        return None
    return widest.bit_length() + 1


def latency_cycles(artifact):
    layers = len(artifact["heads"][HEAD_ORDER[0]]["layers"])
    return STAGES_PER_LAYER * layers


def _layer_lines(prefix, index, layer, source):
    width = accumulator_bits(layer)
    if width is None:
        raise ValueError(f"{prefix} layer {index} could saturate the signed-64 accumulator")
    outputs = layer["output_width"]
    groups = -(-layer["input_width"] // GROUP_TERMS)
    product = width + 32
    multiplier = int(layer["requant_multiplier"])
    shift = int(layer["requant_shift"])
    name = f"{prefix}_l{index}"
    lines = [
        f"  // {name}: {layer['input_width']} -> {outputs}, accumulator {width} bits, "
        f"multiplier {multiplier}, shift {shift}, {layer['activation']}",
        f"  logic signed [{width - 1}:0] {name}_part [0:{outputs - 1}][0:{groups - 1}];",
        f"  logic signed [{width - 1}:0] {name}_acc [0:{outputs - 1}];",
        f"  logic signed [{product - 1}:0] {name}_prod [0:{outputs - 1}];",
        f"  logic signed [7:0] {name}_out [0:{outputs - 1}];",
        "  always_ff @(posedge clk) begin",
    ]
    for column in range(outputs):
        for group in range(groups):
            terms = []
            for row in range(group * GROUP_TERMS,
                             min((group + 1) * GROUP_TERMS, layer["input_width"])):
                weight = int(layer["weights"][row][column])
                if weight:
                    terms.append(f"{width}'({source(row)}) * {_signed(weight, width)}")
            lines.append(f"    {name}_part[{column}][{group}] <= "
                         + ("\n        + ".join(terms) if terms else f"{width}'sd0") + ";")
    lines.append("  end")
    lines.append("  always_ff @(posedge clk) begin")
    for column in range(outputs):
        terms = [_signed(int(layer["bias"][column]), width)]
        terms += [f"{name}_part[{column}][{group}]" for group in range(groups)]
        lines.append(f"    {name}_acc[{column}] <= " + " + ".join(terms) + ";")
    lines.append("  end")
    lines.append("  always_ff @(posedge clk) begin")
    for column in range(outputs):
        lines.append(f"    {name}_prod[{column}] <= {product}'({name}_acc[{column}]) "
                     f"* {product}'sd{multiplier};")
    lines.append("  end")
    relu = layer["activation"] == "relu"
    lines += [
        f"  function automatic logic signed [7:0] {name}_requantize"
        f"(input logic signed [{product - 1}:0] value);",
        f"    logic [{product - 1}:0] magnitude;",
        f"    logic [{product - 1}:0] rounded;",
        "    begin",
        f"      magnitude = value[{product - 1}] ? {product}'(-value) : {product}'(value);",
        (f"      rounded = (magnitude + ({product}'d1 << {shift - 1})) >> {shift};"
         if shift else "      rounded = magnitude;"),
        f"      if (value[{product - 1}]) begin",
        (f"        {name}_requantize = 8'sd0;" if relu else
         f"        if (rounded > {product}'d128) {name}_requantize = -8'sd128;\n"
         f"        else {name}_requantize = 8'(-rounded);"),
        "      end else begin",
        f"        if (rounded > {product}'d127) {name}_requantize = 8'sd127;",
        f"        else {name}_requantize = 8'(rounded);",
        "      end",
        "    end",
        "  endfunction",
        "  always_ff @(posedge clk) begin",
    ]
    for column in range(outputs):
        lines.append(f"    {name}_out[{column}] <= {name}_requantize({name}_prod[{column}]);")
    lines.append("  end")
    return lines, name


def render_pipelined_mlp_rtl(artifact, module_name="fpgafin_mlp_pipelined"):
    check_module_name(module_name)
    width, topology = validate_source_artifact(artifact)
    latency = latency_cycles(artifact)
    lines = [
        f"// Generated from {artifact['schema_version']} artifact "
        f"{artifact['artifact_sha256']}",
        "// Do not edit; regenerate with python -m src.commands.generate_itch_rtl.",
        f"// Topology {list(topology)} per head; fixed latency {latency} cycles, "
        "one input per cycle.",
        f"module {module_name} (",
        "    input  logic clk,",
        "    input  logic rst,",
        "    input  logic in_valid,",
        "    output logic in_ready,",
        "    input  logic [63:0] in_timestamp,",
        f"    input  logic [{width * 8 - 1}:0] in_features,",
        "    output logic out_valid,",
        "    output logic [63:0] out_timestamp,",
        "    output logic signed [7:0] fill_probability,",
        "    output logic signed [7:0] conditional_markout",
        ");",
        "  assign in_ready = 1'b1;",
        f"  logic signed [7:0] x [0:{width - 1}];",
        f"  always_comb for (int i = 0; i < {width}; i++) x[i] = in_features[i*8 +: 8];",
    ]
    finals = {}
    for head in HEAD_ORDER:
        prefix = SHORT[head]
        source = lambda row: f"x[{row}]"  # noqa: E731
        for index, layer in enumerate(artifact["heads"][head]["layers"]):
            layer_lines, name = _layer_lines(prefix, index, layer, source)
            lines += layer_lines
            source = (lambda layer_name: lambda row: f"{layer_name}_out[{row}]")(name)
        finals[head] = f"{name}_out[0]"
    lines += [
        f"  logic [{latency - 1}:0] valid_pipe;",
        f"  logic [63:0] ts_pipe [0:{latency - 1}];",
        "  always_ff @(posedge clk) begin",
        "    if (rst) valid_pipe <= '0;",
        f"    else valid_pipe <= {{valid_pipe[{latency - 2}:0], in_valid}};",
        "    ts_pipe[0] <= in_timestamp;",
        f"    for (int i = 1; i < {latency}; i++) ts_pipe[i] <= ts_pipe[i - 1];",
        "  end",
        f"  assign out_valid = valid_pipe[{latency - 1}];",
        f"  assign out_timestamp = ts_pipe[{latency - 1}];",
        f"  assign fill_probability = {finals['fill_probability']};",
        f"  assign conditional_markout = {finals['conditional_markout_bps']};",
        "endmodule",
        "",
    ]
    return "\n".join(lines), {"latency_cycles": latency, "initiation_interval": 1,
                              "topology": list(topology),
                              "accumulator_bits": {
                                  head: [accumulator_bits(layer) for layer in
                                         artifact["heads"][head]["layers"]]
                                  for head in HEAD_ORDER}}

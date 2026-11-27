"""Render an `fpgafin-int8-tree-v1` artifact as a fixed-latency RTL pipeline.

Every tree becomes a constant comparator/multiplexer tree ("weights in
logic"): there is no weight memory and no multiplier. The pipeline is

1. register each tree's selected leaf (comparisons of INT8 features against
   constant thresholds);
2. register each head's sum of leaves plus bias;
3. register the rounding shift and INT8 saturation.

Latency is three cycles from ``in_valid`` to ``out_valid`` and a new input is
accepted every cycle. Arithmetic matches ``src.deployment.tree`` exactly:
leaves are integers whose total is bounded below ``2**31`` by validation.

``render_tree_rtl`` renders the two deployment heads (``fill_probability`` and
``conditional_markout``). ``render_single_head_tree_rtl`` renders one head with
the same pipeline and one output port, for research heads outside the bundle
such as the must-complete saving tree (T69).
"""

from ..deployment.tree import HEAD_ORDER, SOURCE_SCHEMA, validate_tree_artifact
from .mlp_rtl import SHORT, check_module_name

LATENCY_CYCLES = 3


def _feature(index):
    return f"$signed({{in_features[{index * 8 + 7}], in_features[{index * 8 + 7}:{index * 8}]}})"


def _threshold(value):
    return f"-9'sd{-value}" if value < 0 else f"9'sd{value}"


def _leaf(value):
    return f"-32'sd{-value}" if value < 0 else f"32'sd{value}"


def _expression(nodes, index=0, depth=1):
    node = nodes[index]
    if "leaf" in node:
        return _leaf(node["leaf"])
    pad = "  " * depth
    return (f"(({_feature(node['feature'])} <= {_threshold(node['threshold'])})\n"
            f"{pad}  ? {_expression(nodes, node['left'], depth + 1)}\n"
            f"{pad}  : {_expression(nodes, node['right'], depth + 1)})")


def _render(module_name, width, comment, heads, outputs):
    """The pipeline for ``heads`` (``(short, head)`` pairs); ``outputs`` is ``(port, short)``."""
    lines = [
        *comment,
        f"// Fixed latency {LATENCY_CYCLES} cycles, one input per cycle.",
        f"module {module_name} (",
        "    input  logic clk,",
        "    input  logic rst,",
        "    input  logic in_valid,",
        "    output logic in_ready,",
        "    input  logic [63:0] in_timestamp,",
        f"    input  logic [{width * 8 - 1}:0] in_features,",
        "    output logic out_valid,",
        "    output logic [63:0] out_timestamp,",
        *[f"    output logic signed [7:0] {port}" + ("," if n < len(outputs) - 1 else "")
          for n, (port, _) in enumerate(outputs)],
        ");",
        "  assign in_ready = 1'b1;",
        f"  logic [{LATENCY_CYCLES - 1}:0] valid_pipe;",
        f"  logic [63:0] ts_pipe [0:{LATENCY_CYCLES - 1}];",
    ]
    for short, head in heads:
        count = len(head["trees"])
        lines.append(f"  logic signed [31:0] {short}_leaf [0:{count - 1}];")
        lines.append(f"  logic signed [31:0] {short}_sum;")
        lines.append(f"  logic signed [7:0] {short}_out;")
    lines.append("  always_ff @(posedge clk) begin")
    for short, head in heads:
        for number, tree in enumerate(head["trees"]):
            lines.append(f"    {short}_leaf[{number}] <= {_expression(tree['nodes'], 0, 3)};")
    lines.append("  end")
    for short, head in heads:
        terms = " + ".join([_leaf(int(head["bias"]))]
                           + [f"{short}_leaf[{n}]" for n in range(len(head["trees"]))])
        shift = int(head["output_shift"])
        lines.extend([
            f"  always_ff @(posedge clk) {short}_sum <= {terms};",
            f"  function automatic logic signed [7:0] {short}_requantize"
            f"(input logic signed [31:0] value);",
            "    logic [31:0] magnitude;",
            "    logic [31:0] rounded;",
            "    logic signed [32:0] signed_value;",
            "    begin",
            "      magnitude = value[31] ? 32'(-value) : 32'(value);",
            (f"      rounded = (magnitude + 32'd{1 << (shift - 1)}) >> {shift};"
             if shift else "      rounded = magnitude;"),
            "      signed_value = value[31] ? -$signed({1'b0, rounded})",
            "                               : $signed({1'b0, rounded});",
            f"      if (signed_value > 33'sd127) {short}_requantize = 8'sd127;",
            f"      else if (signed_value < -33'sd128) {short}_requantize = -8'sd128;",
            f"      else {short}_requantize = signed_value[7:0];",
            "    end",
            "  endfunction",
            f"  always_ff @(posedge clk) {short}_out <= {short}_requantize({short}_sum);",
        ])
    lines.extend([
        "  always_ff @(posedge clk) begin",
        "    if (rst) valid_pipe <= '0;",
        f"    else valid_pipe <= {{valid_pipe[{LATENCY_CYCLES - 2}:0], in_valid}};",
        "    ts_pipe[0] <= in_timestamp;",
        *[f"    ts_pipe[{n}] <= ts_pipe[{n - 1}];" for n in range(1, LATENCY_CYCLES)],
        "  end",
        f"  assign out_valid = valid_pipe[{LATENCY_CYCLES - 1}];",
        f"  assign out_timestamp = ts_pipe[{LATENCY_CYCLES - 1}];",
        *[f"  assign {port} = {short}_out;" for port, short in outputs],
        "endmodule",
        "",
    ])
    return "\n".join(lines)


def render_tree_rtl(artifact, module_name="fpgafin_tree_student"):
    check_module_name(module_name)
    summary = validate_tree_artifact(artifact)
    comment = [
        f"// Generated from {artifact['schema_version']} artifact "
        f"{artifact['artifact_sha256']}",
        f"// Status: {artifact.get('status')}. Do not edit; regenerate with "
        "python -m src.commands.generate_itch_rtl.",
    ]
    heads = [(SHORT[name], artifact["heads"][name]) for name in HEAD_ORDER]
    outputs = [("fill_probability", "fill"), ("conditional_markout", "mark")]
    source = _render(module_name, len(artifact["feature_names"]), comment, heads, outputs)
    return source, {"latency_cycles": LATENCY_CYCLES, "initiation_interval": 1,
                    "structure": summary}


def render_single_head_tree_rtl(head, feature_names, module_name, *, output_port, comment):
    """One integer tree head as a core with one signed INT8 output ``output_port``.

    The head is validated with the tree contract's bounds (in both slots of a
    two-head artifact, as ``research.must_complete_saving`` checks it).
    ``comment`` is a list of header lines, written after ``// ``. Returns
    ``(source, info)`` like :func:`render_tree_rtl`; ``info["structure"]`` is
    the head's trees, depth and accumulator bound.
    """
    check_module_name(module_name)
    check_module_name(output_port)
    wrapped = {"schema_version": SOURCE_SCHEMA, "feature_names": list(feature_names),
               "heads": {name: head for name in HEAD_ORDER}}
    summary = validate_tree_artifact(wrapped, check_hash=False)[HEAD_ORDER[0]]
    source = _render(module_name, len(feature_names), [f"// {line}" for line in comment],
                     [("head", head)], [(output_port, "head")])
    return source, {"latency_cycles": LATENCY_CYCLES, "initiation_interval": 1,
                    "structure": summary}

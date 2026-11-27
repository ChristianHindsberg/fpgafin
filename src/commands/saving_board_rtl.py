"""Model cores for the board with the saving tree in the tree slot (T71).

Usage (from the repository root)::

    python -m src.commands.saving_board_rtl results/itch-models/mlp-int8.json \\
        results/t69-saving-tree-rtl/saving-tree-int8.json \\
        --output-dir results/t71-saving-board-rtl
    GENERATED_DIR=results/t71-saving-board-rtl boards/nexys_a7/build.sh eth \\
        results/nexys-a7-eth-saving

The output directory is a ``GENERATED_DIR`` for ``boards/nexys_a7/build.sh``
(``eth`` or ``uart_itch``), like ``generate_itch_rtl --tree-artifact``:

* ``fpgafin_itch_serial.sv`` and ``fpgafin_itch_pipelined.sv``: the MLP
  cores, rendered exactly as ``generate_itch_rtl`` renders them;
* ``fpgafin_itch_tree.sv``: the T69 single-head saving core, module
  ``fpgafin_itch_saving_core`` (``saving_tree_rtl``'s rendering under another
  module name), and a port adapter ``fpgafin_itch_tree`` with the posting
  tree's ports: ``fill_probability = saving_score`` and
  ``conditional_markout = 0``. With ``rebate_q = 1`` and ``threshold = 0``
  the engine's posting rule ``fill * (rebate_q - markout) > threshold`` is
  then ``saving_score > 0`` (post), else skip (take now); the engine is
  unchanged;
* ``fpgafin_itch_models.json``: ``tree_role`` ``saving``, the saving file's
  SHA-256, the engine configuration of the rule, and ``saving_tree_rtl``'s
  golden inputs with the MLP heads and the tree slot's heads
  ``[saving_score, 0]`` (``boards/nexys_a7/check_eth_model.py --saving``).

Research only: ``rtl/generated``, the bundles and the default board build do
not change.
"""

import argparse
import json
from pathlib import Path

import numpy as np

from ..deployment.mlp import integer_student_batch
from ..hardware.mlp_pipelined_rtl import render_pipelined_mlp_rtl
from ..hardware.mlp_rtl import int8_student_protocol_cycles, render_int8_student_rtl
from ..hardware.tree_rtl import render_single_head_tree_rtl
from ..research.must_complete_saving import SCHEMA as SAVING_SCHEMA
from ._run_info import file_sha256, read_json
from .saving_tree_rtl import (
    COMMITTED_DIR,
    OUTPUT_PORT,
    bundle_artifact,
    golden_cases,
    saving_reference,
)

CORE_MODULE = "fpgafin_itch_saving_core"
# The engine configuration under which its posting rule is the saving rule.
ENGINE_RULE = {"threshold": 0, "rebate_q": 1}


def adapter_rtl(width):
    """``fpgafin_itch_tree`` with the posting tree's ports around the saving core."""
    return "\n".join([
        "// Port adapter (T71): the saving core in the board's tree slot.",
        "// fill_probability = saving_score, conditional_markout = 0, so the engine's",
        "// posting rule with rebate_q = 1 and threshold = 0 posts iff saving_score > 0.",
        "module fpgafin_itch_tree (",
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
        f"  {CORE_MODULE} core (",
        "      .clk, .rst, .in_valid, .in_ready, .in_timestamp, .in_features, .out_valid,",
        f"      .out_timestamp, .{OUTPUT_PORT}(fill_probability));",
        "  assign conditional_markout = 8'sd0;",
        "endmodule",
        "",
    ])


def render_saving_slot(artifact, source_sha256):
    """The saving core and its adapter (one file); returns ``(source, info)``."""
    names = list(artifact["feature_names"])
    core, info = render_single_head_tree_rtl(
        artifact["head"], names, CORE_MODULE, output_port=OUTPUT_PORT,
        comment=[f"Generated from {SAVING_SCHEMA} tree, file SHA-256 {source_sha256}",
                 "Must-complete saving research core in the board's tree slot (T71); not "
                 "part of the deployment bundle.",
                 "Do not edit; regenerate with python -m src.commands.saving_board_rtl."])
    return core + "\n" + adapter_rtl(len(names)), info


def generate(mlp_artifact, saving_artifact, output_dir, *, source_sha256, source=None):
    """Write the three cores and their description; returns the description."""
    if saving_artifact.get("schema") != SAVING_SCHEMA:
        raise ValueError(f"expected a {SAVING_SCHEMA} artifact")
    output = Path(output_dir)
    if output.resolve() == COMMITTED_DIR.resolve():
        raise ValueError("the saving cores are research cores and are never written to "
                         "rtl/generated; choose a results/ directory")
    names = list(mlp_artifact["feature_names"])
    if list(saving_artifact["feature_names"]) != names:
        raise ValueError("the saving tree's feature order differs from the MLP's")
    serial = render_int8_student_rtl(mlp_artifact, "fpgafin_itch_serial")
    pipelined, pipelined_info = render_pipelined_mlp_rtl(mlp_artifact, "fpgafin_itch_pipelined")
    tree, tree_info = render_saving_slot(saving_artifact, source_sha256)
    cases = golden_cases(saving_artifact["head"], len(names))
    inputs = np.asarray([row for _, row in cases], dtype=np.int64)
    saving = saving_reference(saving_artifact, inputs)
    output.mkdir(parents=True, exist_ok=True)
    for name, text in (("serial", serial), ("pipelined", pipelined), ("tree", tree)):
        (output / f"fpgafin_itch_{name}.sv").write_text(text, encoding="utf-8", newline="\n")
    description = {
        "schema": "fpgafin-itch-models-v1",
        "feature_names": names,
        "mlp_artifact_sha256": mlp_artifact["artifact_sha256"],
        "tree_artifact_sha256": bundle_artifact(saving_artifact)["artifact_sha256"],
        "tree_role": "saving",
        "tree_artifact_status": "saving_research_model_port_adapter",
        "tree_artifact_source": source,
        "saving_artifact_sha256": source_sha256,
        "tree_slot": {"fill_probability": OUTPUT_PORT, "conditional_markout": 0,
                      "core_module": CORE_MODULE},
        "rule": "post iff saving_score > 0, else skip (take now)",
        "engine_rule": dict(ENGINE_RULE),
        "latency_cycles": {
            "serial_mlp": int8_student_protocol_cycles(mlp_artifact)[
                "input_accept_to_output_valid"],
            "pipelined_mlp": pipelined_info["latency_cycles"],
            "tree": tree_info["latency_cycles"],
        },
        "pipelined_accumulator_bits": pipelined_info["accumulator_bits"],
        "tree_structure": tree_info["structure"],
        "golden_case_names": [name for name, _ in cases],
        "golden_inputs": inputs.tolist(),
        "golden_mlp_outputs": integer_student_batch(mlp_artifact, inputs).tolist(),
        "golden_tree_outputs": [[int(value), 0] for value in saving.tolist()],
        "golden_saving_outputs": saving.tolist(),
    }
    (output / "fpgafin_itch_models.json").write_text(json.dumps(description, indent=1) + "\n",
                                                     encoding="utf-8", newline="\n")
    return description


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mlp_artifact", type=Path, help="mlp-int8.json (the board's MLP)")
    parser.add_argument("saving_artifact", type=Path, help="saving-tree-int8.json (one head)")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        description = generate(read_json(args.mlp_artifact), read_json(args.saving_artifact),
                               args.output_dir, source_sha256=file_sha256(args.saving_artifact),
                               source=args.saving_artifact.as_posix())
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps({"cases": len(description["golden_inputs"]),
                      "latency_cycles": description["latency_cycles"]}))


if __name__ == "__main__":
    main()

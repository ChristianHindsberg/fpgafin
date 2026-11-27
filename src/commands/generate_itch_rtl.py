"""Generate the three `itch-v1` model cores from exported INT8 artifacts.

Usage::

    python -m src.commands.generate_itch_rtl results/itch-models/mlp-int8.json \
        results/itch-models/tree-int8.json --output-dir rtl/generated

Writes ``fpgafin_itch_serial.sv`` (ordered serial MACs, the existing
``int8_two_head_mlp_3layer`` core), ``fpgafin_itch_pipelined.sv`` (fully
parallel pipelined MLP), ``fpgafin_itch_tree.sv`` (weights-in-logic trees),
and ``fpgafin_itch_models.json`` with latencies, artifact hashes, and shared
golden vectors computed by the exact integer references.

Another tree in the tree slot (for example the quote-protection model)::

    python -m src.commands.generate_itch_rtl results/itch-models/mlp-int8.json \
        --tree-artifact results/itch-protection/protection-tree-int8.json \
        --output-dir results/itch-protection-rtl

The tree must use the MLP's feature order. ``fpgafin_itch_models.json`` then
also records ``tree_role`` (``protection`` by default), the tree artifact's
status and path, and ``golden_tree_outputs`` holds that tree's golden heads.
Such a directory is never ``rtl/generated``, whose tree slot is the posting
model; the board build takes it through ``GENERATED_DIR``
(``boards/nexys_a7/build.sh``). Without ``--tree-artifact`` the output is
unchanged (no ``tree_role`` key: the posting tree).
"""

import argparse
import json
from pathlib import Path

import numpy as np

from ..deployment.bundle import default_golden_inputs
from ..deployment.mlp import integer_student_batch
from ..deployment.tree import tree_student_batch
from ..hardware.mlp_pipelined_rtl import render_pipelined_mlp_rtl
from ..hardware.mlp_rtl import int8_student_protocol_cycles, render_int8_student_rtl
from ..hardware.tree_rtl import render_tree_rtl
from ._run_info import read_json

COMMITTED_DIR = Path(__file__).resolve().parents[2] / "rtl" / "generated"
TREE_ROLES = ("posting", "protection")


def generate(mlp_artifact, tree_artifact, output_dir, *, tree_role=None, tree_source=None):
    """Write the three cores and their description; returns the description.

    ``tree_role`` None is the posting tree of ``rtl/generated`` (the original
    output, byte for byte). An explicit role is recorded in the description,
    needs the MLP's feature order, and may not target ``rtl/generated``.
    """
    output = Path(output_dir)
    if tree_role is not None:
        if tree_role not in TREE_ROLES:
            raise ValueError(f"tree_role must be one of {TREE_ROLES}, got {tree_role!r}")
        if output.resolve() == COMMITTED_DIR.resolve():
            raise ValueError("a tree with an explicit role is never written to rtl/generated "
                             "(its tree slot is the posting model); choose a results/ dir")
        if list(tree_artifact["feature_names"]) != list(mlp_artifact["feature_names"]):
            raise ValueError("the tree's feature order differs from the MLP's")
    output.mkdir(parents=True, exist_ok=True)
    serial = render_int8_student_rtl(mlp_artifact, "fpgafin_itch_serial")
    pipelined, pipelined_info = render_pipelined_mlp_rtl(mlp_artifact,
                                                         "fpgafin_itch_pipelined")
    tree, tree_info = render_tree_rtl(tree_artifact, "fpgafin_itch_tree")
    # LF on every platform, so the files are byte-identical to the committed ones.
    for name, text in (("serial", serial), ("pipelined", pipelined), ("tree", tree)):
        (output / f"fpgafin_itch_{name}.sv").write_text(text, encoding="utf-8", newline="\n")
    width = len(mlp_artifact["feature_names"])
    inputs = np.asarray([row for _, row in default_golden_inputs(width)], dtype=np.int64)
    description = {
        "schema": "fpgafin-itch-models-v1",
        "feature_names": mlp_artifact["feature_names"],
        "mlp_artifact_sha256": mlp_artifact["artifact_sha256"],
        "tree_artifact_sha256": tree_artifact["artifact_sha256"],
    }
    if tree_role is not None:
        description.update({"tree_role": tree_role,
                            "tree_artifact_status": tree_artifact.get("status"),
                            "tree_artifact_source": tree_source})
    description.update({
        "latency_cycles": {
            "serial_mlp": int8_student_protocol_cycles(mlp_artifact)[
                "input_accept_to_output_valid"],
            "pipelined_mlp": pipelined_info["latency_cycles"],
            "tree": tree_info["latency_cycles"],
        },
        "pipelined_accumulator_bits": pipelined_info["accumulator_bits"],
        "tree_structure": tree_info["structure"],
        "golden_inputs": inputs.tolist(),
        "golden_mlp_outputs": integer_student_batch(mlp_artifact, inputs).tolist(),
        "golden_tree_outputs": tree_student_batch(tree_artifact, inputs).tolist(),
    })
    (output / "fpgafin_itch_models.json").write_text(json.dumps(description, indent=1) + "\n",
                                                     encoding="utf-8", newline="\n")
    return description


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mlp_artifact", type=Path)
    parser.add_argument("tree_artifact", type=Path, nargs="?",
                        help="posting tree (omit when --tree-artifact is given)")
    parser.add_argument("--tree-artifact", dest="role_tree", type=Path, metavar="PATH",
                        help="put this tree in the tree slot and record --tree-role")
    parser.add_argument("--tree-role", choices=TREE_ROLES, default="protection",
                        help="role recorded with --tree-artifact (default: protection)")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if (args.tree_artifact is None) == (args.role_tree is None):
        parser.error("give the tree either as the second argument or with --tree-artifact")
    tree_path = args.role_tree or args.tree_artifact
    mlp = read_json(args.mlp_artifact)
    tree = read_json(tree_path)
    try:
        if args.role_tree is None:
            description = generate(mlp, tree, args.output_dir)
        else:
            description = generate(mlp, tree, args.output_dir, tree_role=args.tree_role,
                                   tree_source=tree_path.as_posix())
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(description["latency_cycles"]))


if __name__ == "__main__":
    main()

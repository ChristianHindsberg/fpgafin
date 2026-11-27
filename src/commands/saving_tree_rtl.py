"""Generate the must-complete saving tree as an RTL research core (T69).

Usage (from the repository root)::

    models=results/t65-saving-fidelity/models
    python -m src.commands.saving_tree_rtl \\
        $models/f2f4__contract/saving-tree-int8.json --output-dir results/t69-saving-tree-rtl

The input is a single-head ``itch-must-complete-saving-v1`` tree
(``research.must_complete_saving.distill_saving_tree``). The output directory
gets:

* ``fpgafin_itch_tree.sv``: module ``fpgafin_itch_tree`` with one output,
  ``saving_score`` (``hardware.tree_rtl.render_single_head_tree_rtl``; three
  cycles, one input per cycle). The module name lets the existing
  out-of-context flow build it:
  ``GENERATED_DIR=<dir> boards/nexys_a7/build.sh ooc-tree [out_dir] [period]``.
  Its ports differ from the posting tree's, so it is never a drop-in for
  ``rtl/generated`` and is never written there.
* ``fpgafin_itch_models.json``: ``tree_role`` ``saving``, the source file's
  SHA-256, the structure, the latency, and the golden inputs with their
  expected ``saving_score`` (``golden_saving_outputs``).
* ``bundle-tree/``: an ``fpgafin-tree-bundle-v1`` holding the head in both
  slots (the ``two_slot_artifact`` form the saving module validates with), with the
  same golden inputs, so the C++ tree oracle (``cpp/apps/model_benchmark``)
  replays them; both of its outputs are the saving score.
* ``saving-tree-int8.json`` (a byte copy of the input) and ``run_info.json``.

Golden inputs: the bundle's default extremes, a split-edge row at
``threshold`` and at ``threshold + 1`` (clipped to INT8) for every internal
node, and seeded random rows. The expected outputs are ``saving_tree_score``,
the reference T65 and T66 scored with, and every row is cross-checked against
the scalar ``deployment.tree.tree_head_reference``.

Research only: nothing here changes ``rtl/generated``, the committed bundles
or the ``itch-v1`` contract.
"""

import argparse
import shutil
from pathlib import Path

import numpy as np

from ..deployment.bundle import default_golden_inputs
from ..deployment.mlp import INT8_MAX, INT8_MIN, hash_artifact
from ..deployment.tree import export_tree_bundle, tree_head_reference
from ..hardware.tree_rtl import render_single_head_tree_rtl
from ..research.must_complete_saving import SCHEMA as SAVING_SCHEMA
from ..research.must_complete_saving import saving_tree_score, two_slot_artifact
from ._run_info import command_line, file_sha256, git_state, read_json, write_json, write_run_info

SCHEMA = "fpgafin-itch-saving-core-v1"
MODULE = "fpgafin_itch_tree"
OUTPUT_PORT = "saving_score"
COMMITTED_DIR = Path(__file__).resolve().parents[2] / "rtl" / "generated"
DEFAULT_SEED = 20261026
DEFAULT_RANDOM_ROWS = 2000


def split_edge_rows(head, width, rng):
    """For every internal node, a random row with the split feature at ``threshold``
    and one at ``threshold + 1``, both clipped to INT8 (named ``edge_t<tree>_n<node>_*``)."""
    cases = []
    for number, tree in enumerate(head["trees"]):
        for index, node in enumerate(tree["nodes"]):
            if "leaf" in node:
                continue
            base = rng.integers(INT8_MIN, INT8_MAX + 1, width)
            for label, value in (("at", node["threshold"]), ("above", node["threshold"] + 1)):
                row = base.copy()
                row[node["feature"]] = min(INT8_MAX, max(INT8_MIN, int(value)))
                cases.append((f"edge_t{number}_n{index}_{label}", tuple(int(v) for v in row)))
    return cases


def golden_cases(head, width, *, seed=DEFAULT_SEED, random_rows=DEFAULT_RANDOM_ROWS):
    """Named golden inputs: defaults, split edges, then random rows; first copy of a row kept."""
    rng = np.random.default_rng(seed)
    cases = list(default_golden_inputs(width)) + split_edge_rows(head, width, rng)
    cases += [(f"random_{n}", tuple(int(v) for v in row)) for n, row in
              enumerate(rng.integers(INT8_MIN, INT8_MAX + 1, (random_rows, width)))]
    seen, unique = set(), []
    for name, row in cases:
        if row not in seen:
            seen.add(row)
            unique.append((name, row))
    return unique


def saving_reference(artifact, inputs):
    """``saving_tree_score`` on ``inputs``, checked row by row against the scalar reference."""
    batch = saving_tree_score(artifact, inputs)
    scalar = [tree_head_reference(artifact["head"], row)[0] for row in inputs.tolist()]
    if batch.tolist() != scalar:
        raise AssertionError("the batch and scalar integer references disagree")
    return batch


def bundle_artifact(artifact):
    """The head in both slots of a hashed ``fpgafin-int8-tree-v1`` artifact."""
    wrapped = two_slot_artifact(artifact)
    wrapped.update({"status": "saving_research_model_both_slots",
                    "input": artifact["input"],
                    "comparison": "left_when_feature_le_threshold",
                    "rounding": "nearest_ties_away_from_zero"})
    wrapped["artifact_sha256"] = hash_artifact(wrapped)
    return wrapped


def generate(artifact, output_dir, *, source_sha256, source=None, seed=DEFAULT_SEED,
             random_rows=DEFAULT_RANDOM_ROWS, provenance=None):
    """Write the core, its description and the two-slot bundle; returns the description."""
    if artifact.get("schema") != SAVING_SCHEMA:
        raise ValueError(f"expected a {SAVING_SCHEMA} artifact")
    output = Path(output_dir)
    if output.resolve() == COMMITTED_DIR.resolve():
        raise ValueError("the saving core is a research core and is never written to "
                         "rtl/generated; choose a results/ directory")
    if (output / "bundle-tree").exists():
        raise ValueError(f"{output / 'bundle-tree'} exists (bundles are immutable); "
                         "use a new output directory")
    head, names = artifact["head"], list(artifact["feature_names"])
    rtl, info = render_single_head_tree_rtl(
        head, names, MODULE, output_port=OUTPUT_PORT,
        comment=[f"Generated from {SAVING_SCHEMA} tree, file SHA-256 {source_sha256}",
                 "Must-complete saving research core (T69); not part of the deployment "
                 "bundle.",
                 "Do not edit; regenerate with python -m src.commands.saving_tree_rtl."])
    cases = golden_cases(head, len(names), seed=seed, random_rows=random_rows)
    inputs = np.asarray([row for _, row in cases], dtype=np.int64)
    expected = saving_reference(artifact, inputs)
    output.mkdir(parents=True, exist_ok=True)
    (output / f"{MODULE}.sv").write_text(rtl, encoding="utf-8", newline="\n")
    wrapped = bundle_artifact(artifact)
    description = {
        "schema": SCHEMA, "tree_role": "saving", "feature_names": names,
        "saving_artifact_sha256": source_sha256, "saving_artifact_source": source,
        "mlp_artifact_sha256": None, "tree_artifact_sha256": wrapped["artifact_sha256"],
        "output_port": OUTPUT_PORT, "output": artifact.get("output"),
        "rule": "post iff saving_score > 0 (the zero rule of T62/T65/T66)",
        "latency_cycles": {"tree": info["latency_cycles"]},
        "initiation_interval": info["initiation_interval"],
        "tree_structure": info["structure"],
        "golden_seed": seed, "golden_case_names": [name for name, _ in cases],
        "golden_inputs": inputs.tolist(), "golden_saving_outputs": expected.tolist(),
    }
    write_json(output / "fpgafin_itch_models.json", description)
    export_tree_bundle(wrapped, output / "bundle-tree", provenance=provenance or {
        "model_version": "t65-f2f4-contract-saving-tree", "candidate_id": "saving",
        "feature_schema_version": "itch-v1", "dataset_version": "nasdaq-itch-2025-12-08..10",
        "git_commit": "see run_info.json", "git_dirty": False},
        golden_inputs=inputs.tolist())
    return description


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("artifact", type=Path, help="saving-tree-int8.json (single head)")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--random-rows", type=int, default=DEFAULT_RANDOM_ROWS)
    args = parser.parse_args(argv)
    artifact = read_json(args.artifact)
    digest = file_sha256(args.artifact)
    commit, dirty = git_state()
    try:
        description = generate(artifact, args.output_dir, source_sha256=digest,
                               source=args.artifact.as_posix(), seed=args.seed,
                               random_rows=args.random_rows,
                               provenance={"model_version": "t65-f2f4-contract-saving-tree",
                                           "candidate_id": "saving",
                                           "feature_schema_version": "itch-v1",
                                           "dataset_version": "nasdaq-itch-2025-12-08..10",
                                           "git_commit": commit or "unknown",
                                           "git_dirty": bool(dirty)})
    except ValueError as error:
        parser.error(str(error))
    shutil.copyfile(args.artifact, args.output_dir / "saving-tree-int8.json")
    write_run_info(
        args.output_dir, command=command_line("src.commands.saving_tree_rtl", argv),
        name="t69-saving-tree-rtl", title="Saving tree as an RTL research core",
        inputs=[{"path": args.artifact.as_posix(), "sha256": digest}],
        hypothesis=("T69 (docs/preregistrations/T69-saving-tree-rtl.md): the frozen T65 "
                    "f2f4__contract saving INT8 tree, rendered as a weights-in-logic core, "
                    "reproduces the Python integer reference bit-exactly on every golden "
                    "vector, 3 cycles per input, one input per cycle."),
        how_to_analyse={
            "tables": {"fpgafin_itch_models.json": "golden inputs and expected saving_score; "
                                                   "structure and latency",
                       "bundle-tree/": "two-slot tree bundle for the C++ oracle"},
            "confirms_if": "iverilog and the C++ oracle reproduce every golden output",
            "refutes_if": "any golden output differs"},
        evidence_label="research-rtl-core",
        caveats=["A research core outside the deployment bundle and rtl/generated.",
                 "Simulation and out-of-context builds are not board evidence; cycle counts "
                 "are not latency measurements."])
    print({"cases": len(description["golden_inputs"]),
           "latency_cycles": description["latency_cycles"],
           "structure": description["tree_structure"]})


if __name__ == "__main__":
    main()

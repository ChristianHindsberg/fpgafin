"""Simulate one board ITCH replay through `itch_system_core` before a build (T71).

Usage (from the repository root; minutes of iverilog)::

    python -m src.commands.board_slice_sim \\
        --models results/t71-saving-board-rtl/fpgafin_itch_models.json \\
        --saving results/t69-saving-tree-rtl/saving-tree-int8.json \\
        --itch data/itch/derived/2025-12-12/QBTS.npz --minutes 15 \\
        --output-dir results/t71-saving-board-rtl/slice-sim-qbts

The cores are the three ``fpgafin_itch_*.sv`` next to ``--models`` (a
``GENERATED_DIR``). The command builds exactly the payloads that
``boards/nexys_a7/check_eth_model.py --itch`` sends to the board (the same
setup, configure and ITCH datagrams), runs them through
``hardware.system_sim.run_system``, and compares every decision with the same
Python chain: timestamp, INT8 features, the tree slot's heads, and, with
``--saving``, the action against the saving rule (post iff
``saving_tree_score > 0``). Without ``--saving`` the tree slot holds the
posting tree (``--artifacts``/``tree-int8.json``) under its policy rule.

Writes ``slice-sim.json`` and ``run_info.json``; exits 1 on any mismatch.
These are simulation results, not board evidence; the cycle counts are the
RTL's last-byte-to-verdict counter, not latency.
"""

import argparse
import sys
from pathlib import Path

import numpy as np

from ..hardware import eth_protocol as eth
from ..hardware.system_sim import (
    CORES,
    ITCH_KINDS,
    compare_decisions,
    run_system,
    slice_payloads,
    slice_reference,
)
from ._run_info import command_line, file_sha256, read_json, write_json, write_run_info
from .saving_board_rtl import ENGINE_RULE


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", type=Path, required=True,
                        help="fpgafin_itch_models.json in the cores' directory")
    parser.add_argument("--artifacts", type=Path, default=Path("results/itch-models"),
                        help="policy.json (feature shifts) and the posting tree")
    parser.add_argument("--saving", type=Path, help="saving-tree-int8.json in the tree slot")
    parser.add_argument("--itch", type=Path, required=True, help="extracted <symbol>.npz")
    parser.add_argument("--minutes", type=float, default=15.0)
    parser.add_argument("--candidate", type=int, default=0)
    parser.add_argument("--ladder-base", type=int, default=0)
    parser.add_argument("--window", type=int, default=4,
                        help="the checker's packing: at most this many decisions per datagram")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    models = read_json(args.models)
    policy = read_json(args.artifacts / "policy.json")
    if args.saving:
        if models.get("tree_role") != "saving" or \
                models["saving_artifact_sha256"] != file_sha256(args.saving):
            parser.error(f"{args.models} does not hold the saving tree {args.saving}")
        tree, rule = read_json(args.saving), dict(ENGINE_RULE)
    else:
        tree = read_json(args.artifacts / "tree-int8.json")
        if models.get("tree_role", "posting") != "posting" or \
                models["tree_artifact_sha256"] != tree["artifact_sha256"]:
            parser.error(f"{args.models} does not hold the posting tree")
        rule = {"threshold": int(policy["thresholds"]["tree_int8"]),
                "rebate_q": int(policy["integer_rebate_q"]["tree_int8"])}
    reference = slice_reference(args.itch, policy, tree, candidate=args.candidate,
                                minutes=args.minutes, ladder_base=args.ladder_base)
    setup, configure, messages = slice_payloads(reference, policy, rule)
    kinds = np.isin(reference["events"]["kind"], ITCH_KINDS)
    decision_messages = (np.cumsum(kinds) - 1)[reference["replay"].decision_index].tolist()
    datagrams = eth.itch_datagrams(messages, decision_messages=decision_messages,
                                   max_decisions=args.window)
    cores = {name: args.models.parent / f"fpgafin_itch_{name}.sv" for name in CORES}
    replies, stdout = run_system(cores, [setup, configure] + datagrams)
    engine = [reply.hex() for reply in replies if reply[0] != 0xA0]
    records = [eth.parse_itch_reply(reply) for reply in replies if reply[0] == 0xA0]
    expected_actions = ((reference["heads"][:, 0] > 0).astype(np.int64) if args.saving
                        else None)
    result = compare_decisions(reference, records, expected_actions)
    counts = sorted(record["count"] for record in records)
    result.update({
        "label": "rtl-simulation",
        "models_file": args.models.as_posix(),
        "models_file_sha256": file_sha256(args.models),
        "cores_sha256": {name: file_sha256(path) for name, path in cores.items()},
        "tree_role": models.get("tree_role", "posting"),
        "rule": {**rule, "saving": bool(args.saving)},
        "symbol_file": args.itch.as_posix(), "minutes_after_open": args.minutes,
        "candidate": args.candidate, "ladder_base": reference["ladder_base"],
        "messages": len(messages), "datagrams": len(datagrams),
        "engine_replies": engine,
        "decision_count_gaps": sorted(set(range(counts[0], counts[-1] + 1))
                                      - set(counts))[:20] if counts else [],
        "simulator_summary": stdout.strip().splitlines()[-1:],
    })
    if args.saving:
        result["expected_actions"] = {eth.ACTIONS[k]: int(v) for k, v in
                                      zip(*np.unique(expected_actions, return_counts=True))}
    failures = []
    if engine[:2] != ["b1", "b0"]:
        failures.append(f"engine replies {engine[:2]}, expected b1 (setup) and b0 (configure)")
    if result["decisions_received"] != result["decisions_expected"] or \
            result["unexpected_timestamps"] or result["decision_count_gaps"]:
        failures.append("decisions missing, unexpected or with count gaps")
    if result["decisions_bit_exact"] != result["decisions_expected"]:
        failures.append("decisions not bit-exact")
    if args.saving and result["actions_bit_exact"] != result["decisions_expected"]:
        failures.append("actions differ from the saving rule")
    result["failures"] = failures
    write_json(args.output_dir / "slice-sim.json", result)
    inputs = [{"path": path.as_posix(), "sha256": file_sha256(path)}
              for path in [args.models, args.itch, args.artifacts / "policy.json",
                           *([args.saving] if args.saving else [])]]
    write_run_info(
        args.output_dir, command=command_line("src.commands.board_slice_sim", argv),
        name="board-slice-sim", title="Board ITCH replay in RTL simulation",
        inputs=inputs,
        hypothesis=("The board's ITCH system (itch_system_core with these cores) decides "
                    "every decision of the slice bit-exactly against the Python chain"
                    + (" and the saving rule" if args.saving else "") + "."),
        how_to_analyse={"tables": {"slice-sim.json": "counts, mismatches, cycle histogram"},
                        "confirms_if": "failures is empty",
                        "refutes_if": "any decision is missing or differs"},
        evidence_label="rtl-simulation",
        caveats=["RTL simulation of the transport-independent core, not board evidence.",
                 "Cycle counts are the RTL's last-byte-to-verdict counter, not latency."])
    summary = {key: result[key] for key in ("decisions_expected", "decisions_received",
                                            "decisions_bit_exact", "actions_bit_exact",
                                            "latency_histogram", "failures")}
    print(summary)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

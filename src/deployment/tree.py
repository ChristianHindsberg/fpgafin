"""Integer tree-ensemble ("weights in logic") export, reference, and bundle.

A head is a sum of binary decision trees over the signed-INT8 feature vector:

* an internal node sends ``x`` left when ``x[feature] <= threshold``
  (an INT8 comparison; sklearn's real thresholds are floored exactly because
  inputs are integers);
* leaves and the bias are signed integers in units of ``2**-output_shift``
  output LSBs, accumulated exactly (bounds are validated so no saturation is
  possible: ``|bias| + sum(max |leaf|) < 2**31``);
* the head output is ``sat_int8(round_ties_away(sum / 2**output_shift))``.

Both heads share the INT8 input and golden vectors with the dense MLP bundle,
so the CPU, MLP, and tree implementations are checked on identical inputs.
The bundle is five files like the MLP bundle, with ``model.json`` in place of
``quantization.json``/``weights.bin``.
"""

from __future__ import annotations

import json
import os
import struct
from pathlib import Path

import numpy as np

from .bundle import (
    HEAD_ORDER,
    HEADER,
    HEADER_BYTES,
    MAGICS,
    _bundle_identity,
    _canonical_json,
    _normalize_golden_inputs,
    _pack_header,
    _sha256,
    _validate_provenance,
    default_golden_inputs,
)
from .mlp import INT8_MAX, INT8_MIN, hash_artifact

# Threshold below every INT8 value: `x <= threshold` is never true, so the split always goes right.
THRESHOLD_MIN = INT8_MIN - 1

SOURCE_SCHEMA = "fpgafin-int8-tree-v1"
BUNDLE_SCHEMA = "fpgafin-tree-bundle-v1"
FILES = frozenset({"model_manifest.json", "model.json", "golden_inputs.bin",
                   "golden_outputs.bin"})
ACCUMULATOR_LIMIT = (1 << 31) - 1
MAXIMUM_DEPTH = 8


def _round_half_away(value):
    return int(np.floor(value + 0.5)) if value >= 0 else -int(np.floor(-value + 0.5))


def _export_tree(nodes, scale):
    """Convert one sklearn HGB predictor node array to integer nodes."""
    out = []
    for node in nodes:
        if node["is_leaf"]:
            out.append({"leaf": _round_half_away(float(node["value"]) * scale)})
        else:
            if node["is_categorical"]:
                raise ValueError("categorical splits are not part of the tree contract")
            threshold = int(np.floor(float(node["num_threshold"])))
            out.append({"feature": int(node["feature_idx"]),
                        "threshold": max(THRESHOLD_MIN, min(INT8_MAX, threshold)),
                        "left": int(node["left"]), "right": int(node["right"])})
    return out


def export_tree_head(estimator, *, output_scale, output_shift=8):
    """Export a fitted single-output ``HistGradientBoostingRegressor``."""
    if not hasattr(estimator, "_predictors"):
        raise ValueError("a fitted HistGradientBoostingRegressor is required")
    if not np.isfinite(output_scale) or output_scale <= 0 or not 0 <= output_shift <= 20:
        raise ValueError("invalid output quantization")
    scale = (1 << output_shift) / output_scale
    baseline = float(np.ravel(estimator._baseline_prediction)[0])
    trees = [{"nodes": _export_tree(predictors[0].nodes, scale)}
             for predictors in estimator._predictors]
    return {"kind": "tree_ensemble", "bias": _round_half_away(baseline * scale),
            "output_shift": output_shift, "output_scale": float(output_scale),
            "trees": trees}


def export_tree_student(fill, markout, feature_names, *, fill_scale, markout_scale,
                        output_shift=8, status="provisional"):
    artifact = {
        "schema_version": SOURCE_SCHEMA,
        "status": status,
        "feature_names": list(feature_names),
        "input": "signed_int8_saturating",
        "comparison": "left_when_feature_le_threshold",
        "rounding": "nearest_ties_away_from_zero",
        "heads": {
            "fill_probability": export_tree_head(fill, output_scale=fill_scale,
                                                 output_shift=output_shift),
            "conditional_markout_bps": export_tree_head(markout, output_scale=markout_scale,
                                                        output_shift=output_shift),
        },
    }
    validate_tree_artifact(artifact, check_hash=False)
    artifact["artifact_sha256"] = hash_artifact(artifact)
    return artifact


def _tree_depth_and_bound(nodes, index=0, depth=0):
    node = nodes[index]
    if "leaf" in node:
        return depth, abs(node["leaf"])
    left = _tree_depth_and_bound(nodes, node["left"], depth + 1)
    right = _tree_depth_and_bound(nodes, node["right"], depth + 1)
    return max(left[0], right[0]), max(left[1], right[1])


def validate_tree_artifact(artifact, *, check_hash=True):
    """Fail closed on anything outside the integer tree contract."""
    if artifact.get("schema_version") != SOURCE_SCHEMA:
        raise ValueError(f"expected {SOURCE_SCHEMA}")
    if check_hash and artifact.get("artifact_sha256") != hash_artifact(artifact):
        raise ValueError("tree artifact hash is absent or incorrect")
    width = len(artifact["feature_names"])
    if set(artifact["heads"]) != set(HEAD_ORDER):
        raise ValueError("the two fixed deployment heads are required")
    summary = {}
    for name in HEAD_ORDER:
        head = artifact["heads"][name]
        if head.get("kind") != "tree_ensemble" or not head["trees"]:
            raise ValueError(f"{name} must be a nonempty tree ensemble")
        if not 0 <= head["output_shift"] <= 20:
            raise ValueError(f"{name} output shift is out of range")
        bound = abs(int(head["bias"]))
        depth = 0
        for tree in head["trees"]:
            nodes = tree["nodes"]
            for index, node in enumerate(nodes):
                if "leaf" in node:
                    if not isinstance(node["leaf"], int):
                        raise ValueError("leaves must be integers")
                    continue
                if not (0 <= node["feature"] < width
                        and THRESHOLD_MIN <= node["threshold"] <= INT8_MAX
                        and index < node["left"] < len(nodes)
                        and index < node["right"] < len(nodes)):
                    raise ValueError(f"{name} has an invalid node {index}")
            tree_depth, leaf_bound = _tree_depth_and_bound(nodes)
            depth = max(depth, tree_depth)
            bound += leaf_bound
        if depth > MAXIMUM_DEPTH or bound > ACCUMULATOR_LIMIT:
            raise ValueError(f"{name} exceeds depth or accumulator bounds")
        summary[name] = {"trees": len(head["trees"]), "depth": depth,
                         "accumulator_bound": bound}
    return summary


def tree_head_reference(head, features):
    """Exact integer evaluation of one head; returns ``(int8_output, accumulator)``."""
    accumulator = int(head["bias"])
    for tree in head["trees"]:
        nodes = tree["nodes"]
        index = 0
        while "leaf" not in nodes[index]:
            node = nodes[index]
            index = node["left"] if int(features[node["feature"]]) <= node["threshold"] \
                else node["right"]
        accumulator += nodes[index]["leaf"]
    shift = head["output_shift"]
    if shift:
        magnitude = (abs(accumulator) + (1 << (shift - 1))) >> shift
    else:
        magnitude = abs(accumulator)
    value = magnitude if accumulator >= 0 else -magnitude
    return max(INT8_MIN, min(INT8_MAX, value)), accumulator


def tree_student_reference(artifact, features):
    values = tuple(int(value) for value in features)
    if len(values) != len(artifact["feature_names"]) or any(
            not INT8_MIN <= value <= INT8_MAX for value in values):
        raise ValueError("input must be a signed-INT8 vector of the model width")
    return {name: tree_head_reference(artifact["heads"][name], values)[0]
            for name in HEAD_ORDER}


def tree_resource_estimate(artifact):
    """Architecture counts only (comparators, leaves, adders); not post-fit."""
    heads = {}
    for name in HEAD_ORDER:
        trees = artifact["heads"][name]["trees"]
        comparators = sum(sum("leaf" not in node for node in tree["nodes"])
                          for tree in trees)
        leaves = sum(sum("leaf" in node for node in tree["nodes"]) for tree in trees)
        heads[name] = {"trees": len(trees), "comparators": comparators, "leaves": leaves}
    return {"status": "analytic_only_not_post_fit", "heads": heads}


def export_tree_bundle(artifact, destination, *, provenance, golden_inputs=None):
    """Write an immutable tree bundle sharing the MLP bundle's golden format."""
    validate_tree_artifact(artifact)
    provenance_value = _validate_provenance(provenance)
    width = len(artifact["feature_names"])
    cases = _normalize_golden_inputs(golden_inputs, width)
    outputs = [tuple(tree_student_reference(artifact, row)[name] for name in HEAD_ORDER)
               for _, row in cases]
    inputs = _pack_header(MAGICS["golden_inputs.bin"], len(cases), len(cases) * width,
                          struct.pack(f"<{len(cases) * width}b",
                                      *(value for _, row in cases for value in row)))
    output_bytes = _pack_header(MAGICS["golden_outputs.bin"], len(outputs),
                                len(outputs) * 2,
                                struct.pack(f"<{len(outputs) * 2}b",
                                            *(value for row in outputs for value in row)))
    model = _canonical_json(artifact)
    files = {"model.json": model, "golden_inputs.bin": inputs,
             "golden_outputs.bin": output_bytes}
    manifest = {
        "schema_version": BUNDLE_SCHEMA,
        "binary_format": {"major": 1, "minor": 0, "byte_order": "little",
                          "header_bytes": HEADER_BYTES},
        "source_model": {"schema_version": SOURCE_SCHEMA,
                         "artifact_sha256": artifact["artifact_sha256"],
                         "status": artifact.get("status")},
        "model": {"family": "tree_ensemble", "head_order": list(HEAD_ORDER),
                  "input_shape": [width], "input_dtype": "int8",
                  "output_shape": [2], "output_dtype": "int8",
                  "structure": validate_tree_artifact(artifact)},
        "feature_contract": {"schema_version": provenance_value["feature_schema_version"],
                             "ordered_names": list(artifact["feature_names"])},
        "golden_contract": {"case_names": [name for name, _ in cases],
                            "input_layout": "row_major_signed_int8",
                            "output_layout": "row_major_signed_int8_head_order"},
        "files": {name: {"bytes": len(data), "sha256": _sha256(data)}
                  for name, data in sorted(files.items())},
        "training_provenance": provenance_value,
    }
    manifest["bundle_sha256"] = _bundle_identity(manifest, BUNDLE_SCHEMA)
    target = Path(destination)
    if target.exists():
        raise FileExistsError(f"bundle destinations are immutable: {target}")
    staging = target.with_name(f".{target.name}.tmp")
    staging.mkdir(parents=True)
    for name, data in files.items():
        (staging / name).write_bytes(data)
    (staging / "model_manifest.json").write_bytes(_canonical_json(manifest))
    load_tree_bundle(staging)
    os.rename(staging, target)
    return manifest


def _read_golden(path, magic):
    data = path.read_bytes()
    fields = HEADER.unpack_from(data)
    if fields[0] != magic or fields[3] != HEADER_BYTES or len(data) != HEADER_BYTES + fields[8]:
        raise ValueError(f"{path.name} has an invalid header")
    return fields[6], struct.unpack(f"<{fields[7]}b", data[HEADER_BYTES:])


def load_tree_bundle(directory):
    """Validate every file hash and replay every golden vector."""
    root = Path(directory)
    if {path.name for path in root.iterdir()} != FILES:
        raise ValueError("tree bundle must contain exactly the v1 files")
    manifest = json.loads((root / "model_manifest.json").read_text())
    if manifest.get("schema_version") != BUNDLE_SCHEMA:
        raise ValueError("unsupported tree bundle schema")
    if _bundle_identity(manifest, BUNDLE_SCHEMA) != manifest["bundle_sha256"]:
        raise ValueError("bundle identity mismatch")
    for name, record in manifest["files"].items():
        data = (root / name).read_bytes()
        if len(data) != record["bytes"] or _sha256(data) != record["sha256"]:
            raise ValueError(f"{name} hash mismatch")
    artifact = json.loads((root / "model.json").read_text())
    validate_tree_artifact(artifact)
    width = len(artifact["feature_names"])
    cases, inputs = _read_golden(root / "golden_inputs.bin", MAGICS["golden_inputs.bin"])
    count, outputs = _read_golden(root / "golden_outputs.bin", MAGICS["golden_outputs.bin"])
    if count != cases or len(inputs) != cases * width or len(outputs) != cases * 2:
        raise ValueError("golden vector shapes disagree")
    for case in range(cases):
        row = inputs[case * width:(case + 1) * width]
        got = tree_student_reference(artifact, row)
        if (got["fill_probability"], got["conditional_markout_bps"]) != \
                tuple(outputs[case * 2:case * 2 + 2]):
            raise ValueError(f"golden case {case} mismatch")
    return {"manifest": manifest, "artifact": artifact, "cases": cases}


__all__ = ["export_tree_bundle", "export_tree_student", "load_tree_bundle",
           "tree_student_reference", "tree_head_reference", "validate_tree_artifact",
           "tree_resource_estimate", "default_golden_inputs"]


def tree_student_batch(artifact, quantized_features):
    """Vectorized exact tree evaluation: ``(rows, 2)`` INT8 outputs."""
    x = np.asarray(quantized_features, dtype=np.int64)
    rows = np.arange(len(x))
    outputs = []
    for name in HEAD_ORDER:
        head = artifact["heads"][name]
        accumulator = np.full(len(x), int(head["bias"]), dtype=np.int64)
        for tree in head["trees"]:
            nodes = tree["nodes"]
            feature = np.asarray([node.get("feature", 0) for node in nodes], dtype=np.int64)
            threshold = np.asarray([node.get("threshold", 0) for node in nodes],
                                   dtype=np.int64)
            left = np.asarray([node.get("left", index) for index, node in enumerate(nodes)])
            right = np.asarray([node.get("right", index) for index, node in enumerate(nodes)])
            leaf = np.asarray(["leaf" in node for node in nodes])
            value = np.asarray([node.get("leaf", 0) for node in nodes], dtype=np.int64)
            index = np.zeros(len(x), dtype=np.int64)
            for _ in range(MAXIMUM_DEPTH + 1):
                active = ~leaf[index]
                if not active.any():
                    break
                go_left = x[rows, feature[index]] <= threshold[index]
                index = np.where(active, np.where(go_left, left[index], right[index]), index)
            accumulator += value[index]
        shift = int(head["output_shift"])
        magnitude = np.abs(accumulator)
        if shift:
            magnitude = (magnitude + (1 << (shift - 1))) >> shift
        signed = np.where(accumulator < 0, -magnitude, magnitude)
        outputs.append(np.clip(signed, INT8_MIN, INT8_MAX))
    return np.stack(outputs, axis=1)

"""Board-neutral INT8 export and reference for the distilled two-head student.

The training scaler is folded into each first affine layer. Every exported
layer freezes its tensor scale, INT8 weights, INT64 bias, signed-32 multiplier
and explicit requantization shift, ReLU choice, and saturation. This is
model-export infrastructure; a bounded
checkpoint remains provisional until full-corpus selection.
"""

import json
from hashlib import sha256

import numpy as np

INT8_MIN = -128
INT8_MAX = 127
HEAD_ORDER = ("fill_probability", "conditional_markout_bps")


def hash_artifact(artifact):
    """SHA-256 of the canonical JSON of an artifact without its own hash field."""
    value = {key: item for key, item in artifact.items() if key != "artifact_sha256"}
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
                  ).hexdigest()


def _round_half_away(value):
    array = np.asarray(value, dtype=np.float64)
    if not np.isfinite(array).all():
        raise ValueError("quantized values must be finite")
    return np.where(array >= 0, np.floor(array + 0.5), -np.floor(-array + 0.5))


def _scale(values):
    maximum = float(np.max(np.abs(values))) if np.size(values) else 0.0
    return maximum / INT8_MAX if maximum else 1.0


def _clip_int8(values):
    return np.clip(_round_half_away(values), INT8_MIN, INT8_MAX).astype(np.int8)


def _clip_int64(values):
    rounded = _round_half_away(values)
    return np.clip(rounded, -(1 << 63), (1 << 63) - 1).astype(np.int64)


def _requantizer(ratio):
    """Represent a positive real ratio as signed-32 multiplier / 2**shift."""
    if not np.isfinite(ratio) or ratio <= 0:
        raise ValueError("requantization ratio must be positive")
    shift = 31
    multiplier = int(_round_half_away(ratio * (1 << shift)))
    while multiplier > (1 << 31) - 1 and shift > 0:
        shift -= 1
        multiplier = int(_round_half_away(ratio * (1 << shift)))
    while multiplier == 0 and shift < 62:
        shift += 1
        multiplier = int(_round_half_away(ratio * (1 << shift)))
    if not 0 < multiplier <= (1 << 31) - 1:
        raise ValueError("requantization ratio does not fit the v1 multiplier")
    return multiplier, shift


def _fold_scaler(estimator, scaler):
    if not hasattr(estimator, "coefs_"):
        raise ValueError("INT8 export requires a fitted nonconstant MLP head")
    weights = [np.asarray(layer, dtype=np.float64).copy() for layer in estimator.coefs_]
    biases = [np.asarray(layer, dtype=np.float64).copy() for layer in estimator.intercepts_]
    first = weights[0]
    biases[0] -= (np.asarray(scaler.mean_) / np.asarray(scaler.scale_)) @ first
    weights[0] = first / np.asarray(scaler.scale_)[:, None]
    return weights, biases


def _float_layers(weights, biases, vectors):
    current = np.asarray(vectors, dtype=np.float64)
    outputs = []
    for index, (weight, bias) in enumerate(zip(weights, biases)):
        current = current @ weight + bias
        if index + 1 < len(weights):
            current = np.maximum(current, 0.0)
        outputs.append(current)
    return outputs


def _export_head(estimator, scaler, vectors, input_scale=None):
    if not hasattr(estimator, "coefs_"):
        prediction = np.asarray(estimator.predict(scaler.transform(vectors)),
                                dtype=np.float64)
        output_scale = _scale(prediction)
        quantized = int(_clip_int8([prediction[0] / output_scale])[0])
        return {"kind": "constant", "layers": [], "constant": quantized,
                "output_scale": output_scale, "output": "signed_int8_saturating"}
    weights, biases = _fold_scaler(estimator, scaler)
    calibration = _float_layers(weights, biases, vectors)
    if input_scale is None:
        input_scale = _scale(vectors)
    layers = []
    for index, (weight, bias, observed) in enumerate(zip(weights, biases, calibration)):
        weight_scale = _scale(weight)
        output_scale = _scale(observed)
        bias_scale = input_scale * weight_scale
        quantized_weight = _clip_int8(weight / weight_scale)
        quantized_bias = _clip_int64(bias / bias_scale)
        multiplier, shift = _requantizer(bias_scale / output_scale)
        layers.append({
            "input_width": int(weight.shape[0]),
            "output_width": int(weight.shape[1]),
            "weights": quantized_weight.astype(int).tolist(),
            "bias": quantized_bias.astype(int).tolist(),
            "input_scale": input_scale,
            "weight_scale": weight_scale,
            "output_scale": output_scale,
            "requant_multiplier": multiplier,
            "requant_multiplier_bits": 32,
            "requant_shift": shift,
            "requant_product_bits": 96,
            "activation": "relu" if index + 1 < len(weights) else "identity",
            "accumulator": "signed_int64_stepwise_saturating",
            "output": "signed_int8_saturating",
        })
        input_scale = output_scale
    return {"kind": "mlp", "layers": layers, "output_scale": input_scale}


def export_int8_student(student, calibration_examples, *, input_scale=None):
    """Export both student heads using training/calibration examples only.

    ``input_scale`` fixes the first-layer input quantizer. Pass ``1.0`` when
    the features are already the signed-INT8 deployment inputs (as in
    ``itch-v1``), so quantization is the identity; by default the scale is
    calibrated from the examples.
    """
    if input_scale is not None and not (np.isfinite(input_scale) and input_scale > 0):
        raise ValueError("input_scale must be positive and finite")
    rows = tuple(calibration_examples)
    if student.get("kind") != "student" or not rows:
        raise ValueError("a fitted student and calibration examples are required")
    names = tuple(rows[0]["features"]["names"])
    if names != tuple(student["feature_names"]):
        raise ValueError("calibration feature order does not match student")
    if any(tuple(row["features"]["names"]) != names for row in rows):
        raise ValueError("calibration feature ordering changes")
    vectors = np.asarray([row["features"]["vector"] for row in rows], dtype=np.float64)
    artifact = {
        "schema_version": "fpgafin-int8-mlp-v1",
        "status": "provisional_until_full_corpus_model_selection",
        "feature_names": list(names),
        "rounding": "nearest_ties_away_from_zero",
        "input": "signed_int8_saturating",
        "heads": {
            "fill_probability": _export_head(student["fill_head"], student["scaler"],
                                             vectors, input_scale),
            "conditional_markout_bps": _export_head(
                student["markout_head"], student["scaler"], vectors, input_scale),
        },
    }
    artifact["artifact_sha256"] = hash_artifact(artifact)
    return artifact


def _saturating_add(left, right):
    return max(-(1 << 63), min((1 << 63) - 1, left + right))


def _round_divide(value, divisor):
    magnitude = (abs(value) + divisor // 2) // divisor
    return magnitude if value >= 0 else -magnitude


def integer_layer_reference(layer, inputs, *, return_accumulators=False):
    """Run one exported affine/activation layer with the RTL's exact arithmetic."""
    current = tuple(int(value) for value in inputs)
    input_width = int(layer["input_width"])
    output_width = int(layer["output_width"])
    weights = layer["weights"]
    biases = layer["bias"]
    multiplier = int(layer["requant_multiplier"])
    shift = int(layer["requant_shift"])
    activation = layer["activation"]
    if (len(current) != input_width or len(weights) != input_width
            or any(len(row) != output_width for row in weights)
            or len(biases) != output_width):
        raise ValueError("integer layer dimensions do not match")
    if (any(value < INT8_MIN or value > INT8_MAX for value in current)
            or any(weight < INT8_MIN or weight > INT8_MAX
                   for row in weights for weight in row)
            or not 0 < multiplier <= (1 << 31) - 1
            or not 0 <= shift <= 62
            or activation not in ("relu", "identity")):
        raise ValueError("integer layer arithmetic metadata is invalid")
    outputs, accumulators = [], []
    for column in range(output_width):
        accumulator = int(biases[column])
        if not -(1 << 63) <= accumulator <= (1 << 63) - 1:
            raise ValueError("integer layer bias does not fit signed 64 bits")
        for row, value in enumerate(current):
            accumulator = _saturating_add(
                accumulator, value * int(weights[row][column]))
        accumulators.append(accumulator)
        quantized = _round_divide(accumulator * multiplier, 1 << shift)
        if activation == "relu":
            quantized = max(0, quantized)
        outputs.append(max(INT8_MIN, min(INT8_MAX, quantized)))
    result = tuple(outputs)
    return (result, tuple(accumulators)) if return_accumulators else result


def integer_head_quantized_reference(head, quantized_features):
    """Run one head from an already-quantized FPGA input vector."""
    if head.get("kind") == "constant":
        value = int(head["constant"])
        return {"quantized": (value,),
                "values": (value * head["output_scale"],)}
    current = tuple(int(value) for value in quantized_features)
    if any(value < INT8_MIN or value > INT8_MAX for value in current):
        raise ValueError("quantized feature values must fit signed INT8")
    for layer in head["layers"]:
        current = integer_layer_reference(layer, current)
    return {"quantized": tuple(current),
            "values": tuple(value * head["output_scale"] for value in current)}


def integer_head_reference(head, features):
    """Quantize real features, then run one head's frozen integer arithmetic."""
    if head.get("kind") == "constant":
        return integer_head_quantized_reference(head, ())
    first_scale = head["layers"][0]["input_scale"]
    quantized = _clip_int8(np.asarray(features) / first_scale)
    return integer_head_quantized_reference(head, quantized)


def int8_layer_golden_vectors():
    """Return deterministic layer vectors used by Python and RTL verification."""
    maximum, minimum = (1 << 63) - 1, -(1 << 63)

    def layer(inputs, outputs, weights, biases, multiplier=1, shift=0,
              activation="identity"):
        return {"input_width": inputs, "output_width": outputs,
                "weights": weights, "bias": biases,
                "requant_multiplier": multiplier, "requant_shift": shift,
                "activation": activation}

    cases = (
        ("positive_rounding_tie", layer(1, 1, [[1]], [0], shift=1), (1,)),
        ("negative_rounding_tie", layer(1, 1, [[1]], [0], shift=1), (-1,)),
        ("relu_negative", layer(1, 1, [[1]], [0], activation="relu"), (-5,)),
        ("positive_output_saturation", layer(1, 1, [[127]], [0]), (127,)),
        ("negative_output_saturation", layer(1, 1, [[127]], [0]), (-128,)),
        ("positive_accumulator_saturation",
         layer(1, 1, [[127]], [maximum - 1], multiplier=1, shift=62), (127,)),
        ("negative_accumulator_saturation",
         layer(1, 1, [[127]], [minimum + 1], multiplier=1, shift=62), (-128,)),
        ("ordered_stepwise_saturation",
         layer(2, 1, [[127], [127]], [maximum - 10], multiplier=1, shift=62),
         (127, -127)),
        ("positive_96_bit_product",
         layer(1, 1, [[0]], [maximum], multiplier=(1 << 31) - 1, shift=62),
         (0,)),
        ("negative_96_bit_product",
         layer(1, 1, [[0]], [minimum], multiplier=(1 << 31) - 1, shift=62),
         (0,)),
        ("packed_two_outputs", layer(2, 2, [[2, -3], [4, 5]], [1, -1]),
         (3, -2)),
    )
    vectors = []
    for name, specification, inputs in cases:
        expected, accumulators = integer_layer_reference(
            specification, inputs, return_accumulators=True)
        vectors.append({"name": name, "layer": specification, "input": inputs,
                        "expected": expected,
                        "expected_accumulators": accumulators})
    return {"schema_version": "fpgafin-int8-layer-v1",
            "packing": "input/output zero low; weights row-major input then output",
            "protocol": {
                "interface": "ready_valid_single_clock",
                "latency_cycles_without_stalls": "OUTPUTS * (INPUTS + 32)",
                "requantization_mapping": "31-cycle signed-96 shift-add constant multiply",
                "output_stability": "payload held while valid and not ready",
                "replacement": "consume output and accept input on same edge",
                "reset": "synchronous active-high; drops pending transaction",
            },
            "vectors": vectors}


def integer_student_reference(artifact, features):
    """Run both exported heads with the same ordered feature vector."""
    if len(tuple(features)) != len(artifact["feature_names"]):
        raise ValueError("feature vector does not match exported model")
    values = tuple(features)
    return {name: integer_head_reference(head, values)
            for name, head in artifact["heads"].items()}


def integer_student_quantized_reference(artifact, quantized_features):
    """Run both heads from the exact signed-INT8 deployment ABI."""
    values = tuple(int(value) for value in quantized_features)
    if len(values) != len(artifact["feature_names"]):
        raise ValueError("quantized feature vector does not match exported model")
    return {name: integer_head_quantized_reference(head, values)
            for name, head in artifact["heads"].items()}


def int8_resource_estimate(artifact):
    """Return architecture-level counts, not vendor post-fit estimates."""
    heads = {}
    for name, head in artifact["heads"].items():
        layers = head.get("layers", ())
        weights = sum(layer["input_width"] * layer["output_width"]
                      for layer in layers)
        biases = sum(layer["output_width"] for layer in layers)
        heads[name] = {
            "kind": head["kind"],
            "layers": len(layers),
            "multiply_accumulates_per_inference": weights,
            "weight_bytes": weights,
            "bias_bytes": biases * 8,
            "requantizers": biases,
        }
    return {
        "status": "analytic_only_not_post_fit",
        "input_features": len(artifact["feature_names"]),
        "heads": heads,
        "totals": {
            key: sum(values[key] for values in heads.values())
            for key in ("multiply_accumulates_per_inference", "weight_bytes",
                        "bias_bytes", "requantizers")
        },
    }


_MASK32 = np.uint64(0xFFFFFFFF)


def _requantize_batch(accumulators, multiplier, shift):
    """Exact ``round_ties_away(acc * multiplier / 2**shift)`` for int64 arrays.

    The product can need 95 bits, so it is formed from two unsigned 64-bit
    limbs; results beyond INT8 only need to saturate, so any magnitude that
    does not fit 63 bits is reported as a large value.
    """
    acc = np.asarray(accumulators, dtype=np.int64)
    negative = acc < 0
    magnitude = np.where(negative, -(acc + 1), acc).astype(np.uint64) \
        + negative.astype(np.uint64)                       # |acc| without overflow
    m = np.uint64(multiplier)
    a = (magnitude >> np.uint64(32)) * m                   # < 2**63
    b = (magnitude & _MASK32) * m                          # < 2**63
    low0 = a << np.uint64(32)
    high = a >> np.uint64(32)
    low = low0 + b
    high = high + (low < low0).astype(np.uint64)
    if shift:
        half = np.uint64(1) << np.uint64(shift - 1)
        rounded = low + half
        high = high + (rounded < low).astype(np.uint64)
        low = rounded
        quotient_low = (low >> np.uint64(shift)) | (high << np.uint64(64 - shift))
        quotient_high = high >> np.uint64(shift)
    else:
        quotient_low, quotient_high = low, high
    big = (quotient_high != 0) | (quotient_low > np.uint64(1 << 62))
    value = np.where(big, np.int64(1 << 62),
                     np.minimum(quotient_low, np.uint64(1 << 62)).astype(np.int64))
    return np.where(negative, -value, value)


def integer_layer_batch(layer, inputs):
    """Vectorized :func:`integer_layer_reference` over rows of INT8 inputs.

    It is exact whenever no partial sum can reach the signed-64 limits, which
    is checked from the bias and fan-in; otherwise it falls back to the scalar
    reference row by row.
    """
    x = np.asarray(inputs, dtype=np.int64)
    weights = np.asarray(layer["weights"], dtype=np.int64)
    biases = [int(value) for value in layer["bias"]]
    fan_in_bound = int(layer["input_width"]) * 128 * 128
    if max(abs(value) for value in biases) + fan_in_bound >= (1 << 62):
        return np.asarray([integer_layer_reference(layer, row) for row in x],
                          dtype=np.int64).reshape(len(x), -1)
    accumulators = x @ weights + np.asarray(biases, dtype=np.int64)
    quantized = _requantize_batch(accumulators, int(layer["requant_multiplier"]),
                                  int(layer["requant_shift"]))
    if layer["activation"] == "relu":
        quantized = np.maximum(quantized, 0)
    return np.clip(quantized, INT8_MIN, INT8_MAX)


def integer_student_batch(artifact, quantized_features):
    """Both heads' INT8 outputs for rows of INT8 inputs: ``(rows, 2)`` int64."""
    x = np.asarray(quantized_features, dtype=np.int64)
    outputs = []
    for name in HEAD_ORDER:
        current = x
        for layer in artifact["heads"][name]["layers"]:
            current = integer_layer_batch(layer, current)
        outputs.append(current[:, 0])
    return np.stack(outputs, axis=1)

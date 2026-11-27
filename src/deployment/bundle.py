"""Deterministic, fail-closed deployment bundles for the dense INT8 student.

The bundle boundary is the signed-INT8 feature vector consumed by FPGA logic.
It deliberately contains no pickle, sklearn object, absolute path, or timestamp.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import struct
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import uuid4

from .mlp import HEAD_ORDER, INT8_MAX, INT8_MIN, integer_student_quantized_reference

BUNDLE_SCHEMA = "fpgafin-deployment-bundle-v1"
QUANTIZATION_SCHEMA = "fpgafin-quantization-v1"
SOURCE_SCHEMA = "fpgafin-int8-mlp-v1"
FILES = frozenset({"model_manifest.json", "quantization.json", "weights.bin",
                   "golden_inputs.bin", "golden_outputs.bin"})
HEADER = struct.Struct("<8sHHIIIQQQ")
HEADER_BYTES = HEADER.size
ENDIAN_MARKER = 0x01020304
MAGICS = {"weights.bin": b"FFWGT001", "golden_inputs.bin": b"FFGIN001",
          "golden_outputs.bin": b"FFGOU001"}
PROVENANCE_FIELDS = ("model_version", "candidate_id", "feature_schema_version",
                     "dataset_version", "git_commit", "git_dirty")


class BundleValidationError(ValueError):
    """A stable, machine-readable deployment bundle validation failure."""

    def __init__(self, code: str, message: str, path: str | Path | None = None):
        self.code = code
        self.path = None if path is None else str(path)
        suffix = "" if self.path is None else f" [{self.path}]"
        super().__init__(f"{code}: {message}{suffix}")


@dataclass(frozen=True)
class DeploymentBundle:
    path: Path
    manifest: dict[str, Any]
    quantization: dict[str, Any]
    artifact: dict[str, Any]
    golden_inputs: tuple[tuple[int, ...], ...]
    golden_outputs: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class BundleSummary:
    path: Path
    bundle_sha256: str
    source_artifact_sha256: str
    examples: int
    input_features: int
    topology: tuple[int, ...]


def _fail(code: str, message: str, path: str | Path | None = None):
    raise BundleValidationError(code, message, path)


def _canonical_json(value: Any) -> bytes:
    try:
        return (json.dumps(value, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    except (TypeError, ValueError) as error:
        _fail("invalid_json_value", str(error))


def _source_hash(artifact: Mapping[str, Any]) -> str:
    unhashed = dict(artifact)
    unhashed.pop("artifact_sha256", None)
    try:
        encoded = json.dumps(unhashed, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode()
    except (TypeError, ValueError) as error:
        _fail("invalid_source_artifact", str(error))
    return sha256(encoded).hexdigest()


def _sha256(data: bytes) -> str:
    return sha256(data).hexdigest()


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _float_hex(value: Any) -> str:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        _fail("invalid_scale", "scale must be numeric")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        _fail("invalid_scale", "scale must be finite and positive")
    return struct.pack(">d", number).hex()


def _hex_float(value: Any) -> float:
    if not isinstance(value, str) or len(value) != 16:
        _fail("invalid_scale", "binary64 scale must be a 16-digit hex string")
    try:
        number = struct.unpack(">d", bytes.fromhex(value))[0]
    except (ValueError, struct.error):
        _fail("invalid_scale", "binary64 scale is malformed")
    if not math.isfinite(number) or number <= 0:
        _fail("invalid_scale", "binary64 scale must be finite and positive")
    return number


def validate_source_artifact(artifact: Mapping[str, Any]) -> tuple[int, tuple[int, ...]]:
    if not isinstance(artifact, Mapping) or artifact.get("schema_version") != SOURCE_SCHEMA:
        _fail("unsupported_source_schema", f"expected {SOURCE_SCHEMA}")
    digest = artifact.get("artifact_sha256")
    if not isinstance(digest, str) or digest != _source_hash(artifact):
        _fail("source_hash_mismatch", "source artifact hash is absent or incorrect")
    names = artifact.get("feature_names")
    if (not isinstance(names, list) or not names
            or any(not isinstance(name, str) or not name for name in names)
            or len(names) != len(set(names))):
        _fail("invalid_feature_contract", "feature names must be unique nonempty strings")
    if artifact.get("rounding") != "nearest_ties_away_from_zero":
        _fail("invalid_arithmetic", "unsupported input rounding rule")
    if artifact.get("input") != "signed_int8_saturating":
        _fail("invalid_arithmetic", "unsupported input representation")
    heads = artifact.get("heads")
    if not isinstance(heads, Mapping) or set(heads) != set(HEAD_ORDER):
        _fail("invalid_head_contract", "the two fixed deployment heads are required")
    topologies = []
    first_scales = []
    for head_name in HEAD_ORDER:
        topology, first_scale = _validate_head(head_name, heads[head_name], len(names))
        topologies.append(topology)
        first_scales.append(first_scale)
    if topologies[0] != topologies[1]:
        _fail("topology_mismatch", "both deployment heads must have equal topology")
    if first_scales[0] != first_scales[1]:
        _fail("input_scale_mismatch", "both heads must share one input quantizer")
    return len(names), topologies[0]




def _validate_head(head_name: str, head: Any, input_width: int):
    """Validate one head; return its topology and the input scale of its first layer."""
    if not isinstance(head, Mapping) or head.get("kind") != "mlp":
        _fail("unsupported_head", f"{head_name} must be a dense MLP")
    layers = head.get("layers")
    if not isinstance(layers, list) or not layers:
        _fail("invalid_topology", f"{head_name} has no layers")
    expected_input = input_width
    topology = [expected_input]
    previous_output_scale = None
    for index, layer in enumerate(layers):
        _validate_layer(f"{head_name} layer {index}", layer, expected_input,
                        index + 1 == len(layers), previous_output_scale)
        expected_input = layer["output_width"]
        previous_output_scale = float(layer["output_scale"])
        topology.append(expected_input)
    if topology[-1] != 1:
        _fail("invalid_topology", f"{head_name} must have one scalar output")
    if float(head.get("output_scale", 0)) != float(layers[-1]["output_scale"]):
        _fail("scale_discontinuity", f"{head_name} output scale")
    return tuple(topology), float(layers[0]["input_scale"])


def _validate_layer(where: str, layer: Any, expected_input: int, is_last: bool,
                    previous_output_scale: float | None) -> None:
    """Validate one layer; ``where`` is the message label, e.g. "<head> layer <index>"."""
    if not isinstance(layer, Mapping):
        _fail("invalid_layer", f"{where} is not an object")
    input_width, output_width = layer.get("input_width"), layer.get("output_width")
    if (not _is_int(input_width) or not _is_int(output_width)
            or input_width != expected_input or output_width <= 0):
        _fail("invalid_topology", f"{where} dimensions are invalid")
    _validate_layer_tensors(where, layer, input_width, output_width)
    _validate_layer_requantizer(where, layer)
    expected_activation = "identity" if is_last else "relu"
    if layer.get("activation") != expected_activation:
        _fail("invalid_activation", f"{where} activation")
    if (layer.get("accumulator") != "signed_int64_stepwise_saturating"
            or layer.get("output") != "signed_int8_saturating"
            or layer.get("requant_multiplier_bits") != 32
            or layer.get("requant_product_bits") != 96):
        _fail("invalid_arithmetic", f"{where} metadata")
    for key in ("input_scale", "weight_scale", "output_scale"):
        _float_hex(layer.get(key))
    if (previous_output_scale is not None
            and float(layer["input_scale"]) != previous_output_scale):
        _fail("scale_discontinuity", f"{where} input scale")


def _validate_layer_tensors(where: str, layer: Mapping[str, Any],
                            input_width: int, output_width: int) -> None:
    weights, biases = layer.get("weights"), layer.get("bias")
    if (not isinstance(weights, list) or len(weights) != input_width
            or any(not isinstance(row, list) or len(row) != output_width
                   for row in weights)):
        _fail("invalid_tensor_shape", f"{where} weight shape")
    flat_weights = [value for row in weights for value in row]
    if any(not _is_int(value) or not INT8_MIN <= value <= INT8_MAX
           for value in flat_weights):
        _fail("invalid_weight", f"{where} weight range")
    if (not isinstance(biases, list) or len(biases) != output_width
            or any(not _is_int(value) or not -(1 << 63) <= value < (1 << 63)
                   for value in biases)):
        _fail("invalid_bias", f"{where} bias range")


def _validate_layer_requantizer(where: str, layer: Mapping[str, Any]) -> None:
    multiplier, shift = layer.get("requant_multiplier"), layer.get("requant_shift")
    if not _is_int(multiplier) or not 0 < multiplier < (1 << 31):
        _fail("invalid_requantizer", f"{where} multiplier")
    if not _is_int(shift) or not 0 <= shift <= 62:
        _fail("invalid_requantizer", f"{where} shift")


def _validate_provenance(provenance: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(provenance, Mapping):
        _fail("invalid_provenance", "provenance must be an object")
    result = dict(provenance)
    missing = [key for key in PROVENANCE_FIELDS if key not in result]
    if missing:
        _fail("invalid_provenance", f"missing fields: {', '.join(missing)}")
    for key in PROVENANCE_FIELDS[:-1]:
        if not isinstance(result[key], str) or not result[key]:
            _fail("invalid_provenance", f"{key} must be a nonempty string")
    if not isinstance(result["git_dirty"], bool):
        _fail("invalid_provenance", "git_dirty must be boolean")
    _canonical_json(result)
    return result


def default_golden_inputs(width: int) -> tuple[tuple[str, tuple[int, ...]], ...]:
    cases: list[tuple[str, tuple[int, ...]]] = [
        ("zero", (0,) * width),
        ("all_positive_max", (INT8_MAX,) * width),
        ("all_negative_min", (INT8_MIN,) * width),
        ("alternating_extremes", tuple(INT8_MAX if index % 2 == 0 else INT8_MIN
                                        for index in range(width))),
        ("signed_ramp", tuple(INT8_MIN + (255 * index // max(1, width - 1))
                              for index in range(width))),
    ]
    for index in range(width):
        positive = [0] * width
        positive[index] = INT8_MAX
        negative = [0] * width
        negative[index] = INT8_MIN
        cases.append((f"feature_{index}_positive_max", tuple(positive)))
        cases.append((f"feature_{index}_negative_min", tuple(negative)))
    return tuple(cases)


def _normalize_golden_inputs(golden_inputs: Sequence[Sequence[int]] | None,
                             width: int) -> tuple[tuple[str, tuple[int, ...]], ...]:
    if golden_inputs is None:
        return default_golden_inputs(width)
    cases = []
    for index, row in enumerate(golden_inputs):
        values = tuple(row)
        if (len(values) != width
                or any(not _is_int(value) or not INT8_MIN <= value <= INT8_MAX
                       for value in values)):
            _fail("invalid_golden_input", f"golden row {index} is not signed INT8[{width}]")
        cases.append((f"provided_{index}", values))
    if not cases:
        _fail("invalid_golden_input", "at least one golden input is required")
    return tuple(cases)


def _pack_header(magic: bytes, records: int, scalars: int, payload: bytes) -> bytes:
    return HEADER.pack(magic, 1, 0, HEADER_BYTES, ENDIAN_MARKER, 0,
                       records, scalars, len(payload)) + payload


def _weights_binary(artifact: Mapping[str, Any]):
    payload = bytearray()
    descriptors = []
    scalar_count = 0

    def append_tensor(name: str, dtype: str, shape: list[int], data: bytes,
                      elements: int, order: str):
        while (HEADER_BYTES + len(payload)) % 8:
            payload.append(0)
        offset = HEADER_BYTES + len(payload)
        payload.extend(data)
        descriptors.append({"name": name, "dtype": dtype, "shape": shape,
                            "order": order, "byte_offset": offset,
                            "byte_length": len(data)})
        nonlocal scalar_count
        scalar_count += elements

    for head_name in HEAD_ORDER:
        for index, layer in enumerate(artifact["heads"][head_name]["layers"]):
            prefix = f"{head_name}/layer_{index}"
            flat = [value for row in layer["weights"] for value in row]
            append_tensor(f"{prefix}/weights", "int8",
                          [layer["input_width"], layer["output_width"]],
                          struct.pack(f"<{len(flat)}b", *flat), len(flat),
                          "input_major_output_minor")
            biases = layer["bias"]
            append_tensor(f"{prefix}/bias", "int64", [len(biases)],
                          struct.pack(f"<{len(biases)}q", *biases), len(biases),
                          "contiguous")
            append_tensor(f"{prefix}/requant_multiplier", "int32", [1],
                          struct.pack("<i", layer["requant_multiplier"]), 1,
                          "scalar")
            append_tensor(f"{prefix}/requant_shift", "uint8", [1],
                          struct.pack("<B", layer["requant_shift"]), 1, "scalar")
    return (_pack_header(MAGICS["weights.bin"], len(descriptors), scalar_count,
                         bytes(payload)), descriptors)


def _quantization_document(artifact: Mapping[str, Any]) -> dict[str, Any]:
    first_scale = artifact["heads"][HEAD_ORDER[0]]["layers"][0]["input_scale"]
    heads = {}
    for head_name in HEAD_ORDER:
        layers = []
        for index, layer in enumerate(artifact["heads"][head_name]["layers"]):
            prefix = f"{head_name}/layer_{index}"
            layers.append({
                "input_width": layer["input_width"],
                "output_width": layer["output_width"],
                "weights": f"{prefix}/weights", "bias": f"{prefix}/bias",
                "requant_multiplier": f"{prefix}/requant_multiplier",
                "requant_shift": f"{prefix}/requant_shift",
                "input_scale_binary64": _float_hex(layer["input_scale"]),
                "weight_scale_binary64": _float_hex(layer["weight_scale"]),
                "output_scale_binary64": _float_hex(layer["output_scale"]),
                "activation": layer["activation"],
            })
        heads[head_name] = {"layers": layers,
                            "output_scale_binary64": _float_hex(
                                artifact["heads"][head_name]["output_scale"])}
    return {
        "schema_version": QUANTIZATION_SCHEMA,
        "input": {"dtype": "int8", "signed": True, "zero_point": 0,
                  "scale_binary64": _float_hex(first_scale),
                  "conversion": "saturate_int8(round_ties_away(real/scale))"},
        "arithmetic": {
            "weights": "signed_int8", "bias": "signed_int64",
            "accumulation": "ascending_input_stepwise_signed_int64_saturation",
            "requant_multiplier": "positive_signed_int32",
            "requant_product": "signed_int96",
            "requant_shift_range": [0, 62],
            "rounding": "nearest_ties_away_from_zero",
            "activation_order": "requantize_then_relu_then_signed_int8_saturation",
            "zero_points": 0,
        },
        "head_order": list(HEAD_ORDER), "heads": heads,
    }


def _bundle_identity(manifest: Mapping[str, Any], schema: str = BUNDLE_SCHEMA) -> str:
    value = dict(manifest)
    value.pop("bundle_sha256", None)
    return _sha256(schema.encode() + b"\0" + _canonical_json(value))


def _write_synced(path: Path, data: bytes):
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def export_bundle(artifact: Mapping[str, Any], destination: str | Path, *,
                  provenance: Mapping[str, Any],
                  golden_inputs: Sequence[Sequence[int]] | None = None) -> BundleSummary:
    """Atomically publish one immutable, self-validating deployment bundle."""
    width, topology = validate_source_artifact(artifact)
    provenance_value = _validate_provenance(provenance)
    cases = _normalize_golden_inputs(golden_inputs, width)
    outputs = []
    for _, row in cases:
        result = integer_student_quantized_reference(artifact, row)
        outputs.append(tuple(result[name]["quantized"][0] for name in HEAD_ORDER))
    weights, descriptors = _weights_binary(artifact)
    input_payload = struct.pack(f"<{len(cases) * width}b",
                                *(value for _, row in cases for value in row))
    output_payload = struct.pack(f"<{len(outputs) * len(HEAD_ORDER)}b",
                                 *(value for row in outputs for value in row))
    inputs = _pack_header(MAGICS["golden_inputs.bin"], len(cases),
                          len(cases) * width, input_payload)
    output_bytes = _pack_header(MAGICS["golden_outputs.bin"], len(outputs),
                                len(outputs) * len(HEAD_ORDER), output_payload)
    quantization = _canonical_json(_quantization_document(artifact))
    nonmanifest = {"weights.bin": weights, "golden_inputs.bin": inputs,
                   "golden_outputs.bin": output_bytes,
                   "quantization.json": quantization}
    manifest: dict[str, Any] = {
        "schema_version": BUNDLE_SCHEMA,
        "binary_format": {"major": 1, "minor": 0, "byte_order": "little",
                          "header_bytes": HEADER_BYTES},
        "source_model": {"schema_version": SOURCE_SCHEMA,
                         "artifact_sha256": artifact["artifact_sha256"],
                         "status": artifact.get("status")},
        "model": {"head_order": list(HEAD_ORDER), "topology": list(topology),
                  "input_shape": [width], "input_dtype": "int8",
                  "output_shape": [len(HEAD_ORDER)], "output_dtype": "int8"},
        "feature_contract": {"schema_version": provenance_value["feature_schema_version"],
                             "ordered_names": list(artifact["feature_names"])},
        "tensor_descriptors": descriptors,
        "golden_contract": {"case_names": [name for name, _ in cases],
                            "input_layout": "row_major_signed_int8",
                            "output_layout": "row_major_signed_int8_head_order"},
        "files": {name: {"bytes": len(data), "sha256": _sha256(data)}
                  for name, data in sorted(nonmanifest.items())},
        "training_provenance": provenance_value,
    }
    manifest["bundle_sha256"] = _bundle_identity(manifest)
    manifest_bytes = _canonical_json(manifest)
    destination_path = Path(destination)
    parent = destination_path.parent
    parent.mkdir(parents=True, exist_ok=True)
    if destination_path.exists():
        _fail("destination_exists", "bundle destinations are immutable", destination_path)
    lock = parent / f".{destination_path.name}.lock"
    try:
        lock_fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        _fail("destination_busy", "another exporter owns this destination", destination_path)
    staging = parent / f".{destination_path.name}.tmp-{uuid4().hex}"
    try:
        if destination_path.exists():
            _fail("destination_exists", "bundle destinations are immutable", destination_path)
        staging.mkdir(mode=0o700)
        for name, data in nonmanifest.items():
            _write_synced(staging / name, data)
        _write_synced(staging / "model_manifest.json", manifest_bytes)
        load_bundle(staging)
        _fsync_directory(staging)
        if destination_path.exists():
            _fail("destination_exists", "bundle destination appeared during export",
                  destination_path)
        os.rename(staging, destination_path)
        _fsync_directory(parent)
    except Exception:
        if staging.exists():
            shutil.rmtree(staging)
        raise
    finally:
        os.close(lock_fd)
        lock.unlink(missing_ok=True)
    return BundleSummary(destination_path, manifest["bundle_sha256"],
                         artifact["artifact_sha256"], len(cases), width, topology)


def _fsync_directory(path: Path) -> None:
    # Windows cannot open a directory as a file descriptor; NTFS journals the
    # rename itself, so there is no directory entry to flush.
    if os.name == "nt":
        return
    directory_fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)

def _read_json(path: Path) -> dict[str, Any]:
    try:
        raw = path.read_bytes()
        value = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        _fail("invalid_json", str(error), path)
    if not isinstance(value, dict) or raw != _canonical_json(value):
        _fail("noncanonical_json", "JSON is not in canonical bundle form", path)
    return value


def _parse_binary(path: Path, expected_magic: bytes):
    try:
        data = path.read_bytes()
    except OSError as error:
        _fail("unreadable_file", str(error), path)
    if len(data) < HEADER_BYTES:
        _fail("truncated_binary", "binary header is incomplete", path)
    (magic, major, minor, header_bytes, endian, flags, records, scalars,
     payload_bytes) = HEADER.unpack_from(data)
    if magic != expected_magic:
        _fail("wrong_magic", "binary magic does not match filename", path)
    if (major, minor) != (1, 0):
        _fail("unsupported_binary_version", f"version {major}.{minor}", path)
    if header_bytes != HEADER_BYTES or endian != ENDIAN_MARKER or flags != 0:
        _fail("invalid_binary_header", "header size, endian marker, or flags", path)
    if payload_bytes != len(data) - HEADER_BYTES:
        _fail("binary_size_mismatch", "payload size does not match file", path)
    return data, records, scalars, data[HEADER_BYTES:]


def _read_tensor(data: bytes, descriptor: Mapping[str, Any]):
    dtype = descriptor.get("dtype")
    formats = {"int8": ("b", 1), "uint8": ("B", 1),
               "int32": ("i", 4), "int64": ("q", 8)}
    if dtype not in formats:
        _fail("invalid_tensor_descriptor", f"unsupported dtype {dtype}")
    shape = descriptor.get("shape")
    if not isinstance(shape, list) or not shape or any(not _is_int(x) or x <= 0 for x in shape):
        _fail("invalid_tensor_descriptor", "invalid tensor shape")
    count = math.prod(shape)
    code, size = formats[dtype]
    offset, length = descriptor.get("byte_offset"), descriptor.get("byte_length")
    if (not _is_int(offset) or not _is_int(length) or offset % 8
            or length != count * size or offset < HEADER_BYTES
            or offset + length > len(data)):
        _fail("invalid_tensor_descriptor", f"invalid range for {descriptor.get('name')}")
    return struct.unpack_from(f"<{count}{code}", data, offset)


def _read_descriptors(manifest: Mapping[str, Any], weights: bytes):
    """Read every tensor; return {name: (descriptor, values)} and the sorted byte ranges."""
    descriptors_value = manifest.get("tensor_descriptors")
    if not isinstance(descriptors_value, list):
        _fail("invalid_manifest", "tensor_descriptors must be an array")
    descriptors = {}
    occupied = []
    for descriptor in descriptors_value:
        if not isinstance(descriptor, Mapping) or not isinstance(descriptor.get("name"), str):
            _fail("invalid_tensor_descriptor", "tensor descriptor is malformed")
        name = descriptor["name"]
        if name in descriptors:
            _fail("invalid_tensor_descriptor", f"duplicate tensor {name}")
        values = _read_tensor(weights, descriptor)
        descriptors[name] = (descriptor, values)
        occupied.append((descriptor["byte_offset"],
                         descriptor["byte_offset"] + descriptor["byte_length"]))
    occupied.sort()
    for left, right in zip(occupied, occupied[1:]):
        if left[1] > right[0]:
            _fail("invalid_tensor_descriptor", "tensor ranges overlap")
    return descriptors, occupied


def _check_zero_padding(weights: bytes, occupied: list) -> None:
    cursor = HEADER_BYTES
    for start, end in occupied:
        if any(weights[cursor:start]):
            _fail("nonzero_padding", "tensor alignment padding must be zero")
        cursor = end
    if any(weights[cursor:]):
        _fail("nonzero_padding", "trailing tensor padding must be zero")


def _reconstruct_layer(head_name: str, qlayer: Any, descriptors: Mapping[str, Any],
                       referenced: list) -> dict[str, Any]:
    if not isinstance(qlayer, Mapping):
        _fail("invalid_quantization", "layer metadata is malformed")
    refs = [qlayer.get(key) for key in ("weights", "bias", "requant_multiplier",
                                        "requant_shift")]
    if any(ref not in descriptors for ref in refs):
        _fail("missing_tensor", f"layer tensor reference missing for {head_name}")
    referenced.extend(refs)
    weight_descriptor, flat_weights = descriptors[refs[0]]
    input_width, output_width = qlayer.get("input_width"), qlayer.get("output_width")
    if weight_descriptor.get("shape") != [input_width, output_width]:
        _fail("invalid_tensor_shape", f"weight shape for {refs[0]}")
    weights_matrix = [list(flat_weights[row * output_width:(row + 1) * output_width])
                      for row in range(input_width)]
    bias_descriptor, bias = descriptors[refs[1]]
    if bias_descriptor.get("shape") != [output_width]:
        _fail("invalid_tensor_shape", f"bias shape for {refs[1]}")
    return {
        "input_width": input_width, "output_width": output_width,
        "weights": weights_matrix, "bias": list(bias),
        "input_scale": _hex_float(qlayer.get("input_scale_binary64")),
        "weight_scale": _hex_float(qlayer.get("weight_scale_binary64")),
        "output_scale": _hex_float(qlayer.get("output_scale_binary64")),
        "requant_multiplier": descriptors[refs[2]][1][0],
        "requant_multiplier_bits": 32,
        "requant_shift": descriptors[refs[3]][1][0],
        "requant_product_bits": 96, "activation": qlayer.get("activation"),
        "accumulator": "signed_int64_stepwise_saturating",
        "output": "signed_int8_saturating",
    }


def _reconstruct_artifact(manifest: Mapping[str, Any], quantization: Mapping[str, Any],
                          weights: bytes) -> dict[str, Any]:
    descriptors, occupied = _read_descriptors(manifest, weights)
    _check_zero_padding(weights, occupied)
    if quantization.get("schema_version") != QUANTIZATION_SCHEMA:
        _fail("unsupported_quantization_schema", f"expected {QUANTIZATION_SCHEMA}")
    if quantization.get("head_order") != list(HEAD_ORDER):
        _fail("invalid_head_contract", "quantization head order")
    feature_names = manifest.get("feature_contract", {}).get("ordered_names")
    artifact: dict[str, Any] = {
        "schema_version": SOURCE_SCHEMA,
        "status": manifest.get("source_model", {}).get("status"),
        "feature_names": feature_names,
        "rounding": "nearest_ties_away_from_zero",
        "input": "signed_int8_saturating", "heads": {},
    }
    referenced = []
    quant_heads = quantization.get("heads")
    if not isinstance(quant_heads, Mapping):
        _fail("invalid_quantization", "heads are missing")
    for head_name in HEAD_ORDER:
        qhead = quant_heads.get(head_name)
        if not isinstance(qhead, Mapping) or not isinstance(qhead.get("layers"), list):
            _fail("invalid_quantization", f"{head_name} layers are missing")
        layers = [_reconstruct_layer(head_name, qlayer, descriptors, referenced)
                  for qlayer in qhead["layers"]]
        artifact["heads"][head_name] = {
            "kind": "mlp", "layers": layers,
            "output_scale": _hex_float(qhead.get("output_scale_binary64")),
        }
    if len(referenced) != len(descriptors) or set(referenced) != set(descriptors):
        _fail("unreferenced_tensor", "every tensor must be referenced exactly once")
    artifact["artifact_sha256"] = _source_hash(artifact)
    expected_hash = manifest.get("source_model", {}).get("artifact_sha256")
    if artifact["artifact_sha256"] != expected_hash:
        _fail("source_hash_mismatch", "binary tensors do not reconstruct the source artifact")
    validate_source_artifact(artifact)
    return artifact


def _validate_reconstructed_contract(manifest: Mapping[str, Any],
                                     quantization: Mapping[str, Any],
                                     artifact: Mapping[str, Any],
                                     weights: bytes):
    width, topology = validate_source_artifact(artifact)
    expected_binary = {"major": 1, "minor": 0, "byte_order": "little",
                       "header_bytes": HEADER_BYTES}
    if manifest.get("binary_format") != expected_binary:
        _fail("invalid_manifest", "binary format contract is not v1 little-endian")
    expected_model = {"head_order": list(HEAD_ORDER), "topology": list(topology),
                      "input_shape": [width], "input_dtype": "int8",
                      "output_shape": [len(HEAD_ORDER)], "output_dtype": "int8"}
    if manifest.get("model") != expected_model:
        _fail("invalid_manifest", "model ABI disagrees with the deployed tensors")
    provenance = _validate_provenance(manifest.get("training_provenance"))
    expected_features = {"schema_version": provenance["feature_schema_version"],
                         "ordered_names": artifact["feature_names"]}
    if manifest.get("feature_contract") != expected_features:
        _fail("invalid_manifest", "feature contract disagrees with source model")
    expected_quantization = _quantization_document(artifact)
    if quantization != expected_quantization:
        _fail("invalid_quantization", "numeric contract is incomplete or inconsistent")
    expected_weights, expected_descriptors = _weights_binary(artifact)
    if manifest.get("tensor_descriptors") != expected_descriptors or weights != expected_weights:
        _fail("noncanonical_weights", "tensor order, layout, padding, or bytes are not canonical")


def load_bundle(directory: str | Path) -> DeploymentBundle:
    """Load and fully validate a deployment bundle, including golden replay."""
    path = Path(directory)
    if not path.is_dir():
        _fail("not_a_bundle", "bundle path is not a directory", path)
    actual = {entry.name for entry in path.iterdir()}
    if actual != FILES:
        _fail("bundle_file_set", f"expected exactly {sorted(FILES)}, found {sorted(actual)}", path)
    manifest = _read_json(path / "model_manifest.json")
    quantization = _read_json(path / "quantization.json")
    if manifest.get("schema_version") != BUNDLE_SCHEMA:
        _fail("unsupported_bundle_schema", f"expected {BUNDLE_SCHEMA}")
    if manifest.get("bundle_sha256") != _bundle_identity(manifest):
        _fail("bundle_hash_mismatch", "manifest identity is incorrect")
    files = manifest.get("files")
    if not isinstance(files, Mapping) or set(files) != FILES - {"model_manifest.json"}:
        _fail("invalid_manifest", "file table does not match bundle")
    for name, metadata in files.items():
        data = (path / name).read_bytes()
        if (not isinstance(metadata, Mapping) or metadata.get("bytes") != len(data)
                or metadata.get("sha256") != _sha256(data)):
            _fail("file_hash_mismatch", f"size or hash mismatch for {name}", path / name)
    weights, tensor_records, tensor_scalars, _ = _parse_binary(
        path / "weights.bin", MAGICS["weights.bin"])
    inputs, input_records, input_scalars, input_payload = _parse_binary(
        path / "golden_inputs.bin", MAGICS["golden_inputs.bin"])
    _, output_records, output_scalars, output_payload = _parse_binary(
        path / "golden_outputs.bin", MAGICS["golden_outputs.bin"])
    descriptors = manifest.get("tensor_descriptors", [])
    expected_scalars = sum(math.prod(descriptor.get("shape", []))
                           for descriptor in descriptors if isinstance(descriptor, Mapping))
    if tensor_records != len(descriptors) or tensor_scalars != expected_scalars:
        _fail("binary_count_mismatch", "weight header counts do not match manifest")
    artifact = _reconstruct_artifact(manifest, quantization, weights)
    _validate_reconstructed_contract(manifest, quantization, artifact, weights)
    width = len(artifact["feature_names"])
    case_names = manifest.get("golden_contract", {}).get("case_names")
    if (not isinstance(case_names, list) or len(case_names) != input_records
            or any(not isinstance(name, str) or not name for name in case_names)
            or len(case_names) != len(set(case_names))
            or output_records != input_records or input_scalars != input_records * width
            or output_scalars != output_records * len(HEAD_ORDER)
            or len(input_payload) != input_scalars or len(output_payload) != output_scalars):
        _fail("golden_shape_mismatch", "golden header counts or manifest cases disagree")
    golden_contract = manifest["golden_contract"]
    if (golden_contract.get("input_layout") != "row_major_signed_int8"
            or golden_contract.get("output_layout")
            != "row_major_signed_int8_head_order"):
        _fail("invalid_manifest", "golden layouts are not the deployment ABI")
    input_values = struct.unpack(f"<{input_scalars}b", input_payload)
    output_values = struct.unpack(f"<{output_scalars}b", output_payload)
    golden_inputs = tuple(tuple(input_values[i:i + width])
                          for i in range(0, len(input_values), width))
    golden_outputs = tuple(tuple(output_values[i:i + len(HEAD_ORDER)])
                           for i in range(0, len(output_values), len(HEAD_ORDER)))
    for index, row in enumerate(golden_inputs):
        result = integer_student_quantized_reference(artifact, row)
        expected = tuple(result[name]["quantized"][0] for name in HEAD_ORDER)
        if golden_outputs[index] != expected:
            _fail("golden_output_mismatch", f"golden case {case_names[index]} does not replay")
    return DeploymentBundle(path, manifest, quantization, artifact,
                            golden_inputs, golden_outputs)


def validate_bundle(directory: str | Path) -> BundleSummary:
    """Validate a bundle and return its stable identity and dimensions."""
    bundle = load_bundle(directory)
    topology = tuple(bundle.manifest["model"]["topology"])
    return BundleSummary(bundle.path, bundle.manifest["bundle_sha256"],
                         bundle.artifact["artifact_sha256"],
                         len(bundle.golden_inputs), len(bundle.artifact["feature_names"]),
                         topology)

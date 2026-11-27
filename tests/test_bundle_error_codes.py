"""Pin every validation error code, message, and check order of the bundle validators.

These tests describe the *current* behaviour of ``validate_source_artifact`` and
``_reconstruct_artifact`` so that a refactor cannot change which error a malformed
input reports. Each raise site has one case; the order tests feed inputs that are
invalid in two ways and assert which failure is reported first.
"""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from src.deployment.bundle import (
    BundleValidationError,
    _reconstruct_artifact,
    _source_hash,
    export_bundle,
    validate_source_artifact,
)
from tests.artifacts import bundle_artifact, bundle_provenance

FILL = "fill_probability"
COND = "conditional_markout_bps"


def rehash(artifact):
    artifact.pop("artifact_sha256", None)
    artifact["artifact_sha256"] = _source_hash(artifact)
    return artifact


class PinnedTestCase(unittest.TestCase):
    """Run (name, change, code, message[, hashed]) cases against the function under test.

    Subclasses implement ``trigger``; ``message=None`` pins only the code (used by the order
    cases, which care which check fires first). ``hashed=False`` skips re-hashing a mutated
    source artifact, for cases that need a stale hash.
    """

    def trigger(self, change, hashed):
        raise NotImplementedError

    def assertFails(self, call, code, message=None):
        with self.assertRaises(BundleValidationError) as caught:
            call()
        self.assertIs(type(caught.exception), BundleValidationError)
        self.assertEqual(caught.exception.code, code)
        self.assertIsNone(caught.exception.path)
        if message is not None:
            self.assertEqual(str(caught.exception), f"{code}: {message}")

    def run_cases(self, cases):
        for name, change, code, message, *rest in cases:
            with self.subTest(name):
                self.assertFails(self.trigger(change, *rest), code, message)


def widen_last(artifact):
    head = artifact["heads"][FILL]
    head["layers"][1].update(output_width=2, weights=[[2, 1], [-1, 1]], bias=[3, 3])


def widen_hidden(artifact, head_name):
    layers = artifact["heads"][head_name]["layers"]
    layers[0].update(output_width=3, weights=[[1, 2, 3], [3, -1, 2]], bias=[1, -2, 0])
    layers[1].update(input_width=3, weights=[[2], [-1], [1]])


def rescale_head(artifact, head_name):
    layers = artifact["heads"][head_name]["layers"]
    layers[0]["input_scale"] = 0.5
    layers[1]["input_scale"] = layers[0]["output_scale"]


def layer_of(artifact, head=FILL, index=0):
    return artifact["heads"][head]["layers"][index]


def descriptors_of(manifest):
    return manifest["tensor_descriptors"]


def quant_layer_of(quantization, head=FILL, index=0):
    return quantization["heads"][head]["layers"][index]


class SourceArtifactErrorTests(PinnedTestCase):
    def trigger(self, change, hashed=True):
        artifact = copy.deepcopy(bundle_artifact())
        change(artifact)
        if hashed:
            rehash(artifact)
        return lambda: validate_source_artifact(artifact)

    def test_valid_fixture_passes(self):
        self.assertEqual(validate_source_artifact(bundle_artifact()), (2, (2, 2, 1)))

    def test_every_raise_site(self):
        features = "feature names must be unique nonempty strings"
        cases = [
            (
                "schema_wrong",
                lambda a: a.update(schema_version="x"),
                "unsupported_source_schema",
                "expected fpgafin-int8-mlp-v1",
            ),
            (
                "hash_stale",
                lambda a: a.update(status="other"),
                "source_hash_mismatch",
                "source artifact hash is absent or incorrect",
                False,
            ),
            (
                "features_empty",
                lambda a: a.update(feature_names=[]),
                "invalid_feature_contract",
                features,
            ),
            (
                "features_dup",
                lambda a: a.update(feature_names=["x", "x"]),
                "invalid_feature_contract",
                features,
            ),
            (
                "features_nonstr",
                lambda a: a.update(feature_names=["x", 3]),
                "invalid_feature_contract",
                features,
            ),
            (
                "rounding",
                lambda a: a.update(rounding="floor"),
                "invalid_arithmetic",
                "unsupported input rounding rule",
            ),
            (
                "input",
                lambda a: a.update(input="float"),
                "invalid_arithmetic",
                "unsupported input representation",
            ),
            (
                "heads_set",
                lambda a: a["heads"].pop(COND),
                "invalid_head_contract",
                "the two fixed deployment heads are required",
            ),
            (
                "head_kind",
                lambda a: a["heads"][FILL].update(kind="tree"),
                "unsupported_head",
                f"{FILL} must be a dense MLP",
            ),
            (
                "no_layers",
                lambda a: a["heads"][FILL].update(layers=[]),
                "invalid_topology",
                f"{FILL} has no layers",
            ),
            (
                "layer_not_object",
                lambda a: a["heads"][FILL]["layers"].__setitem__(1, 3),
                "invalid_layer",
                f"{FILL} layer 1 is not an object",
            ),
            (
                "dims",
                lambda a: layer_of(a).update(input_width=3),
                "invalid_topology",
                f"{FILL} layer 0 dimensions are invalid",
            ),
            (
                "dims_nonpositive",
                lambda a: layer_of(a, FILL, 1).update(output_width=0),
                "invalid_topology",
                f"{FILL} layer 1 dimensions are invalid",
            ),
            (
                "weight_shape",
                lambda a: layer_of(a).update(weights=[[1, 2]]),
                "invalid_tensor_shape",
                f"{FILL} layer 0 weight shape",
            ),
            (
                "weight_range",
                lambda a: layer_of(a)["weights"][0].__setitem__(0, 128),
                "invalid_weight",
                f"{FILL} layer 0 weight range",
            ),
            (
                "weight_bool",
                lambda a: layer_of(a)["weights"][0].__setitem__(0, True),
                "invalid_weight",
                f"{FILL} layer 0 weight range",
            ),
            (
                "bias_len",
                lambda a: layer_of(a).update(bias=[1]),
                "invalid_bias",
                f"{FILL} layer 0 bias range",
            ),
            (
                "bias_range",
                lambda a: layer_of(a)["bias"].__setitem__(0, 1 << 63),
                "invalid_bias",
                f"{FILL} layer 0 bias range",
            ),
            (
                "multiplier",
                lambda a: layer_of(a).update(requant_multiplier=0),
                "invalid_requantizer",
                f"{FILL} layer 0 multiplier",
            ),
            (
                "multiplier_high",
                lambda a: layer_of(a).update(requant_multiplier=1 << 31),
                "invalid_requantizer",
                f"{FILL} layer 0 multiplier",
            ),
            (
                "shift",
                lambda a: layer_of(a).update(requant_shift=63),
                "invalid_requantizer",
                f"{FILL} layer 0 shift",
            ),
            (
                "activation",
                lambda a: layer_of(a).update(activation="identity"),
                "invalid_activation",
                f"{FILL} layer 0 activation",
            ),
            (
                "activation_last",
                lambda a: layer_of(a, FILL, 1).update(activation="relu"),
                "invalid_activation",
                f"{FILL} layer 1 activation",
            ),
            (
                "meta_accumulator",
                lambda a: layer_of(a).update(accumulator="x"),
                "invalid_arithmetic",
                f"{FILL} layer 0 metadata",
            ),
            (
                "meta_output",
                lambda a: layer_of(a).update(output="x"),
                "invalid_arithmetic",
                f"{FILL} layer 0 metadata",
            ),
            (
                "meta_mult_bits",
                lambda a: layer_of(a).update(requant_multiplier_bits=16),
                "invalid_arithmetic",
                f"{FILL} layer 0 metadata",
            ),
            (
                "meta_product_bits",
                lambda a: layer_of(a).update(requant_product_bits=64),
                "invalid_arithmetic",
                f"{FILL} layer 0 metadata",
            ),
            (
                "scale_type",
                lambda a: layer_of(a).update(input_scale="s"),
                "invalid_scale",
                "scale must be numeric",
            ),
            (
                "scale_zero",
                lambda a: layer_of(a).update(weight_scale=0),
                "invalid_scale",
                "scale must be finite and positive",
            ),
            (
                "scale_negative",
                lambda a: layer_of(a).update(output_scale=-1.0),
                "invalid_scale",
                "scale must be finite and positive",
            ),
            (
                "scale_gap",
                lambda a: layer_of(a, FILL, 1).update(input_scale=0.75),
                "scale_discontinuity",
                f"{FILL} layer 1 input scale",
            ),
            ("last_width", widen_last, "invalid_topology", f"{FILL} must have one scalar output"),
            (
                "head_output_scale",
                lambda a: a["heads"][FILL].update(output_scale=1.0),
                "scale_discontinuity",
                f"{FILL} output scale",
            ),
            (
                "topology_mismatch",
                lambda a: widen_hidden(a, COND),
                "topology_mismatch",
                "both deployment heads must have equal topology",
            ),
            (
                "input_scale_mismatch",
                lambda a: rescale_head(a, COND),
                "input_scale_mismatch",
                "both heads must share one input quantizer",
            ),
        ]
        self.run_cases(cases)

    def test_non_mapping_artifact_and_unserializable_hash(self):
        self.assertFails(
            lambda: validate_source_artifact([]),
            "unsupported_source_schema",
            "expected fpgafin-int8-mlp-v1",
        )
        artifact = copy.deepcopy(bundle_artifact())
        artifact["status"] = float("nan")
        with self.assertRaises(BundleValidationError) as caught:
            validate_source_artifact(artifact)
        self.assertEqual(caught.exception.code, "invalid_source_artifact")
        self.assertTrue(str(caught.exception).startswith("invalid_source_artifact: "))

    # -- order -------------------------------------------------------------------------

    def test_order_top_level_checks(self):
        def schema_and_hash(a):
            a["schema_version"] = "x"

        def hash_and_features(a):
            a["feature_names"] = []

        def features_and_rounding(a):
            a["feature_names"] = []
            a["rounding"] = "floor"

        def rounding_and_input(a):
            a["rounding"] = "floor"
            a["input"] = "float"

        def input_and_heads(a):
            a["input"] = "float"
            a["heads"].pop(COND)

        def heads_and_kind(a):
            a["heads"][FILL]["kind"] = "tree"
            a["heads"][COND]["kind"] = "tree"
            a["heads"]["extra"] = {}

        cases = [
            ("schema_and_hash", schema_and_hash, "unsupported_source_schema", None, False),
            ("hash_and_features", hash_and_features, "source_hash_mismatch", None, False),
            ("features_and_rounding", features_and_rounding, "invalid_feature_contract", None),
            (
                "rounding_and_input",
                rounding_and_input,
                "invalid_arithmetic",
                "unsupported input rounding rule",
            ),
            (
                "input_and_heads",
                input_and_heads,
                "invalid_arithmetic",
                "unsupported input representation",
            ),
            ("heads_and_kind", heads_and_kind, "invalid_head_contract", None),
        ]
        self.run_cases(cases)

    def test_order_within_layer(self):
        def kind_and_layers(a):
            a["heads"][FILL]["kind"] = "tree"
            a["heads"][FILL]["layers"] = []

        def metadata_vs_shape(a):
            layer_of(a).update(input_width=3, weights=[[1, 2]])

        def shape_vs_range(a):
            layer_of(a).update(weights=[[200, 1]])

        def range_vs_bias(a):
            layer_of(a)["weights"][0][0] = 200
            layer_of(a)["bias"] = [1 << 70, 0]

        def bias_vs_requant(a):
            layer_of(a)["bias"] = [1 << 70, 0]
            layer_of(a).update(requant_multiplier=0, requant_shift=99)

        def multiplier_vs_shift(a):
            layer_of(a).update(requant_multiplier=0, requant_shift=99)

        def shift_vs_activation(a):
            layer_of(a).update(requant_shift=99, activation="identity")

        def requant_vs_ranges(a):
            layer_of(a)["weights"][0][0] = 200
            layer_of(a).update(requant_multiplier=0)

        def activation_vs_metadata(a):
            layer_of(a).update(activation="identity", accumulator="x")

        def metadata_vs_scale(a):
            layer_of(a).update(accumulator="x", input_scale="s")

        def scale_keys(a):
            layer_of(a).update(input_scale=0.25, weight_scale="s", output_scale=0)

        def scale_type_vs_discontinuity(a):
            layer_of(a, FILL, 1).update(input_scale=0.75, weight_scale="s")

        cases = [
            ("kind_and_layers", kind_and_layers, "unsupported_head", None),
            (
                "metadata_vs_shape",
                metadata_vs_shape,
                "invalid_topology",
                f"{FILL} layer 0 dimensions are invalid",
            ),
            ("shape_vs_range", shape_vs_range, "invalid_tensor_shape", None),
            ("range_vs_bias", range_vs_bias, "invalid_weight", None),
            ("bias_vs_requant", bias_vs_requant, "invalid_bias", None),
            (
                "multiplier_vs_shift",
                multiplier_vs_shift,
                "invalid_requantizer",
                f"{FILL} layer 0 multiplier",
            ),
            (
                "shift_vs_activation",
                shift_vs_activation,
                "invalid_requantizer",
                f"{FILL} layer 0 shift",
            ),
            ("requant_vs_ranges", requant_vs_ranges, "invalid_weight", None),
            ("activation_vs_metadata", activation_vs_metadata, "invalid_activation", None),
            ("metadata_vs_scale", metadata_vs_scale, "invalid_arithmetic", None),
            ("scale_keys", scale_keys, "invalid_scale", "scale must be numeric"),
            ("scale_type_vs_discontinuity", scale_type_vs_discontinuity, "invalid_scale", None),
        ]
        self.run_cases(cases)

    def test_order_across_layers_and_heads(self):
        def layer_zero_before_layer_one(a):
            layer_of(a).update(activation="identity")
            layer_of(a, FILL, 1).update(output_width=0)

        def layer_zero_late_before_layer_one_early(a):
            layer_of(a).update(accumulator="x")
            a["heads"][FILL]["layers"][1] = 3

        def layer_check_before_last_width(a):
            widen_last(a)
            layer_of(a, FILL, 1)["activation"] = "relu"

        def last_width_before_output_scale(a):
            widen_last(a)
            a["heads"][FILL]["output_scale"] = 1.0

        def fill_head_before_conditional_head(a):
            layer_of(a)["weights"][0][0] = 200
            a["heads"][COND]["kind"] = "tree"

        def conditional_head_reported_by_name(a):
            layer_of(a, COND, 1).update(activation="relu")

        def head_output_scale_before_next_head(a):
            a["heads"][FILL]["output_scale"] = 1.0
            a["heads"][COND]["kind"] = "tree"

        def per_head_before_cross_head(a):
            widen_hidden(a, COND)
            a["heads"][COND]["output_scale"] = 1.0

        def topology_before_input_scale(a):
            widen_hidden(a, COND)
            rescale_head(a, COND)

        cases = [
            (
                "layer_zero_before_layer_one",
                layer_zero_before_layer_one,
                "invalid_activation",
                f"{FILL} layer 0 activation",
            ),
            (
                "layer_zero_late_before_layer_one_early",
                layer_zero_late_before_layer_one_early,
                "invalid_arithmetic",
                f"{FILL} layer 0 metadata",
            ),
            (
                "layer_check_before_last_width",
                layer_check_before_last_width,
                "invalid_activation",
                None,
            ),
            (
                "last_width_before_output_scale",
                last_width_before_output_scale,
                "invalid_topology",
                None,
            ),
            (
                "fill_head_before_conditional_head",
                fill_head_before_conditional_head,
                "invalid_weight",
                f"{FILL} layer 0 weight range",
            ),
            (
                "conditional_head_reported_by_name",
                conditional_head_reported_by_name,
                "invalid_activation",
                f"{COND} layer 1 activation",
            ),
            (
                "head_output_scale_before_next_head",
                head_output_scale_before_next_head,
                "scale_discontinuity",
                f"{FILL} output scale",
            ),
            (
                "per_head_before_cross_head",
                per_head_before_cross_head,
                "scale_discontinuity",
                f"{COND} output scale",
            ),
            ("topology_before_input_scale", topology_before_input_scale, "topology_mismatch", None),
        ]
        self.run_cases(cases)


class ReconstructErrorTests(PinnedTestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        path = Path(cls.temporary.name) / "bundle"
        export_bundle(bundle_artifact(), path, provenance=bundle_provenance())
        cls.manifest = json.loads((path / "model_manifest.json").read_bytes())
        cls.quantization = json.loads((path / "quantization.json").read_bytes())
        cls.weights = (path / "weights.bin").read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def fixture(self):
        return (
            copy.deepcopy(self.manifest),
            copy.deepcopy(self.quantization),
            bytearray(self.weights),
        )

    def trigger(self, change, hashed=True):
        manifest, quantization, weights = self.fixture()
        change(manifest, quantization, weights)
        return lambda: _reconstruct_artifact(manifest, quantization, bytes(weights))

    def pad_index(self):
        first = self.manifest["tensor_descriptors"][0]
        index = first["byte_offset"] + first["byte_length"]
        self.assertEqual(self.weights[index], 0)
        self.assertLess(index, self.manifest["tensor_descriptors"][1]["byte_offset"])
        return index

    @staticmethod
    def unreferenced(manifest, quantization, weights):
        offset = (len(weights) + 7) // 8 * 8
        weights.extend(bytes(offset - len(weights) + 1))
        manifest["tensor_descriptors"].append(
            {
                "name": "extra",
                "dtype": "int8",
                "shape": [1],
                "order": "scalar",
                "byte_offset": offset,
                "byte_length": 1,
            }
        )

    def test_valid_fixture_reconstructs(self):
        manifest, quantization, weights = self.fixture()
        artifact = _reconstruct_artifact(manifest, quantization, bytes(weights))
        self.assertEqual(artifact, bundle_artifact())

    def test_every_raise_site(self):
        pad = self.pad_index()
        first_name = self.manifest["tensor_descriptors"][0]["name"]
        last_name = self.manifest["tensor_descriptors"][-1]["name"]
        layer1_bias = f"{FILL}/layer_1/bias"
        hex16 = "binary64 scale must be a 16-digit hex string"

        def non_list(m, q, w):
            m["tensor_descriptors"] = None

        def descriptor_not_mapping(m, q, w):
            descriptors_of(m)[0] = 3

        def descriptor_name_not_str(m, q, w):
            descriptors_of(m)[0]["name"] = 3

        def duplicate(m, q, w):
            descriptors_of(m).append(copy.deepcopy(descriptors_of(m)[0]))

        def bad_dtype(m, q, w):
            descriptors_of(m)[0]["dtype"] = "float32"

        def bad_shape(m, q, w):
            descriptors_of(m)[0]["shape"] = []

        def bad_shape_value(m, q, w):
            descriptors_of(m)[0]["shape"] = [2, 0]

        def bad_range_alignment(m, q, w):
            descriptors_of(m)[0]["byte_offset"] += 1

        def bad_range_length(m, q, w):
            descriptors_of(m)[0]["byte_length"] += 1

        def bad_range_end(m, q, w):
            descriptors_of(m)[-1]["byte_offset"] += 8

        def overlap(m, q, w):
            descriptors_of(m)[1]["byte_offset"] = descriptors_of(m)[0]["byte_offset"]

        def pad_mid(m, q, w):
            w[pad] = 1

        def pad_tail(m, q, w):
            w.append(1)

        def bad_schema(m, q, w):
            q["schema_version"] = "x"

        def bad_head_order(m, q, w):
            q["head_order"] = [COND, FILL]

        def heads_missing(m, q, w):
            q["heads"] = None

        def head_layers_missing(m, q, w):
            q["heads"][COND]["layers"] = None

        def head_absent(m, q, w):
            del q["heads"][FILL]

        def layer_malformed(m, q, w):
            q["heads"][FILL]["layers"][0] = 3

        def missing_tensor(m, q, w):
            quant_layer_of(q)["weights"] = "nope"

        def weight_shape(m, q, w):
            quant_layer_of(q)["input_width"] = 3

        def bias_shape(m, q, w):
            quant_layer_of(q)["bias"] = layer1_bias

        def hex_type(m, q, w):
            quant_layer_of(q)["input_scale_binary64"] = 5

        def hex_length(m, q, w):
            quant_layer_of(q)["input_scale_binary64"] = "00"

        def hex_malformed(m, q, w):
            quant_layer_of(q)["input_scale_binary64"] = "zz" * 8

        def hex_nonpositive(m, q, w):
            quant_layer_of(q)["weight_scale_binary64"] = "0" * 16

        def hex_head_output(m, q, w):
            q["heads"][FILL]["output_scale_binary64"] = "nan?" * 4

        def source_hash(m, q, w):
            m["source_model"]["artifact_sha256"] = "0" * 64

        def final_validation(m, q, w):
            m["feature_contract"]["ordered_names"] = []
            artifact = copy.deepcopy(bundle_artifact())
            artifact["feature_names"] = []
            artifact["status"] = m["source_model"]["status"]
            m["source_model"]["artifact_sha256"] = rehash(artifact)["artifact_sha256"]

        cases = [
            (non_list, "invalid_manifest", "tensor_descriptors must be an array"),
            (descriptor_not_mapping, "invalid_tensor_descriptor", "tensor descriptor is malformed"),
            (
                descriptor_name_not_str,
                "invalid_tensor_descriptor",
                "tensor descriptor is malformed",
            ),
            (duplicate, "invalid_tensor_descriptor", f"duplicate tensor {first_name}"),
            (bad_dtype, "invalid_tensor_descriptor", "unsupported dtype float32"),
            (bad_shape, "invalid_tensor_descriptor", "invalid tensor shape"),
            (bad_shape_value, "invalid_tensor_descriptor", "invalid tensor shape"),
            (bad_range_alignment, "invalid_tensor_descriptor", f"invalid range for {first_name}"),
            (bad_range_length, "invalid_tensor_descriptor", f"invalid range for {first_name}"),
            (bad_range_end, "invalid_tensor_descriptor", f"invalid range for {last_name}"),
            (overlap, "invalid_tensor_descriptor", "tensor ranges overlap"),
            (pad_mid, "nonzero_padding", "tensor alignment padding must be zero"),
            (pad_tail, "nonzero_padding", "trailing tensor padding must be zero"),
            (bad_schema, "unsupported_quantization_schema", "expected fpgafin-quantization-v1"),
            (bad_head_order, "invalid_head_contract", "quantization head order"),
            (heads_missing, "invalid_quantization", "heads are missing"),
            (head_layers_missing, "invalid_quantization", f"{COND} layers are missing"),
            (head_absent, "invalid_quantization", f"{FILL} layers are missing"),
            (layer_malformed, "invalid_quantization", "layer metadata is malformed"),
            (missing_tensor, "missing_tensor", f"layer tensor reference missing for {FILL}"),
            (weight_shape, "invalid_tensor_shape", f"weight shape for {first_name}"),
            (bias_shape, "invalid_tensor_shape", f"bias shape for {layer1_bias}"),
            (hex_type, "invalid_scale", hex16),
            (hex_length, "invalid_scale", hex16),
            (hex_malformed, "invalid_scale", "binary64 scale is malformed"),
            (hex_nonpositive, "invalid_scale", "binary64 scale must be finite and positive"),
            (hex_head_output, "invalid_scale", "binary64 scale is malformed"),
            (
                self.unreferenced,
                "unreferenced_tensor",
                "every tensor must be referenced exactly once",
            ),
            (
                source_hash,
                "source_hash_mismatch",
                "binary tensors do not reconstruct the source artifact",
            ),
            (
                final_validation,
                "invalid_feature_contract",
                "feature names must be unique nonempty strings",
            ),
        ]
        self.run_cases(
            [(change.__name__, change, code, message) for change, code, message in cases]
        )

    # -- order -------------------------------------------------------------------------

    def test_order_descriptor_stage(self):
        first_name = self.manifest["tensor_descriptors"][0]["name"]

        def manifest_before_everything(m, q, w):
            m["tensor_descriptors"] = None
            q["schema_version"] = "x"

        def earlier_descriptor_first(m, q, w):
            descriptors_of(m)[0]["dtype"] = "float32"
            descriptors_of(m)[1] = 3

        def earlier_malformed_before_later_dtype(m, q, w):
            descriptors_of(m)[0] = 3
            descriptors_of(m)[1]["dtype"] = "float32"

        def later_malformed_after_earlier_range(m, q, w):
            descriptors_of(m)[0]["byte_length"] += 1
            descriptors_of(m)[1] = 3

        def duplicate_before_read(m, q, w):
            clone = copy.deepcopy(descriptors_of(m)[0])
            clone["dtype"] = "float32"
            descriptors_of(m).append(clone)

        def dtype_before_shape(m, q, w):
            descriptors_of(m)[0].update(dtype="float32", shape=[])

        def shape_before_range(m, q, w):
            descriptors_of(m)[0].update(shape=[], byte_offset=1)

        cases = [
            ("manifest_before_everything", manifest_before_everything, "invalid_manifest", None),
            (
                "earlier_descriptor_first",
                earlier_descriptor_first,
                "invalid_tensor_descriptor",
                "unsupported dtype float32",
            ),
            (
                "earlier_malformed_before_later_dtype",
                earlier_malformed_before_later_dtype,
                "invalid_tensor_descriptor",
                "tensor descriptor is malformed",
            ),
            (
                "later_malformed_after_earlier_range",
                later_malformed_after_earlier_range,
                "invalid_tensor_descriptor",
                f"invalid range for {first_name}",
            ),
            (
                "duplicate_before_read",
                duplicate_before_read,
                "invalid_tensor_descriptor",
                f"duplicate tensor {first_name}",
            ),
            (
                "dtype_before_shape",
                dtype_before_shape,
                "invalid_tensor_descriptor",
                "unsupported dtype float32",
            ),
            (
                "shape_before_range",
                shape_before_range,
                "invalid_tensor_descriptor",
                "invalid tensor shape",
            ),
        ]
        self.run_cases(cases)

    def test_order_padding_and_quantization_stage(self):
        pad = self.pad_index()

        def read_before_overlap(m, q, w):
            descriptors_of(m)[1]["byte_offset"] = descriptors_of(m)[0]["byte_offset"]
            descriptors_of(m)[-1]["dtype"] = "float32"

        def overlap_before_padding(m, q, w):
            descriptors_of(m)[1]["byte_offset"] = descriptors_of(m)[0]["byte_offset"]
            w[pad] = 1

        def padding_mid_before_tail(m, q, w):
            w[pad] = 1
            w.append(1)

        def padding_before_schema(m, q, w):
            w[pad] = 1
            q["schema_version"] = "x"

        def tail_before_schema(m, q, w):
            w.append(1)
            q["schema_version"] = "x"

        def schema_before_head_order(m, q, w):
            q["schema_version"] = "x"
            q["head_order"] = []

        def head_order_before_heads(m, q, w):
            q["head_order"] = []
            q["heads"] = None

        cases = [
            (
                "read_before_overlap",
                read_before_overlap,
                "invalid_tensor_descriptor",
                "unsupported dtype float32",
            ),
            (
                "overlap_before_padding",
                overlap_before_padding,
                "invalid_tensor_descriptor",
                "tensor ranges overlap",
            ),
            (
                "padding_mid_before_tail",
                padding_mid_before_tail,
                "nonzero_padding",
                "tensor alignment padding must be zero",
            ),
            ("padding_before_schema", padding_before_schema, "nonzero_padding", None),
            ("tail_before_schema", tail_before_schema, "nonzero_padding", None),
            (
                "schema_before_head_order",
                schema_before_head_order,
                "unsupported_quantization_schema",
                None,
            ),
            ("head_order_before_heads", head_order_before_heads, "invalid_head_contract", None),
        ]
        self.run_cases(cases)

    def test_order_heads_and_layers(self):
        def heads_before_layers(m, q, w):
            q["heads"] = None

        def fill_head_before_conditional(m, q, w):
            q["heads"][FILL]["layers"] = None
            q["heads"][COND]["layers"] = None

        def fill_layers_before_conditional_scale(m, q, w):
            quant_layer_of(q, COND)["input_scale_binary64"] = 5
            quant_layer_of(q, FILL)["weights"] = "nope"

        def fill_scale_before_conditional_missing(m, q, w):
            quant_layer_of(q, FILL)["input_scale_binary64"] = 5
            quant_layer_of(q, COND)["weights"] = "nope"

        def head_one_layers_before_head_two_layers(m, q, w):
            q["heads"][COND]["layers"][0] = 3
            q["heads"][FILL]["layers"][1] = 3

        def layer_zero_before_layer_one(m, q, w):
            quant_layer_of(q, FILL, 0)["weights"] = "nope"
            q["heads"][FILL]["layers"][1] = 3

        def malformed_layer_zero_before_missing_layer_one(m, q, w):
            q["heads"][FILL]["layers"][0] = 3
            quant_layer_of(q, FILL, 1)["weights"] = "nope"

        def layer_zero_scale_before_layer_one_shape(m, q, w):
            quant_layer_of(q, FILL, 0)["input_scale_binary64"] = 5
            quant_layer_of(q, FILL, 1)["input_width"] = 7

        def missing_before_shape(m, q, w):
            quant_layer_of(q)["weights"] = "nope"
            quant_layer_of(q)["input_width"] = 3

        def weight_shape_before_bias_shape(m, q, w):
            quant_layer_of(q)["input_width"] = 3
            quant_layer_of(q)["bias"] = f"{FILL}/layer_1/bias"

        def bias_shape_before_scale(m, q, w):
            quant_layer_of(q)["bias"] = f"{FILL}/layer_1/bias"
            quant_layer_of(q)["input_scale_binary64"] = 5

        def input_scale_before_weight_scale(m, q, w):
            quant_layer_of(q)["input_scale_binary64"] = "zz" * 8
            quant_layer_of(q)["weight_scale_binary64"] = 5

        def weight_scale_before_output_scale(m, q, w):
            quant_layer_of(q)["weight_scale_binary64"] = "zz" * 8
            quant_layer_of(q)["output_scale_binary64"] = 5

        def layer_scale_before_head_scale(m, q, w):
            quant_layer_of(q, FILL, 1)["output_scale_binary64"] = "zz" * 8
            q["heads"][FILL]["output_scale_binary64"] = 5

        cases = [
            (
                "heads_before_layers",
                heads_before_layers,
                "invalid_quantization",
                "heads are missing",
            ),
            (
                "fill_head_before_conditional",
                fill_head_before_conditional,
                "invalid_quantization",
                f"{FILL} layers are missing",
            ),
            (
                "fill_layers_before_conditional_scale",
                fill_layers_before_conditional_scale,
                "missing_tensor",
                f"layer tensor reference missing for {FILL}",
            ),
            (
                "fill_scale_before_conditional_missing",
                fill_scale_before_conditional_missing,
                "invalid_scale",
                "binary64 scale must be a 16-digit hex string",
            ),
            (
                "head_one_layers_before_head_two_layers",
                head_one_layers_before_head_two_layers,
                "invalid_quantization",
                "layer metadata is malformed",
            ),
            ("layer_zero_before_layer_one", layer_zero_before_layer_one, "missing_tensor", None),
            (
                "malformed_layer_zero_before_missing_layer_one",
                malformed_layer_zero_before_missing_layer_one,
                "invalid_quantization",
                "layer metadata is malformed",
            ),
            (
                "layer_zero_scale_before_layer_one_shape",
                layer_zero_scale_before_layer_one_shape,
                "invalid_scale",
                None,
            ),
            ("missing_before_shape", missing_before_shape, "missing_tensor", None),
            (
                "weight_shape_before_bias_shape",
                weight_shape_before_bias_shape,
                "invalid_tensor_shape",
                f"weight shape for {FILL}/layer_0/weights",
            ),
            (
                "bias_shape_before_scale",
                bias_shape_before_scale,
                "invalid_tensor_shape",
                f"bias shape for {FILL}/layer_1/bias",
            ),
            (
                "input_scale_before_weight_scale",
                input_scale_before_weight_scale,
                "invalid_scale",
                "binary64 scale is malformed",
            ),
            (
                "weight_scale_before_output_scale",
                weight_scale_before_output_scale,
                "invalid_scale",
                "binary64 scale is malformed",
            ),
            (
                "layer_scale_before_head_scale",
                layer_scale_before_head_scale,
                "invalid_scale",
                "binary64 scale is malformed",
            ),
        ]
        self.run_cases(cases)

    def test_order_final_checks(self):
        def scale_before_unreferenced(m, q, w):
            self.unreferenced(m, q, w)
            quant_layer_of(q)["input_scale_binary64"] = 5

        def unreferenced_before_hash(m, q, w):
            self.unreferenced(m, q, w)
            m["source_model"]["artifact_sha256"] = "0" * 64

        def hash_before_final_validation(m, q, w):
            m["feature_contract"]["ordered_names"] = []
            m["source_model"]["artifact_sha256"] = "0" * 64

        cases = [
            ("scale_before_unreferenced", scale_before_unreferenced, "invalid_scale", None),
            ("unreferenced_before_hash", unreferenced_before_hash, "unreferenced_tensor", None),
            (
                "hash_before_final_validation",
                hash_before_final_validation,
                "source_hash_mismatch",
                None,
            ),
        ]
        self.run_cases(cases)


if __name__ == "__main__":
    unittest.main()

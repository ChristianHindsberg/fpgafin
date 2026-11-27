"""Shared model-artifact builders for tests (moved out of the test modules that defined them)."""

import json
from hashlib import sha256

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import StandardScaler

from src.deployment.mlp import export_int8_student
from src.deployment.tree import export_tree_student


def bundle_artifact():
    def layer(input_width, output_width, weights, bias, activation,
              input_scale, output_scale):
        return {"input_width": input_width, "output_width": output_width,
                "weights": weights, "bias": bias,
                "input_scale": input_scale, "weight_scale": 0.125,
                "output_scale": output_scale, "requant_multiplier": 1,
                "requant_multiplier_bits": 32, "requant_shift": 0,
                "requant_product_bits": 96, "activation": activation,
                "accumulator": "signed_int64_stepwise_saturating",
                "output": "signed_int8_saturating"}

    heads = {}
    for name, sign in (("fill_probability", 1),
                       ("conditional_markout_bps", -1)):
        layers = [
            layer(2, 2, [[sign, 2], [3, -sign]], [1, -2], "relu", 0.25, 0.5),
            layer(2, 1, [[2 * sign], [-1]], [3], "identity", 0.5, 0.125),
        ]
        heads[name] = {"kind": "mlp", "layers": layers,
                       "output_scale": 0.125}
    value = {"schema_version": "fpgafin-int8-mlp-v1",
             "status": "test_fixture", "feature_names": ["x", "phase"],
             "rounding": "nearest_ties_away_from_zero",
             "input": "signed_int8_saturating", "heads": heads}
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    value["artifact_sha256"] = sha256(encoded).hexdigest()
    return value


def bundle_provenance():
    return {"model_version": "fixture-v1", "candidate_id": "dense-2-2-1",
            "feature_schema_version": "fixture-features-v1",
            "dataset_version": "fixture-data-v1", "git_commit": "abc123",
            "git_dirty": False}


WIDTH = 20


def training_data(seed=11, rows=4000):
    rng = np.random.default_rng(seed)
    x = rng.integers(-128, 128, (rows, WIDTH)).astype(float)
    fill = 1 / (1 + np.exp(-(x[:, 0] - x[:, 3]) / 50))
    markout = 0.2 * x[:, 1] - 0.1 * x[:, 7] + 0.05 * x[:, 2] * (x[:, 9] > 0)
    return x, fill, markout


def mlp_artifact():
    x, fill, markout = training_data()
    scaler = StandardScaler().fit(x)
    scaled = scaler.transform(x)
    student = {
        "kind": "student", "feature_names": [f"f{i}" for i in range(WIDTH)],
        "scaler": scaler,
        "fill_head": MLPRegressor(hidden_layer_sizes=(16, 8), random_state=1, max_iter=200,
                                  solver="lbfgs").fit(scaled, fill),
        "markout_head": MLPRegressor(hidden_layer_sizes=(16, 8), random_state=2, max_iter=200,
                                     solver="lbfgs").fit(scaled, markout),
    }
    calibration = [{"features": {"names": student["feature_names"], "vector": row.tolist()}}
                   for row in x[:500]]
    return export_int8_student(student, calibration, input_scale=1.0)


def tree_artifact():
    x, fill, markout = training_data(12)
    options = {"max_iter": 24, "max_depth": 4, "max_leaf_nodes": 16, "random_state": 0}
    return export_tree_student(HistGradientBoostingRegressor(**options).fit(x, fill),
                               HistGradientBoostingRegressor(**options).fit(x, markout),
                               [f"f{i}" for i in range(WIDTH)], fill_scale=1 / 127,
                               markout_scale=0.25)


def protection_tree_artifact():
    """A second tree for the tree slot: head 0 a toxic-flow score, as itch_protection's."""
    x, _, markout = training_data(15)
    toxic = 1 / (1 + np.exp(-(x[:, 2] + x[:, 5] - x[:, 8]) / 40))
    options = {"max_iter": 16, "max_depth": 4, "max_leaf_nodes": 16, "learning_rate": 0.2,
               "random_state": 1}
    return export_tree_student(HistGradientBoostingRegressor(**options).fit(x, toxic),
                               HistGradientBoostingRegressor(**options).fit(
                                   x, (markout > 0).astype(float)),
                               [f"f{i}" for i in range(WIDTH)], fill_scale=1 / 127,
                               markout_scale=1 / 127, status="protection_research_model")

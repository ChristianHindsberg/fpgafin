"""Load the frozen protection model inputs (shared by the protection commands)."""

from pathlib import Path

from ._run_info import read_json


def load_frozen_protection(policy_path, frozen_dir):
    """(feature shifts, tree-int8 artifact, tree threshold) of the frozen protection model."""
    shifts = read_json(policy_path)["feature_shifts"]
    artifact = read_json(Path(frozen_dir) / "protection-tree-int8.json")
    threshold = read_json(Path(frozen_dir) / "report.json")["thresholds"]["tree_int8"]
    return shifts, artifact, threshold

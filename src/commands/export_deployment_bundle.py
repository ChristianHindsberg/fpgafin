"""Export one immutable FPGA deployment bundle from a frozen INT8 artifact."""

import argparse
import json
from pathlib import Path

from ..deployment.bundle import export_bundle
from ._run_info import read_json


def run(artifact_path, output, *, model_version, candidate_id,
        feature_schema_version, dataset_version, git_commit, git_dirty=False):
    artifact_file = Path(artifact_path)
    try:
        artifact = read_json(artifact_file)
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read INT8 artifact {artifact_file}: {error}") from error
    summary = export_bundle(
        artifact, output,
        provenance={"model_version": model_version, "candidate_id": candidate_id,
                    "feature_schema_version": feature_schema_version,
                    "dataset_version": dataset_version, "git_commit": git_commit,
                    "git_dirty": git_dirty})
    return {"bundle_path": str(summary.path),
            "bundle_sha256": summary.bundle_sha256,
            "source_artifact_sha256": summary.source_artifact_sha256,
            "golden_examples": summary.examples,
            "input_features": summary.input_features,
            "topology": list(summary.topology)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", required=True,
                        help="fpgafin-int8-mlp-v1 JSON artifact")
    parser.add_argument("--output", required=True,
                        help="new immutable bundle directory")
    parser.add_argument("--model-version", required=True)
    parser.add_argument("--candidate-id", required=True)
    parser.add_argument("--feature-schema-version", required=True)
    parser.add_argument("--dataset-version", required=True)
    parser.add_argument("--git-commit", required=True)
    parser.add_argument("--git-dirty", action="store_true")
    arguments = parser.parse_args()
    result = run(arguments.artifact, arguments.output,
                 model_version=arguments.model_version,
                 candidate_id=arguments.candidate_id,
                 feature_schema_version=arguments.feature_schema_version,
                 dataset_version=arguments.dataset_version,
                 git_commit=arguments.git_commit, git_dirty=arguments.git_dirty)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

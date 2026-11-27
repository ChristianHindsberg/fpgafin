"""Generate an artifact-bound two-head INT8 SystemVerilog wrapper."""

import argparse
import json
from pathlib import Path

from ..hardware.mlp_rtl import int8_student_golden_vectors, render_int8_student_rtl
from ._run_info import read_json


def run(artifact_path, output_path, module_name="fpgafin_provisional_student",
        vectors_output=None):
    artifact_path = Path(artifact_path)
    output_path = Path(output_path)
    artifact = read_json(artifact_path)
    rendered = render_int8_student_rtl(artifact, module_name)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(rendered)
    if vectors_output is not None:
        vectors_output = Path(vectors_output)
        vectors_output.parent.mkdir(parents=True, exist_ok=True)
        vectors_output.write_text(json.dumps(
            int8_student_golden_vectors(artifact), indent=2, sort_keys=True) + "\n")
    return {"artifact_sha256": artifact["artifact_sha256"],
            "module_name": module_name, "output": str(output_path),
            "vectors_output": str(vectors_output) if vectors_output else None}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--module-name", default="fpgafin_provisional_student")
    parser.add_argument("--vectors-output", type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(run(args.artifact, args.output, args.module_name,
                         args.vectors_output), sort_keys=True))


if __name__ == "__main__":
    main()

"""Record exactly which inputs and generated artifacts a Nexys build used.

build.tcl writes sources.txt (every RTL/XDC file it read), tool_version.txt,
and part.txt into the output directory; this script hashes those inputs plus
the build scripts and the outputs, so the source list lives in one place.
ooc.tcl (design ``ooc-<core>``) writes the same files plus timing_summary.txt,
whose core, top, period and achievable period go into the manifest, and for
the model cores generated_dir.txt (rtl/generated or GENERATED_DIR).
"""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD_INPUTS = (
    "boards/nexys_a7/build.sh",
    "boards/nexys_a7/build.tcl",
    "boards/nexys_a7/vivado_env.sh",
    "boards/nexys_a7/program_bitstream.tcl",
    "config/devices/nexys-a7-100t.json",
    "artifacts/fpgafin-smoke-bundle/model_manifest.json",
)
OUTPUTS = (
    "timing_route.rpt", "utilization_route.rpt", "drc_route.rpt",
    "power_route.rpt", "vivado.log",
)
DESIGNS = ("led", "uart", "model", "eth", "uart_itch")
# Out-of-context block builds (ooc.tcl), named ooc-<core> on the build.sh line.
OOC_CORES = ("tree", "pipelined", "serial", "book", "parser", "risk-gate", "engine")
OOC_INPUTS = (
    "boards/nexys_a7/build.sh",
    "boards/nexys_a7/ooc.tcl",
    "boards/nexys_a7/vivado_env.sh",
)
OOC_OUTPUTS = OUTPUTS + ("utilization_synth.rpt", "timing_summary.txt", "ooc_clock.xdc")


def hash_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _text(path: Path):
    return path.read_text().strip() if path.is_file() else None


def _summary(out_dir: Path) -> dict:
    """timing_summary.txt as a dict of strings (``key value`` per line)."""
    text = _text(out_dir / "timing_summary.txt") or ""
    return dict(line.split(maxsplit=1) for line in text.splitlines() if len(line.split()) == 2)


def _float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _generated(directory: str) -> dict:
    """Where the model cores came from (build.tcl or ooc.tcl generated_dir).

    ``tree_role`` is absent from ``fpgafin_itch_models.json`` for the posting
    tree of ``rtl/generated``; ``generate_itch_rtl --tree-artifact`` records it.
    """
    models_path = ROOT / directory / "fpgafin_itch_models.json"
    entry = {"path": directory, "models_json_sha256": None, "tree_role": None,
             "tree_artifact_sha256": None, "mlp_artifact_sha256": None}
    if models_path.is_file():
        models = json.loads(models_path.read_text(encoding="utf-8"))
        entry.update({"models_json_sha256": hash_file(models_path),
                      "tree_role": models.get("tree_role", "posting"),
                      "tree_artifact_sha256": models.get("tree_artifact_sha256"),
                      "mlp_artifact_sha256": models.get("mlp_artifact_sha256")})
    return entry


def manifest(out_dir: Path, design: str = "led") -> dict:
    core = design.removeprefix("ooc-") if design.startswith("ooc-") else None
    if design not in DESIGNS and core not in OOC_CORES:
        raise ValueError(f"unknown design {design!r}")
    sources_file = out_dir / "sources.txt"
    if not sources_file.is_file():
        raise FileNotFoundError(f"{sources_file} missing; run build.sh first")
    sources = [line.strip() for line in sources_file.read_text().splitlines() if line.strip()]
    inputs = list(OOC_INPUTS if core else BUILD_INPUTS) + sources
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
        text=True, check=True,
    ).stdout.strip()
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout
    outputs = OOC_OUTPUTS if core else (f"fpgafin_nexys_{design}.bit",) + OUTPUTS
    result = {
        "schema_version": "nexys-a7-build-v2",
        "evidence_label": "provisional-smoke-hardware",
        "stage": f"{design}-out-of-context" if core else f"{design}-proof-build",
        "git_commit": revision,
        "git_tracked_dirty": bool(status.strip()),
        "part": _text(out_dir / "part.txt"),
        "vivado_version": _text(out_dir / "tool_version.txt"),
        "digilent_xdc_commit": "00a3404901f35aa9567b01ecb3f2c233b6efe9f4",
        "inputs_sha256": {name: hash_file(ROOT / name) for name in inputs},
        "outputs_sha256": {
            name: hash_file(out_dir / name) for name in outputs if (out_dir / name).is_file()
        },
        "board_revision": None,
        "programming_observed": False,
    }
    # build.tcl (eth, uart_itch) and ooc.tcl (tree, pipelined, serial) write
    # generated_dir.txt: rtl/generated or a GENERATED_DIR such as the T69 saving tree.
    generated = _text(out_dir / "generated_dir.txt")
    if generated is not None:
        result["generated_dir"] = _generated(generated)
    if core:
        # No bitstream: the block is placed and routed alone, without I/O.
        summary = _summary(out_dir)
        result.update({
            "core": core,
            "top": summary.get("top"),
            "period_ns": _float(summary.get("period_ns")),
            "wns_ns": _float(summary.get("wns_ns")),
            "whs_ns": _float(summary.get("whs_ns")),
            # Period minus WNS: the achievable period at this placement, not an Fmax.
            "achievable_period_ns": _float(summary.get("achievable_period_ns")),
        })
        del result["board_revision"], result["programming_observed"]
    utilization = out_dir / "utilization_route.rpt"
    timing = out_dir / "timing_route.rpt"
    if utilization.is_file() and timing.is_file():
        sys.path.insert(0, str(ROOT))
        from src.hardware.vivado_report import parse_reports
        result["routed_report"] = parse_reports(
            utilization.read_text(), timing.read_text(), core=core,
            period_ns=result.get("period_ns"), vivado_version=result["vivado_version"])
    return result


if __name__ == "__main__":
    target = Path(sys.argv[1]).resolve()
    design = sys.argv[2] if len(sys.argv) > 2 else "led"
    (target / "manifest.json").write_text(
        json.dumps(manifest(target, design), indent=2, sort_keys=True) + "\n"
    )

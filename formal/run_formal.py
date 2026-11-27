"""Run the formal jobs without SymbiYosys: yosys + yosys-smtbmc directly.

Each job runs BMC to ``depth``, k-induction with the same depth, and a cover
run, as listed in the job's modes. Exit status is nonzero when any job fails or a tool is
missing (``--skip-missing`` turns a missing tool into exit 0 with a SKIP line
that names the tool, for scripts/check.sh). ``--deployed`` adds the slow
jobs (deployed widths, and the fixed-delay decision bound). ``--solver``
picks the SMT solver; ``auto`` (the default) uses yices when ``yices-smt2`` is
on PATH and z3 otherwise, so CI can run the proofs with either. The solver,
its version, the yosys version, and each run's depth, induction length and
time are printed.

Usage: ``python formal/run_formal.py [--skip-missing] [--deployed]
[--solver {auto,yices,z3}] [--job NAME ...] [--list]``.
"""

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REDUCED = {"SHARE_BITS": 6, "PRICE_BITS": 6, "POSITION_BITS": 10,
           "TOKEN_BITS": 3, "RATE_BURST": 2, "RATE_PERIOD": 4}
GATE = ["rtl/risk_gate.sv", "formal/risk_gate_props.sv"]
# read_verilog has no unpacked-array ports. The engines are read with their
# two model-result ports declared packed (same bits, same element order for
# the variable index); every other line is the file as committed. Each pattern
# must occur exactly once, so a changed declaration fails the job instead of
# silently reading a different file (tests/test_formal_smoke.py checks this).
PACKED_MODEL_PORTS = (
    ("input  logic signed [7:0] model_fill [0:2],",
     "input  logic signed [0:2][7:0] model_fill,"),
    ("input  logic signed [7:0] model_markout [0:2],",
     "input  logic signed [0:2][7:0] model_markout,"),
)
# read_verilog also has no ``return`` in functions: assign the function name.
ETH_ENGINE_REWRITES = PACKED_MODEL_PORTS + (
    ("    return {request[at + 3], request[at + 2], request[at + 1], request[at]};",
     "    le32 = {request[at + 3], request[at + 2], request[at + 1], request[at]};"),
    ("    return {request[at + 5], request[at + 4],",
     "    le48 = {request[at + 5], request[at + 4],"),
)
ITCH_ENGINE_REWRITES = PACKED_MODEL_PORTS + (
    # The engine declares raw as a net (Icarus 12.0); the packed form keeps it one.
    ("  wire signed [63:0] raw [0:19];", "  wire signed [0:19][63:0] raw;"),
    ("    if (x[63]) return rounded > 64'd128", "    if (x[63]) quantize = rounded > 64'd128"),
    ("    return rounded > 64'd127", "    else quantize = rounded > 64'd127"),
)
# The wrapper instantiates risk_gate, so each risk_gate job also checks the
# properties inside rtl/risk_gate.sv. "deployed" jobs use the widths of
# rtl/itch_decision_engine.sv and boards/nexys_a7/eth_engine.sv (32/32/40/8 bit
# defaults, RATE_BURST 16); they run only with --deployed. "defines" are
# passed to read_verilog; RISK_GATE_COMPOSED turns the gate's report and
# configuration assumptions into obligations of the enclosing design.
GATE_JOB = {"sources": GATE, "top": "risk_gate_props"}
ITCH_JOB = {
    "sources": ["rtl/risk_gate.sv", "rtl/itch_decision_engine.sv", "formal/itch_stubs.sv",
                "formal/itch_decision_props.sv"],
    "defines": ("RISK_GATE_COMPOSED",),
    "rewrites": {"rtl/itch_decision_engine.sv": ITCH_ENGINE_REWRITES},
    "top": "itch_decision_props",
    "flatten": True,
    "depth": 10,
    "cover_depth": 16,
    "modes": ("bmc", "prove", "cover"),
}
JOBS = {
    "risk_gate": {
        **GATE_JOB,
        "params": REDUCED,
        "depth": 12,
        "modes": ("bmc", "prove", "cover"),
    },
    "risk_gate_rate5000": {
        **GATE_JOB,
        "params": {**REDUCED, "RATE_PERIOD": 5000},
        "depth": 4,  # the counter-form window invariant is 1-inductive
        "modes": ("bmc", "prove"),
    },
    "eth_report_composition": {
        "sources": ["rtl/risk_gate.sv", "boards/nexys_a7/eth_engine.sv",
                    "formal/eth_report_props.sv"],
        "defines": ("RISK_GATE_COMPOSED", "RISK_GATE_COVER_REPORTS"),
        "rewrites": {"boards/nexys_a7/eth_engine.sv": ETH_ENGINE_REWRITES},
        "top": "eth_report_props",
        "flatten": True,
        "extra": "memory_map; opt -fast",
        "depth": 6,
        "cover_depth": 24,  # configure, arm, infer, accept, report: about 16 cycles
        "modes": ("bmc", "prove", "cover"),
    },
    "itch_decision_bound": {
        **ITCH_JOB,
        "params": {"MODEL_DELAY": 0, "MAX_DELAY": 2047},
    },
    "itch_decision_bound_tree": {
        **ITCH_JOB,
        "params": {"MODEL_DELAY": 3},
        "deployed": True,  # slow (about 90 s); the free-delay job above covers delay 3
    },
    "risk_gate_deployed": {
        **GATE_JOB,
        "params": {"RATE_BURST": 16, "RATE_PERIOD": 20},
        "depth": 24,  # the sliding-window form needs k >= RATE_PERIOD
        "modes": ("bmc", "prove", "cover"),
        "deployed": True,
    },
    "risk_gate_deployed_rate5000": {
        **GATE_JOB,
        "params": {"RATE_BURST": 16, "RATE_PERIOD": 5000},
        "depth": 4,
        "modes": ("bmc", "prove"),
        "deployed": True,
    },
}


def smtbmc_command():
    exe = shutil.which("yosys-smtbmc")
    script = Path(exe).with_name("yosys-smtbmc-script.py") if exe else None
    if script and script.exists():
        python = Path(exe).with_name("python.exe")
        return [str(python if python.exists() else sys.executable), str(script)]
    return [exe] if exe else None


SOLVER_BINARIES = {"yices": "yices-smt2", "z3": "z3"}


def choose_solver(requested, which=shutil.which):
    """Return (solver, None) or (None, reason) for --solver auto|yices|z3."""
    if requested == "auto":
        for solver in ("yices", "z3"):
            if which(SOLVER_BINARIES[solver]):
                return solver, None
        return None, "neither yices-smt2 nor z3 found"
    if requested not in SOLVER_BINARIES:
        return None, f"unknown solver {requested!r}"
    if not which(SOLVER_BINARIES[requested]):
        return None, f"{SOLVER_BINARIES[requested]} not found"
    return requested, None


def tool_version(command):
    try:
        out = subprocess.run(command, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    lines = (out.stdout or out.stderr).strip().splitlines()
    return lines[0].strip() if lines else "unknown"


def rewritten_source(source, rewrites):
    """Return the text of ``source`` with each (old, new) applied exactly once."""
    text = (ROOT / source).read_text(encoding="utf-8")
    for old, new in rewrites:
        count = text.count(old)
        if count != 1:
            raise ValueError(f"{source}: expected one {old!r}, found {count}")
        text = text.replace(old, new)
    return text


def yosys_script(name, job, directory):
    smt = Path(directory) / f"{name}.smt2"
    defines = " ".join(f"-D{define}" for define in job.get("defines", ()))
    paths = []
    for source in job["sources"]:
        rewrites = job.get("rewrites", {}).get(source)
        if rewrites:
            path = Path(directory) / Path(source).name
            path.write_text(rewritten_source(source, rewrites), encoding="utf-8", newline="\n")
            paths.append(path)
        else:
            paths.append(ROOT / source)
    reads = "; ".join(f"read_verilog -sv -formal {defines} {path}" for path in paths)
    params = " ".join(f"-set {key} {value}" for key, value in job.get("params", {}).items())
    chparam = f"chparam {params} {job['top']}; " if params else ""
    flatten = "-flatten " if job.get("flatten") else ""
    extra = f"{job['extra']}; " if job.get("extra") else ""
    script = (f"{reads}; {chparam}prep {flatten}-top {job['top']}; {extra}"
              f"async2sync; dffunmap; write_smt2 -wires {smt}")
    return script, smt


def run_job(name, job, smtbmc, solver):
    with tempfile.TemporaryDirectory() as directory:
        script, smt = yosys_script(name, job, directory)
        subprocess.run(["yosys", "-q", "-p", script], check=True)
        results = {}
        flagsets = {"bmc": [], "prove": ["-i"], "cover": ["-c"]}
        for mode in job["modes"]:
            depth = job.get("cover_depth", min(job["depth"], 12)) if mode == "cover" \
                else job["depth"]
            started = time.monotonic()
            out = subprocess.run(smtbmc + ["-s", solver, *flagsets[mode], "-t", str(depth),
                                           str(smt)], capture_output=True, text=True)
            seconds = time.monotonic() - started
            passed = out.returncode == 0 and "Status: PASSED" in out.stdout
            if mode == "cover":
                passed = passed and "Reached cover statement" in out.stdout
            note = ""
            if mode == "prove" and passed:
                tried = re.findall(r"Trying induction in step (\d+)", out.stdout)
                note = f" (induction k={depth - int(tried[-1])})" if tried else ""
            results[mode] = (passed, depth, seconds, note)
            if not passed:
                print(out.stdout[-3000:])
        return results


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--skip-missing", action="store_true")
    parser.add_argument("--deployed", action="store_true")
    parser.add_argument("--solver", choices=("auto", "yices", "z3"), default="auto")
    parser.add_argument("--job", action="append", choices=sorted(JOBS),
                        help="run only this job (repeatable; implies its deployed flag)")
    parser.add_argument("--list", action="store_true", help="list the jobs and exit")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.list:
        for name, job in JOBS.items():
            kind = "deployed" if job.get("deployed") else "default"
            print(f"{name}: {kind}, depth {job['depth']}, {', '.join(job['modes'])}")
        return 0
    missing = [tool for tool in ("yosys", "yosys-smtbmc") if not shutil.which(tool)]
    solver, reason = choose_solver(args.solver)
    if reason:
        missing.append(reason)
    smtbmc = smtbmc_command()
    if missing or not smtbmc:
        print(f"SKIP formal: {'; '.join(missing) or 'yosys-smtbmc not runnable'}")
        return 0 if args.skip_missing else 2
    print(f"formal solver: {solver} ({tool_version([SOLVER_BINARIES[solver], '--version'])})")
    print(f"formal yosys: {tool_version(['yosys', '-V'])}")
    selected = args.job or [name for name, job in JOBS.items()
                            if args.deployed or not job.get("deployed")]
    failed = False
    for name in selected:
        job = JOBS[name]
        results = run_job(name, job, smtbmc, solver)
        for mode, (passed, depth, seconds, note) in results.items():
            print(f"{'PASS' if passed else 'FAIL'} formal {name} {mode} depth {depth}{note} "
                  f"solver {solver} {seconds:.1f}s", flush=True)
            failed |= not passed
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

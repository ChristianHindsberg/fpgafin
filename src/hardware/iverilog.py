"""Run RTL under iverilog: a scratch directory per simulation and the compile-and-run step.

``sim_directory`` gives one scratch directory per simulation and keeps it when
``FPGAFIN_KEEP_SIM`` is set. ``simulate`` compiles the sources with ``iverilog -g2012`` and
runs the result with ``vvp -n``, both inside ``root``. Shared by the RTL tests and by
``hardware/book_sim.py``.
"""

import contextlib
import os
import subprocess
import tempfile
from pathlib import Path


@contextlib.contextmanager
def sim_directory():
    """A scratch directory for one simulation, kept when ``FPGAFIN_KEEP_SIM`` is set."""
    if os.environ.get("FPGAFIN_KEEP_SIM"):
        directory = tempfile.mkdtemp(prefix="fpgafin-sim-")
        print(f"FPGAFIN_KEEP_SIM: simulation kept in {directory}")
        yield directory
    else:
        with tempfile.TemporaryDirectory() as directory:
            yield directory


def simulate(root, sources, *, top=None, wall=False, check=False, timeout=None):
    """Compile ``sources`` in ``root`` and run the simulation; return vvp's result.

    A compile error raises AssertionError with the compiler output. ``check`` also raises on
    a nonzero vvp exit; otherwise the caller inspects ``returncode`` and ``stdout``.
    """
    command = ["iverilog", "-g2012", *(["-Wall"] if wall else []),
               *(["-s", top] if top else []), "-o", "sim.vvp", *map(str, sources)]
    compiled = subprocess.run(command, cwd=Path(root), capture_output=True, text=True)
    if compiled.returncode != 0:
        raise AssertionError(f"iverilog failed:\n{compiled.stdout}{compiled.stderr}")
    return subprocess.run(["vvp", "-n", "sim.vvp"], cwd=Path(root), capture_output=True,
                          text=True, check=check, timeout=timeout)

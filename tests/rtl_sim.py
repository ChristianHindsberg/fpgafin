"""Shared iverilog helpers for the RTL simulation tests.

Not a test module. ``requires_iverilog`` skips a test (naming the missing tools) when
``iverilog`` or ``vvp`` is not on PATH. ``sim_directory`` and ``simulate`` live in
``src/hardware/iverilog.py`` and are re-exported here.
"""

import shutil
import unittest

from src.hardware.iverilog import sim_directory, simulate

__all__ = ["IVERILOG", "VVP", "requires_iverilog", "sim_directory", "simulate"]

IVERILOG = shutil.which("iverilog")
VVP = shutil.which("vvp")
requires_iverilog = unittest.skipUnless(IVERILOG and VVP, "iverilog and vvp are required")

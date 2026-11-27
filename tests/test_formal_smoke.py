"""formal/run_formal.py: solver choice, source rewrites, and prove-or-skip behaviour.

The full proof set runs in scripts/check.sh (``run_formal.py --skip-missing``);
here one fast job runs with each solver that is installed, and a run with the
tools hidden from PATH must skip with a named reason.
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "formal" / "run_formal.py"
SPEC = importlib.util.spec_from_file_location("run_formal", SCRIPT)
run_formal = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(run_formal)

FAST_JOB = "risk_gate_rate5000"


def which_from(available):
    return lambda name: f"/bin/{name}" if name in available else None


def run(*args, env=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True,
                          text=True, cwd=ROOT, env=env, timeout=1800)


class SolverChoiceTests(unittest.TestCase):
    def test_auto_prefers_yices_then_z3(self):
        both = which_from({"yices-smt2", "z3"})
        self.assertEqual(run_formal.choose_solver("auto", both), ("yices", None))
        self.assertEqual(run_formal.choose_solver("auto", which_from({"z3"})), ("z3", None))
        solver, reason = run_formal.choose_solver("auto", which_from(set()))
        self.assertIsNone(solver)
        self.assertIn("yices-smt2", reason)
        self.assertIn("z3", reason)

    def test_explicit_solver_must_be_installed(self):
        self.assertEqual(run_formal.choose_solver("z3", which_from({"z3"})), ("z3", None))
        self.assertEqual(run_formal.choose_solver("z3", which_from({"yices-smt2"})),
                         (None, "z3 not found"))
        self.assertEqual(run_formal.choose_solver("yices", which_from({"z3"})),
                         (None, "yices-smt2 not found"))

    def test_command_line_accepts_both_solvers(self):
        for solver in ("auto", "yices", "z3"):
            self.assertEqual(run_formal.parse_args(["--solver", solver]).solver, solver)
        with self.assertRaises(SystemExit):
            run_formal.parse_args(["--solver", "cvc5"])


class JobDefinitionTests(unittest.TestCase):
    def test_sources_exist(self):
        for name, job in run_formal.JOBS.items():
            for source in job["sources"]:
                self.assertTrue((ROOT / source).is_file(), f"{name}: {source}")

    def test_rewrites_match_the_committed_sources_exactly_once(self):
        # The engines are read with a few declarations rewritten for the yosys
        # front end. A changed declaration must fail here, not silently read a
        # different design; and nothing but the rewritten lines may change.
        for name, job in run_formal.JOBS.items():
            for source, rewrites in job.get("rewrites", {}).items():
                self.assertIn(source, job["sources"], name)
                original = (ROOT / source).read_text(encoding="utf-8").splitlines()
                rewritten = run_formal.rewritten_source(source, rewrites).splitlines()
                self.assertEqual(len(original), len(rewritten), f"{name}: {source}")
                changed = [i for i, (a, b) in enumerate(zip(original, rewritten)) if a != b]
                self.assertEqual(len(changed), len(rewrites), f"{name}: {source}")

    def test_rewrite_mismatch_is_an_error(self):
        with self.assertRaises(ValueError):
            run_formal.rewritten_source("rtl/risk_gate.sv", (("no such text", "x"),))

    def test_engines_are_composed_with_the_gate_assumptions_as_obligations(self):
        for name in ("eth_report_composition", "itch_decision_bound"):
            self.assertIn("RISK_GATE_COMPOSED", run_formal.JOBS[name]["defines"])
        self.assertIn("boards/nexys_a7/eth_engine.sv",
                      run_formal.JOBS["eth_report_composition"]["sources"])


class ProveOrSkipTests(unittest.TestCase):
    def check_proves_or_skips(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = result.stdout.splitlines()
        skips = [line for line in lines if line.startswith("SKIP formal:")]
        if skips:
            self.assertTrue(skips[0].removeprefix("SKIP formal:").strip(), "unnamed reason")
            return None
        results = [line for line in lines if line.startswith(("PASS formal", "FAIL formal"))]
        self.assertTrue(results, result.stdout)
        self.assertTrue(all(line.startswith("PASS") for line in results), result.stdout)
        self.assertTrue(any(line.startswith("formal solver: ") for line in lines))
        return results

    def test_skip_missing_proves_or_skips(self):
        results = self.check_proves_or_skips(run("--skip-missing", "--job", FAST_JOB))
        if results is None:
            self.skipTest("formal tools not installed")

    def test_z3_path_runs_when_z3_is_installed(self):
        if not shutil.which("z3"):
            self.skipTest("z3 not installed")
        results = self.check_proves_or_skips(
            run("--skip-missing", "--solver", "z3", "--job", FAST_JOB))
        if results is None:
            self.skipTest("yosys or yosys-smtbmc not installed")
        self.assertTrue(all(" solver z3 " in line for line in results), results)

    def test_missing_tools_skip_with_a_named_reason(self):
        env = dict(os.environ, PATH=str(Path(sys.executable).parent))
        if shutil.which("yosys", path=env["PATH"]):
            self.skipTest("yosys sits next to the Python interpreter")
        skipped = run("--skip-missing", env=env)
        self.assertEqual(skipped.returncode, 0, skipped.stdout + skipped.stderr)
        self.assertRegex(skipped.stdout, r"SKIP formal: .*yosys")
        self.assertEqual(run(env=env).returncode, 2)


if __name__ == "__main__":
    unittest.main()

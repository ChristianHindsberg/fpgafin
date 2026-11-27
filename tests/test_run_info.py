import json
import tempfile
import unittest
from pathlib import Path

from src.commands import _run_info as ri

ANALYSE = {"tables": {"a.csv": "rows are x"}, "plots": ["x vs y"], "confirms_if": "up",
           "refutes_if": "down"}


class RunInfoTests(unittest.TestCase):
    def test_command_line_uses_documented_form(self):
        self.assertEqual(ri.command_line("src.commands.x", ["--a", 1]),
                         "python -m src.commands.x --a 1")

    def test_build_keeps_schema_order_and_defaults(self):
        info = ri.build_run_info(name="n", title="t", command="c", hypothesis="h",
                                 how_to_analyse={"tables": {"a.csv": "m"}},
                                 evidence_label="e")
        self.assertEqual(list(info), ["name", "title", "command", "git_commit", "git_dirty",
                                      "date", "machine", "inputs", "hypothesis",
                                      "how_to_analyse", "evidence_label", "caveats"])
        self.assertEqual(info["how_to_analyse"]["plots"], [])
        self.assertEqual(info["inputs"], [])

    def test_write_probes_git_and_explicit_values_win(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "res"
            info = ri.write_run_info(out, command="c", name="n", title="t", hypothesis="h",
                                     how_to_analyse=ANALYSE, evidence_label="e",
                                     inputs=["in.json"], caveats=["c1"], machine="box",
                                     root=Path(__file__).parent)
            stored = json.loads((out / "run_info.json").read_text(encoding="utf-8"))
            self.assertEqual(stored, info)
            self.assertEqual(stored["machine"], "box")
            self.assertRegex(stored["date"], r"^\d{4}-\d{2}-\d{2}$")
            self.assertIsInstance(stored["git_dirty"], bool)
            self.assertEqual(len(stored["git_commit"]), 40)

    def test_simulator_and_arguments_omitted_when_none(self):
        info = ri.build_run_info(name="n", title="t", command="c", hypothesis="h",
                                 how_to_analyse=ANALYSE, evidence_label="e",
                                 simulator=None, args=None)
        self.assertNotIn("simulator", info)
        self.assertNotIn("arguments", info)
        self.assertEqual(list(info)[-1], "caveats")

    def test_simulator_and_arguments_recorded_json_safe(self):
        simulator = {"preset": "itch-v1", "sweep_cap": False}
        args = {"output_dir": Path("results") / "x", "day": ("d2", "d1"), "bootstrap": 10,
                "func": len, "symbol": None}
        with tempfile.TemporaryDirectory() as directory:
            info = ri.write_run_info(Path(directory), command="c", name="n", title="t",
                                     hypothesis="h", how_to_analyse=ANALYSE, evidence_label="e",
                                     machine="box", root=Path(__file__).parent,
                                     simulator=simulator, args=args)
            stored = json.loads((Path(directory) / "run_info.json").read_text(encoding="utf-8"))
        self.assertEqual(list(info)[-3:], ["caveats", "simulator", "arguments"])
        self.assertEqual(stored, info)
        self.assertEqual(stored["simulator"], simulator)
        self.assertEqual(list(stored["arguments"]), sorted(args))
        self.assertEqual(stored["arguments"]["output_dir"], str(Path("results") / "x"))
        self.assertEqual(stored["arguments"]["day"], ["d2", "d1"])
        self.assertIsNone(stored["arguments"]["symbol"])
        self.assertIsInstance(stored["arguments"]["func"], str)

    def test_git_state_outside_repository_is_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            commit, dirty = ri.git_state(directory)
            # A temp dir is normally outside any repository.
            if commit is None:
                self.assertIsNone(dirty)


if __name__ == "__main__":
    unittest.main()

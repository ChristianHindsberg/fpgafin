"""The saving tree in the board's tree slot (T71): cores, host check, system simulation."""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from src.commands._run_info import file_sha256
from src.commands.generate_itch_rtl import generate as generate_itch
from src.commands.saving_board_rtl import CORE_MODULE, ENGINE_RULE, generate
from src.deployment.mlp import integer_student_batch
from src.hardware import eth_protocol as eth
from src.hardware.system_sim import compare_decisions, run_system, tree_heads
from src.hardware.tree_rtl import render_single_head_tree_rtl
from src.research.must_complete_saving import saving_tree_score
from tests.artifacts import WIDTH, mlp_artifact, tree_artifact
from tests.rtl_sim import requires_iverilog
from tests.test_saving_tree_rtl import saving_artifact

ROOT = Path(__file__).resolve().parents[1]
# Generated from the canonical MLP and the frozen T65 tree (results/ is not in Git).
REAL_DIR = ROOT / "results" / "t71-saving-board-rtl"
T69_DIR = ROOT / "results" / "t69-saving-tree-rtl"
SHA = "cd" * 32


def board_cores(root, saving=None):
    """Write the saving board cores for the synthetic MLP into ``root/cores``."""
    mlp, saving = mlp_artifact(), saving or saving_artifact()
    (root / "artifacts").mkdir(parents=True, exist_ok=True)
    (root / "artifacts" / "mlp-int8.json").write_text(json.dumps(mlp))
    (root / "saving-tree-int8.json").write_text(json.dumps(saving))
    description = generate(mlp, saving, root / "cores",
                           source_sha256=file_sha256(root / "saving-tree-int8.json"))
    return mlp, saving, description


class SavingBoardCoreTests(unittest.TestCase):
    def test_cores_description_and_unchanged_mlp_cores(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mlp, saving, description = board_cores(root)
            generate_itch(mlp, tree_artifact(), root / "posting")
            files = {name: (root / "cores" / f"fpgafin_itch_{name}.sv").read_text()
                     for name in ("serial", "pipelined", "tree")}
            posting = {name: (root / "posting" / f"fpgafin_itch_{name}.sv").read_text()
                       for name in ("serial", "pipelined")}
            on_disk = json.loads((root / "cores" / "fpgafin_itch_models.json").read_text())
        self.assertEqual(on_disk, description)
        # The MLP cores are generate_itch_rtl's, byte for byte.
        self.assertEqual(files["serial"], posting["serial"])
        self.assertEqual(files["pipelined"], posting["pipelined"])
        # The tree file is the T69 rendering under CORE_MODULE plus the adapter.
        core, _ = render_single_head_tree_rtl(
            saving["head"], saving["feature_names"], CORE_MODULE, output_port="saving_score",
            comment=["x"])
        body = core.split("\n", 1)[1].split("// Fixed latency", 1)[1]
        self.assertIn(body, files["tree"])
        self.assertIn("module fpgafin_itch_tree (", files["tree"])
        self.assertIn(".saving_score(fill_probability)", files["tree"])
        self.assertIn("assign conditional_markout = 8'sd0;", files["tree"])
        self.assertEqual(description["tree_role"], "saving")
        self.assertEqual(description["engine_rule"], ENGINE_RULE)
        self.assertEqual(description["latency_cycles"]["tree"], 3)
        inputs = np.asarray(description["golden_inputs"], dtype=np.int64)
        score = saving_tree_score(saving, inputs)
        self.assertEqual(description["golden_tree_outputs"], [[int(s), 0] for s in score])
        self.assertEqual(description["golden_saving_outputs"], score.tolist())
        self.assertEqual(description["golden_mlp_outputs"],
                         integer_student_batch(mlp, inputs).tolist())
        np.testing.assert_array_equal(tree_heads(saving, inputs),
                                      np.asarray(description["golden_tree_outputs"]))

    def test_engine_rule_is_the_saving_rule(self):
        for score in range(-128, 128):
            self.assertEqual(eth.expected_decision(score, 0, **ENGINE_RULE), score > 0)

    def test_refusals(self):
        from src.commands.saving_tree_rtl import COMMITTED_DIR
        mlp, saving = mlp_artifact(), saving_artifact()
        with self.assertRaisesRegex(ValueError, "rtl/generated"):
            generate(mlp, saving, COMMITTED_DIR, source_sha256=SHA)
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "feature order"):
                generate(mlp, dict(saving, feature_names=["g"] * WIDTH), directory,
                         source_sha256=SHA)
            with self.assertRaisesRegex(ValueError, "expected"):
                generate(mlp, dict(saving, schema="other"), directory, source_sha256=SHA)

    def test_checker_loads_saving_models_and_refuses_mismatches(self):
        from boards.nexys_a7.check_eth_model import load_models
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mlp, saving, _ = board_cores(root)
            models_path = root / "cores" / "fpgafin_itch_models.json"
            models, _, tree, protection = load_models(
                models_path, root / "artifacts", saving_artifact=root / "saving-tree-int8.json")
            self.assertEqual(tree, saving)
            self.assertIsNone(protection)
            with self.assertRaisesRegex(ValueError, "--saving"):
                load_models(models_path, root / "artifacts")
            other = root / "other.json"
            other.write_text(json.dumps(saving) + " ")
            with self.assertRaisesRegex(ValueError, "does not match"):
                load_models(models_path, root / "artifacts", saving_artifact=other)
            generate_itch(mlp, tree_artifact(), root / "posting")
            (root / "artifacts" / "tree-int8.json").write_text(json.dumps(tree_artifact()))
            with self.assertRaisesRegex(ValueError, "not 'saving'"):
                load_models(root / "posting" / "fpgafin_itch_models.json", root / "artifacts",
                            saving_artifact=root / "saving-tree-int8.json")


def synthetic_session(saving):
    """A synthetic day, its Python chain with the saving tree, and the board payloads."""
    from src.data.l3_book import BookConfig, replay_book
    from src.research.contract_itch import fit_shifts, quantize_features
    from tests.itch_fixtures import synthetic_day

    events = synthetic_day(seed=37, events=1200)
    spacing = 2_000_000
    replay = replay_book(events, BookConfig(open_exclusion_ns=0, close_exclusion_ns=0,
                                            decision_spacing_ns=spacing))
    raw = replay.decision_features[:, 0]
    shifts = fit_shifts(raw)
    quantized = quantize_features(raw, shifts).astype(np.int64)
    reference = {"quantized": quantized, "heads": tree_heads(saving, quantized),
                 "timestamps": replay.timestamp_ns[replay.decision_index]}
    setup = eth.itch_setup_request(
        locate=1, ladder_base=100_000 - 500 * 100, buy=True, offset=False,
        model=eth.MODEL_TREE, spacing_ns=spacing, open_exclusion_ns=0,
        last_decision_ns=(1 << 48) - 1, max_spread=20, shifts=shifts)
    configure = eth.configure_request(**ENGINE_RULE, order_shares=100, max_order_shares=500,
                                      max_position=10**6, max_notional=10**12,
                                      reference_price=100_000, price_band=100_000, arm=True)
    payloads = [setup, configure] + eth.itch_datagrams(eth.encode_events(events))
    return reference, payloads


def mixed_saving_artifact():
    """The synthetic saving tree with its bias moved so both signs occur on the session."""
    saving = saving_artifact()
    head = dict(saving["head"])
    head["bias"] = int(head["bias"]) - (1 << int(head["output_shift"])) * 60
    return dict(saving, head=head)


@requires_iverilog
class SavingSystemSimulationTests(unittest.TestCase):
    def test_system_core_decides_by_the_saving_rule(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, saving, _ = board_cores(root, mixed_saving_artifact())
            reference, payloads = synthetic_session(saving)
            cores = {name: root / "cores" / f"fpgafin_itch_{name}.sv"
                     for name in ("serial", "pipelined", "tree")}
            replies, _ = run_system(cores, payloads)
        self.assertEqual([reply.hex() for reply in replies[:2]], ["b1", "b0"])
        records = [eth.parse_itch_reply(reply) for reply in replies[2:]]
        expected_actions = (reference["heads"][:, 0] > 0).astype(np.int64)
        self.assertEqual(set(expected_actions.tolist()), {0, 1})
        result = compare_decisions(reference, records, expected_actions)
        n = len(reference["timestamps"])
        self.assertEqual((result["decisions_received"], result["decisions_bit_exact"],
                          result["actions_bit_exact"]), (n, n, n), result["first_mismatches"])
        self.assertTrue(all(record["markout"] == 0 for record in records))
        # A post passes the risk gate: two cycles more than a skip, per event kind.
        by_action = {action: set(cycles) for action, cycles in
                     ((name.split()[0], c) for name, c in result["latency_by_action"].items())}
        self.assertEqual(set(by_action), {"post", "skip_or_keep"})
        self.assertEqual(min(by_action["post"]) - min(by_action["skip_or_keep"]), 2)

    def test_ethernet_core_with_the_saving_cores(self):
        from tests.test_nexys_eth import HOST, run_core, stimulus
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, saving, _ = board_cores(root, mixed_saving_artifact())
            cores = {f"fpgafin_itch_{name}": (root / "cores" / f"fpgafin_itch_{name}.sv")
                     .read_text() for name in ("serial", "pipelined", "tree")}
        reference, payloads = synthetic_session(saving)
        replies, _ = run_core(self, cores, stimulus(
            [eth.udp_frame(p, **HOST) for p in payloads], slow={0}))
        records = [eth.parse_itch_reply(eth.parse_reply(frame)[0]) for frame in replies[2:]]
        expected_actions = (reference["heads"][:, 0] > 0).astype(np.int64)
        result = compare_decisions(reference, records, expected_actions)
        n = len(reference["timestamps"])
        self.assertEqual((result["decisions_received"], result["decisions_bit_exact"],
                          result["actions_bit_exact"]), (n, n, n), result["first_mismatches"])


@unittest.skipUnless((REAL_DIR / "fpgafin_itch_models.json").exists()
                     and (T69_DIR / "saving-tree-int8.json").exists(),
                     "the T71 board cores are generated from results/ (not in Git)")
class RealSavingBoardCoreTests(unittest.TestCase):
    def test_real_cores_match_rtl_generated_and_t69(self):
        from boards.nexys_a7.check_eth_model import load_models
        models, _, _, _ = load_models(REAL_DIR / "fpgafin_itch_models.json",
                                      ROOT / "results" / "itch-models",
                                      saving_artifact=T69_DIR / "saving-tree-int8.json")
        for name in ("serial", "pipelined"):
            self.assertEqual((REAL_DIR / f"fpgafin_itch_{name}.sv").read_bytes(),
                             (ROOT / "rtl" / "generated" / f"fpgafin_itch_{name}.sv")
                             .read_bytes())
        t69 = (T69_DIR / "fpgafin_itch_tree.sv").read_text(encoding="utf-8")
        tree = (REAL_DIR / "fpgafin_itch_tree.sv").read_text(encoding="utf-8")
        body = t69.split("// Fixed latency", 1)[1]
        self.assertIn(body.replace("module fpgafin_itch_tree (", f"module {CORE_MODULE} ("),
                      tree)
        self.assertEqual(models["golden_saving_outputs"],
                         json.loads((T69_DIR / "fpgafin_itch_models.json").read_text(
                             encoding="utf-8"))["golden_saving_outputs"])

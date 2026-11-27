"""The ``check_eth_model.py --controls`` sequence against a fake board.

The fake answers INFER and CONFIGURE like ``eth_engine.sv`` and
``rtl/risk_gate.sv`` (killed gate: reason 1; arm clears the kill), and a
scripted "person" presses the buttons and sets the switches when asked.
"""

import json
import re
import struct
import unittest
from pathlib import Path

from boards.nexys_a7 import check_eth_model as check
from src.hardware import eth_protocol as eth

MODELS = json.loads(Path("rtl/generated/fpgafin_itch_models.json").read_text())
LATENCY = {"tree": (22, 27), "pipelined_mlp": (31, 36), "serial_mlp": (1280, 1285)}


class FakeBoard:
    def __init__(self, *, kill_button_works=True, switches_work=True):
        self.killed = True                 # the gate comes out of reset killed
        self.threshold = 0x7FFFFFFF
        self.rebate_q = 0
        self.sw2, self.sw1_0 = 0, 0
        self.kill_button_works = kill_button_works
        self.switches_work = switches_work
        self.replies = []
        self.requests = []

    # transport
    def send(self, payload):
        self.requests.append(payload)
        if payload[0] == eth.ECHO:
            self.replies.append(bytes([0x81]) + payload[1:])
        elif payload[0] == eth.CONFIGURE:
            fields = struct.unpack("<BibIIIQIIB", payload)
            self.threshold, self.rebate_q, flags = fields[1], fields[2], fields[-1]
            if flags & 2:
                self.killed = True
            elif flags & 1:
                self.killed = False
            self.replies.append(b"\xb0")
        elif payload[0] == eth.INFER:
            _, flags, sequence, timestamp, *rest = struct.unpack("<BBHQ20bI", payload)
            features = rest[:20]
            index = MODELS["golden_inputs"].index(list(features))
            model = 2 if flags & 3 == 3 else flags & 3      # INFER ignores the switches
            key = "golden_tree_outputs" if model == 2 else "golden_mlp_outputs"
            fill, markout = MODELS[key][index]
            # The engine compares 18-bit values (see POST_ALWAYS_THRESHOLD).
            threshold = ((self.threshold + (1 << 17)) & ((1 << 18) - 1)) - (1 << 17)
            post = fill * (self.rebate_q - markout) > threshold
            accepted = post and not self.killed
            reason = (check.REASON_KILLED if self.killed else 0) if post else 0
            self.replies.append(struct.pack("<BBHQbbBBBII", 0x90, flags, sequence, timestamp,
                                            fill, markout, post, accepted, reason, 30, 8))
        else:
            raise AssertionError(f"unexpected command {payload[0]:#x}")

    def poll(self, timeout):
        replies, self.replies = self.replies, []
        return replies

    # the person at the board
    def ask(self, message):
        if "BTNC" in message and self.kill_button_works:
            self.killed = True
        elif "BTNU" in message:
            self.killed = False
        match = re.search(r"Set SW2=(\d), SW1=(\d), SW0=(\d)", message)
        if "down (off)" in message:
            self.sw2, self.sw1_0 = 0, 0
        elif match and self.switches_work:
            self.sw2 = int(match[1])
            self.sw1_0 = int(match[2]) * 2 + int(match[3])
        return "y" if message.endswith("[y/n]") else ""

    def replay(self, setting):
        selected = self.sw1_0 if self.sw2 else eth.MODEL_TREE
        name = eth.MODEL_NAMES[2 if selected == 3 else selected]
        family = "tree" if name == "tree" else "mlp"
        low, high = LATENCY[name]
        return {"decisions_expected": 10, "decisions_received": 10,
                "decisions_bit_exact": 10 if family == "tree" else 0,
                "heads_exact": {"features": 10, "tree": 10 if family == "tree" else 0,
                                "mlp": 10 if family == "mlp" else 0},
                "latency_cycles": {"min": low, "p50": float(low), "p99": float(high),
                                   "max": high}}


class ControlsSequenceTests(unittest.TestCase):
    def run_sequence(self, board):
        return check.run_controls(board, MODELS, board.ask, board.replay)

    def test_working_board_passes_every_step(self):
        board = FakeBoard()
        result = self.run_sequence(board)
        self.assertEqual(result["failures"], [])
        names = [step["step"] for step in result["steps"]]
        self.assertEqual(len(names), 3 + 5 + 2 * len(check.SWITCH_SETTINGS) + 2)
        kill = next(step for step in result["steps"]
                    if step["step"] == "BTNC: post refused with the kill reason")
        self.assertEqual(kill["reply"]["reason"], check.REASON_KILLED)
        self.assertFalse(kill["reply"]["accepted"])
        self.assertTrue(kill["reply"]["post"])
        # The sequence ends by asking for the switches down again.
        self.assertEqual((board.sw2, board.sw1_0), (0, 0))
        configures = [p for p in board.requests if p[0] == eth.CONFIGURE]
        self.assertEqual(struct.unpack("<BibIIIQIIB", configures[0])[1],
                         check.POST_ALWAYS_THRESHOLD)

    def test_without_vga_no_question_mentions_the_monitor(self):
        board = FakeBoard()
        asked = []

        def ask(message):
            asked.append(message)
            return board.ask(message)

        result = check.run_controls(board, MODELS, ask, board.replay, vga=False)
        self.assertEqual(result["failures"], [])
        self.assertFalse(result["vga_observed"])
        self.assertFalse([message for message in asked if "VGA" in message])
        names = [step["step"] for step in result["steps"]]
        self.assertEqual(len(names), 3 + 5 + 2 * len(check.SWITCH_SETTINGS) + 1)
        self.assertIn("BTNC: LED3 on", names)

    def test_a_kill_button_that_does_nothing_fails(self):
        result = self.run_sequence(FakeBoard(kill_button_works=False))
        self.assertIn("controls BTNC: post refused with the kill reason", result["failures"])

    def test_switches_that_do_nothing_fail_the_mlp_settings(self):
        result = self.run_sequence(FakeBoard(switches_work=False))
        self.assertEqual(result["failures"], [
            "controls SW2=1 SW1:0=00: ITCH replay runs the serial_mlp",
            "controls SW2=1 SW1:0=01: ITCH replay runs the pipelined_mlp"])

    def test_a_no_answer_is_a_failure(self):
        board = FakeBoard()
        ask = board.ask

        def answer(message):
            reply = ask(message)
            return "n" if "LED2" in message else reply

        result = check.run_controls(board, MODELS, answer, board.replay)
        self.assertEqual(result["failures"],
                         ["controls SW2=0 SW1:0=00: LED2 and LED4 off after a clean replay"])

    def test_failures_include_the_controls(self):
        transcript = {"echo_ok": True, "controls": {"failures": ["controls x"]}}
        self.assertEqual(check.failures(transcript), ["controls x"])


class SwitchReplayCheckTests(unittest.TestCase):
    def result(self, *, tree, mlp, low, high, received=10):
        return {"decisions_expected": 10, "decisions_received": received,
                "heads_exact": {"features": received, "tree": tree, "mlp": mlp},
                "latency_cycles": {"min": low, "max": high}}

    def test_latency_separates_the_two_mlp_cores(self):
        serial = self.result(tree=0, mlp=10, low=1280, high=1285)
        pipelined = self.result(tree=0, mlp=10, low=31, high=36)
        cycles = MODELS["latency_cycles"]["serial_mlp"]
        self.assertEqual(check.check_switch_replay(serial, "serial_mlp", cycles), [])
        self.assertEqual(check.check_switch_replay(pipelined, "pipelined_mlp", cycles), [])
        self.assertTrue(check.check_switch_replay(serial, "pipelined_mlp", cycles))
        self.assertTrue(check.check_switch_replay(pipelined, "serial_mlp", cycles))
        self.assertTrue(check.check_switch_replay(pipelined, "tree", cycles))

    def test_missing_decisions_fail(self):
        result = self.result(tree=8, mlp=0, low=22, high=27, received=8)
        self.assertTrue(check.check_switch_replay(result, "tree", 1258))

    def test_controls_needs_an_itch_slice(self):
        with self.assertRaises(SystemExit):
            check.main(["--controls", "--output", "unused.json"])


if __name__ == "__main__":
    unittest.main()

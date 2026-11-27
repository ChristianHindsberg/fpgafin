import unittest
from pathlib import Path

import numpy as np

from src.deployment.mlp import integer_student_batch
from src.deployment.tree import tree_student_batch
from src.hardware import eth_protocol as eth
from src.hardware.mlp_pipelined_rtl import render_pipelined_mlp_rtl
from src.hardware.mlp_rtl import int8_student_protocol_cycles, render_int8_student_rtl
from src.hardware.tree_rtl import render_tree_rtl
from tests.artifacts import mlp_artifact, tree_artifact
from tests.rtl_sim import requires_iverilog, sim_directory, simulate

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "boards" / "nexys_a7"
HOST = {"source_mac": bytes.fromhex("0a0000000001"), "source_ip": bytes([192, 168, 1, 10]),
        "source_port": 40000}
SOURCES = [BOARD / name for name in ("rmii_rx.sv", "rmii_tx.sv", "udp_rx.sv", "udp_tx.sv",
                                     "eth_engine.sv", "itch_system_core.sv",
                                     "eth_core_bridge.sv", "eth_model_core.sv")] + [
    ROOT / "rtl" / name for name in ("async_ready_valid_fifo.sv", "risk_gate.sv",
                                     "itch_parser.sv", "itch_book.sv",
                                     "itch_decision_engine.sv", "int8_affine_layer.sv",
                                     "int8_mlp_head_3layer.sv", "int8_two_head_mlp_3layer.sv")]
# Gaps count 50 MHz network cycles; the core runs at a little under half that rate.
GAP_CYCLES = 3000
SETUP_GAP_CYCLES = 10000      # the ITCH setup reply waits for the 4096-core-cycle book clear


def stimulus(frames, *, toggle_last=False, corrupt=(), slow=()):
    """Per-cycle (crs_dv, rxd) samples with idle gaps; optional PHY behaviors.

    Frames whose index is in ``slow`` are followed by SETUP_GAP_CYCLES instead.
    """
    samples = [(0, 0)] * 50
    for index, frame in enumerate(frames):
        wire = eth.with_fcs(frame)
        if index in corrupt:
            wire = wire[:-1] + bytes([wire[-1] ^ 0xFF])
        dibits = eth.rmii_dibits(wire)
        if toggle_last and index == len(frames) - 1:
            # Carrier drops early: CRS_DV toggles low on the first dibit of each
            # remaining nibble while data is still delivered.
            body = [(1, d) for d in dibits[:-8]]
            tail = [((position % 2), d) for position, d in enumerate(dibits[-8:])]
            samples += body + tail
        else:
            samples += [(1, d) for d in dibits]
        samples += [(0, 0)] * (SETUP_GAP_CYCLES if index in slow else GAP_CYCLES)
    return samples


def run_core(test, models, samples):
    with sim_directory() as directory:
        root = Path(directory)
        for name, source in models.items():
            (root / f"{name}.sv").write_text(source)
        (root / "rx.hex").write_text("\n".join(f"{(v << 2) | d:x}" for v, d in samples) + "\n")
        count = len(samples)
        (root / "tb.sv").write_text(f"""
module tb;
  logic clk = 0, core_clk = 0, rst = 1, core_rst = 1, crs_dv = 0;
  logic tx_en, killed, rx_activity, crc_errors_seen;
  logic [1:0] rxd = 0, txd;
  logic [31:0] decisions;
  logic [2:0] stimulus [0:{count - 1}];
  integer i, out;
  eth_model_core core (.clk, .rst, .core_clk, .core_rst, .rmii_crs_dv(crs_dv),
                       .rmii_rxd(rxd), .rmii_tx_en(tx_en), .rmii_txd(txd),
                       .kill_button(1'b0), .arm_button(1'b0), .killed,
                       .rx_activity, .crc_errors_seen, .decisions, .itch_decisions(),
                       .itch_fault(), .model_override_enable(1'b0), .model_override(2'b00),
                       .record_valid(), .record_features(), .record_fill(), .record_markout(),
                       .record_latency(), .itch_killed());
  // The core clock is not locked to the network clock here (about 23.8 MHz,
  // with a phase offset) so the bridge's crossings see every relative phase;
  // on the board it is exactly 25 MHz from the same MMCM.
  always #10 clk = ~clk;
  initial begin
    #7;
    forever #21 core_clk = ~core_clk;
  end
  initial begin
    $readmemh("rx.hex", stimulus);
    out = $fopen("tx.txt", "w");
    repeat (4) @(posedge clk);
    rst = 0;
    // As on the board, the core leaves reset after the network side.
    fork
      begin
        repeat (5) @(posedge core_clk);
        core_rst = 0;
      end
    join_none
    for (i = 0; i < {count}; i = i + 1) begin
      @(negedge clk);
      crs_dv = stimulus[i][2];
      rxd = stimulus[i][1:0];
    end
    $fclose(out);
    $display("DONE crc_errors_seen=%0d decisions=%0d", crc_errors_seen, decisions);
    $finish;
  end
  always @(posedge clk) if (!rst) $fwrite(out, "%0d %0d\\n", tx_en, txd);
endmodule
""")
        files = [str(path) for path in SOURCES] + [f"{name}.sv" for name in models] + ["tb.sv"]
        result = simulate(root, files)
        test.assertIn("DONE", result.stdout, result.stdout + result.stderr)
        captured = [tuple(int(value) for value in line.split())
                    for line in (root / "tx.txt").read_text().splitlines() if line]
        return eth.frames_from_dibits(captured), result.stdout


@requires_iverilog
class EthernetCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mlp = mlp_artifact()
        cls.tree = tree_artifact()
        cls.models = {
            "serial": render_int8_student_rtl(cls.mlp, "fpgafin_itch_serial"),
            "pipelined": render_pipelined_mlp_rtl(cls.mlp, "fpgafin_itch_pipelined")[0],
            "tree": render_tree_rtl(cls.tree, "fpgafin_itch_tree")[0],
        }

    def test_echo_configure_infer_report_and_bad_crc(self):
        rng = np.random.default_rng(3)
        vectors = rng.integers(-128, 128, (3, 20))
        config = {"threshold": 100, "rebate_q": 10, "order_shares": 100,
                  "max_order_shares": 500, "max_position": 150, "max_notional": 10**12,
                  "reference_price": 100_000, "price_band": 10_000}
        payloads = [bytes([eth.ECHO]) + b"hello nexys",
                    eth.configure_request(**config, arm=True)]
        expected = []
        sequence = 0
        for row in vectors:
            for model in (eth.MODEL_SERIAL, eth.MODEL_PIPELINED, eth.MODEL_TREE):
                sequence += 1
                payloads.append(eth.infer_request(row.tolist(), model=model, buy=True,
                                                  sequence=sequence, timestamp=1000 + sequence,
                                                  price=100_000))
                reference = (integer_student_batch(self.mlp, row[None])[0]
                             if model != eth.MODEL_TREE
                             else tree_student_batch(self.tree, row[None])[0])
                expected.append((model, sequence, int(reference[0]), int(reference[1])))
        payloads.append(eth.report_request(fill=True, buy=True, shares=60))
        frames = [eth.udp_frame(payload, **HOST) for payload in payloads]
        bad = len(frames)
        frames.append(eth.udp_frame(bytes([eth.ECHO]) + b"corrupted", **HOST))
        frames.append(eth.udp_frame(bytes([eth.ECHO]) + b"after toggle", **HOST))
        replies, log = run_core(self, self.models, stimulus(frames, toggle_last=True,
                                                            corrupt={bad}))
        self.assertIn("crc_errors_seen=1", log)
        payloads_out = []
        for frame in replies:
            payload, header = eth.parse_reply(frame)
            self.assertEqual(header["destination_mac"], HOST["source_mac"])
            self.assertEqual(header["destination_ip"], HOST["source_ip"])
            self.assertEqual(header["destination_port"], HOST["source_port"])
            payloads_out.append(payload)
        # Echo, configure, 9 inferences, report; the corrupted echo still
        # replies (cut-through) but raises the CRC flag; the toggled one too.
        self.assertEqual(payloads_out[0], bytes([0x81]) + b"hello nexys")
        self.assertEqual(payloads_out[1], bytes([0xB0]))
        open_buy = 0
        latencies = {}
        for (model, sequence, fill, markout), payload in zip(expected, payloads_out[2:11]):
            reply = eth.parse_infer_reply(payload)
            self.assertEqual((reply["model"], reply["sequence"], reply["fill"],
                              reply["markout"]), (model, sequence, fill, markout))
            post = eth.expected_decision(fill, markout, rebate_q=config["rebate_q"],
                                         threshold=config["threshold"])
            self.assertEqual(reply["post"], post)
            accepted = post and open_buy + 100 <= config["max_position"]
            self.assertEqual(reply["accepted"], accepted)
            open_buy += 100 if accepted else 0
            latencies.setdefault(model, set()).add(reply["latency_cycles"])
        report = eth.parse_report_reply(payloads_out[11])
        self.assertEqual(report["open_buy"], open_buy)
        self.assertEqual(payloads_out[12], bytes([0x81]) + b"corrupted")
        self.assertEqual(payloads_out[13], bytes([0x81]) + b"after toggle")
        # Fixed latencies: one value per model, ordered tree < pipelined < serial.
        self.assertTrue(all(len(values) == 1 for values in latencies.values()), latencies)
        tree, pipelined, serial = (min(latencies[m]) for m in (2, 1, 0))
        self.assertLess(tree, pipelined)
        self.assertLess(pipelined, serial)
        self.assertGreaterEqual(serial, int8_student_protocol_cycles(self.mlp)[
            "input_accept_to_output_valid"])


if __name__ == "__main__":
    unittest.main()


@requires_iverilog
class EthernetItchPathTests(unittest.TestCase):
    def test_streamed_itch_decisions_match_python_chain(self):
        from src.data.l3_book import BookConfig, replay_book
        from src.research.contract_itch import fit_shifts, quantize_features
        from tests.itch_fixtures import synthetic_day

        tree = tree_artifact()
        mlp = mlp_artifact()
        models = {
            "serial": render_int8_student_rtl(mlp, "fpgafin_itch_serial"),
            "pipelined": render_pipelined_mlp_rtl(mlp, "fpgafin_itch_pipelined")[0],
            "tree": render_tree_rtl(tree, "fpgafin_itch_tree")[0],
        }
        events = synthetic_day(seed=31, events=1500)
        spacing = 5_000_000
        replay = replay_book(events, BookConfig(open_exclusion_ns=0, close_exclusion_ns=0,
                                                decision_spacing_ns=spacing))
        raw = replay.decision_features[:, 0]               # buy, offset 0
        shifts = fit_shifts(raw)
        quantized = quantize_features(raw, shifts).astype(np.int64)
        heads = tree_student_batch(tree, quantized)
        rebate_q, threshold, max_position = 10, -200, 500
        config = {"threshold": threshold, "rebate_q": rebate_q, "order_shares": 100,
                  "max_order_shares": 500, "max_position": max_position,
                  "max_notional": 10**12, "reference_price": 100_000, "price_band": 100_000}
        setup = eth.itch_setup_request(
            locate=1, ladder_base=100_000 - 500 * 100, buy=True, offset=False,
            model=eth.MODEL_TREE, spacing_ns=spacing, open_exclusion_ns=0,
            last_decision_ns=(1 << 48) - 1, max_spread=20, shifts=shifts)
        # Setup resets the book and its risk gate (killed), so arm afterwards.
        payloads = [setup, eth.configure_request(**config, arm=True)]
        payloads += eth.itch_datagrams(eth.encode_events(events))
        frames = [eth.udp_frame(payload, **HOST) for payload in payloads]
        replies, _ = run_core(self, models, stimulus(frames, slow={0}))
        parsed = [eth.parse_reply(frame)[0] for frame in replies]
        self.assertEqual(parsed[0], bytes([0xB1]))
        self.assertEqual(parsed[1], bytes([0xB0]))
        records = [eth.parse_itch_reply(payload) for payload in parsed[2:]]
        self.assertEqual(len(records), len(raw))
        accepted = 0
        latencies = set()
        for row, record in enumerate(records):
            expected_ts = int(replay.timestamp_ns[replay.decision_index[row]])
            self.assertEqual(record["timestamp"], expected_ts)
            self.assertEqual(record["features"], quantized[row].tolist())
            self.assertEqual((record["fill"], record["markout"]), tuple(heads[row].tolist()))
            post = eth.expected_decision(int(heads[row][0]), int(heads[row][1]),
                                         rebate_q=rebate_q, threshold=threshold)
            self.assertEqual(record["post"], post)
            accept = post and (accepted + 1) * 100 <= max_position
            self.assertEqual(record["accepted"], accept, row)
            accepted += accept
            latencies.add((post, record["latency_cycles"]))
        self.assertGreater(accepted, 0)
        # Last ITCH byte to verdict is fixed per event kind on each path.
        by_path = {}
        for post, cycles in latencies:
            by_path.setdefault(post, set()).add(cycles)
        # Adds take one more ladder state than removals, so each path spans at
        # most one cycle; the risk-gate round trip adds two.
        self.assertTrue(all(max(v) - min(v) <= 1 for v in by_path.values()), by_path)
        if len(by_path) == 2:
            self.assertEqual(min(by_path[True]) - min(by_path[False]), 2)


@requires_iverilog
class EthernetReplyQueueTests(unittest.TestCase):
    def test_reply_burst_drops_replies_but_never_corrupts_one(self):
        from src.data.l3_book import BookConfig, replay_book
        from src.research.contract_itch import fit_shifts, quantize_features
        from tests.itch_fixtures import synthetic_day

        tree = tree_artifact()
        mlp = mlp_artifact()
        models = {
            "serial": render_int8_student_rtl(mlp, "fpgafin_itch_serial"),
            "pipelined": render_pipelined_mlp_rtl(mlp, "fpgafin_itch_pipelined")[0],
            "tree": render_tree_rtl(tree, "fpgafin_itch_tree")[0],
        }
        # One decision per event: replies need far more wire time than the ITCH
        # that triggers them, so the 8-entry reply queue overflows.
        events = synthetic_day(seed=37, events=700)
        spacing = 1
        replay = replay_book(events, BookConfig(open_exclusion_ns=0, close_exclusion_ns=0,
                                                decision_spacing_ns=spacing))
        raw = replay.decision_features[:, 0]
        shifts = fit_shifts(raw)
        quantized = quantize_features(raw, shifts).astype(np.int64)
        stamps = replay.timestamp_ns[replay.decision_index]
        expected = {int(s): row for row, s in enumerate(stamps)
                    if np.count_nonzero(stamps == s) == 1}
        setup = eth.itch_setup_request(
            locate=1, ladder_base=100_000 - 500 * 100, buy=True, offset=False,
            model=eth.MODEL_TREE, spacing_ns=spacing, open_exclusion_ns=0,
            last_decision_ns=(1 << 48) - 1, max_spread=20, shifts=shifts)
        config = eth.configure_request(threshold=0, rebate_q=0, order_shares=100,
                                       max_order_shares=500, max_position=10**6,
                                       max_notional=10**12, reference_price=100_000,
                                       price_band=100_000, arm=True)
        payloads = [setup, config] + eth.itch_datagrams(eth.encode_events(events))
        replies, _ = run_core(self, models,
                              stimulus([eth.udp_frame(p, **HOST) for p in payloads], slow={0}))
        records = [eth.parse_itch_reply(eth.parse_reply(frame)[0]) for frame in replies[2:]]
        self.assertLess(len(records), len(raw))           # the queue did overflow
        checked = 0
        for record in records:
            row = expected.get(record["timestamp"])
            if row is None:
                continue
            self.assertEqual(record["features"], quantized[row].tolist(), row)
            checked += 1
        self.assertGreater(checked, 20)


@requires_iverilog
class EthernetProtectionModeTests(unittest.TestCase):
    def test_same_cycle_keep_cancel_move_actions(self):
        from src.data.l3_book import BookConfig, replay_book
        from src.research.contract_itch import fit_shifts, quantize_features
        from tests.itch_fixtures import synthetic_day

        tree = tree_artifact()
        mlp = mlp_artifact()
        models = {
            "serial": render_int8_student_rtl(mlp, "fpgafin_itch_serial"),
            "pipelined": render_pipelined_mlp_rtl(mlp, "fpgafin_itch_pipelined")[0],
            "tree": render_tree_rtl(tree, "fpgafin_itch_tree")[0],
        }
        events = synthetic_day(seed=33, events=1200)
        spacing = 2_000_000
        replay = replay_book(events, BookConfig(open_exclusion_ns=0, close_exclusion_ns=0,
                                                decision_spacing_ns=spacing))
        raw = replay.decision_features[:, 0]
        shifts = fit_shifts(raw)
        heads = tree_student_batch(tree, quantize_features(raw, shifts).astype(np.int64))
        # Thresholds between distinct head values so all three actions occur.
        values = np.unique(heads[:, 0])
        self.assertGreaterEqual(values.size, 3)
        cancel, move = int(values[-2]), int(values[values.size // 2 - 1])
        setup = eth.itch_setup_request(
            locate=1, ladder_base=100_000 - 500 * 100, buy=True, offset=False,
            model=eth.MODEL_TREE, spacing_ns=spacing, open_exclusion_ns=0,
            last_decision_ns=(1 << 48) - 1, max_spread=20, shifts=shifts, protect=True,
            cancel_threshold=cancel, move_threshold=move)
        config = eth.configure_request(threshold=0, rebate_q=0, order_shares=100,
                                       max_order_shares=500, max_position=10**6,
                                       max_notional=10**12, reference_price=100_000,
                                       price_band=100_000, arm=True)
        payloads = [setup, config] + eth.itch_datagrams(eth.encode_events(events))
        replies, _ = run_core(self, models,
                              stimulus([eth.udp_frame(p, **HOST) for p in payloads], slow={0}))
        records = [eth.parse_itch_reply(eth.parse_reply(frame)[0]) for frame in replies[2:]]
        self.assertEqual(len(records), len(raw))
        seen = set()
        for row, record in enumerate(records):
            head = int(heads[row][0])
            expected = "cancel" if head > cancel else "move" if head > move else "skip_or_keep"
            self.assertEqual(record["action"], expected, row)
            if expected == "cancel":
                self.assertTrue(record["accepted"])
            seen.add(expected)
        self.assertEqual(seen, {"cancel", "move", "skip_or_keep"})

    def test_generated_protection_core_matches_report_rule(self):
        """Cores from generate_itch_rtl --tree-artifact, report thresholds."""
        import json
        import tempfile

        from boards.nexys_a7.check_eth_model import load_models, report_protection_thresholds
        from src.commands.generate_itch_rtl import main as generate_main
        from src.data.l3_book import BookConfig, replay_book
        from src.research.contract_itch import fit_shifts, quantize_features
        from tests.artifacts import protection_tree_artifact
        from tests.itch_fixtures import synthetic_day

        mlp, protection = mlp_artifact(), protection_tree_artifact()
        events = synthetic_day(seed=33, events=1200)
        spacing = 2_000_000
        replay = replay_book(events, BookConfig(open_exclusion_ns=0, close_exclusion_ns=0,
                                                decision_spacing_ns=spacing))
        raw = replay.decision_features[:, 0]
        shifts = fit_shifts(raw)
        quantized = quantize_features(raw, shifts).astype(np.int64)
        heads = tree_student_batch(protection, quantized)
        values = np.unique(heads[:, 0])
        self.assertGreaterEqual(values.size, 3)
        # A fractional study threshold, as a validation quantile can be.
        report = {"thresholds": {"tree_int8": float(values[values.size // 2]) + 0.5}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "artifacts").mkdir()
            (root / "artifacts" / "mlp-int8.json").write_text(json.dumps(mlp))
            (root / "protection-tree-int8.json").write_text(json.dumps(protection))
            (root / "report.json").write_text(json.dumps(report))
            generate_main([str(root / "artifacts" / "mlp-int8.json"), "--tree-artifact",
                           str(root / "protection-tree-int8.json"),
                           "--output-dir", str(root / "cores")])
            models_path = root / "cores" / "fpgafin_itch_models.json"
            _, _, tree, thresholds = load_models(models_path, root / "artifacts",
                                                 root / "report.json")
            cores = {name: (root / "cores" / f"fpgafin_itch_{name}.sv").read_text()
                     for name in ("serial", "pipelined", "tree")}
        self.assertEqual(tree["artifact_sha256"], protection["artifact_sha256"])
        self.assertEqual(thresholds, {**report_protection_thresholds(report),
                                      "report": str(root / "report.json"),
                                      "artifact": str(root / "protection-tree-int8.json"),
                                      "artifact_sha256": protection["artifact_sha256"]})
        cancel, move = thresholds["cancel_threshold"], thresholds["move_threshold"]
        self.assertEqual((cancel, move), (int(values[values.size // 2]),) * 2)
        setup = eth.itch_setup_request(
            locate=1, ladder_base=100_000 - 500 * 100, buy=True, offset=False,
            model=eth.MODEL_TREE, spacing_ns=spacing, open_exclusion_ns=0,
            last_decision_ns=(1 << 48) - 1, max_spread=20, shifts=shifts, protect=True,
            cancel_threshold=cancel, move_threshold=move)
        config = eth.configure_request(threshold=0, rebate_q=0, order_shares=100,
                                       max_order_shares=500, max_position=10**6,
                                       max_notional=10**12, reference_price=100_000,
                                       price_band=100_000, arm=True)
        payloads = [setup, config] + eth.itch_datagrams(eth.encode_events(events))
        replies, _ = run_core(self, cores,
                              stimulus([eth.udp_frame(p, **HOST) for p in payloads], slow={0}))
        records = [eth.parse_itch_reply(eth.parse_reply(frame)[0]) for frame in replies[2:]]
        self.assertEqual(len(records), len(raw))
        # The Python rule: the study's score > threshold on the protection head.
        study = heads[:, 0] > report["thresholds"]["tree_int8"]
        expected = eth.protection_actions(heads[:, 0], cancel_threshold=cancel,
                                          move_threshold=move)
        np.testing.assert_array_equal(expected == 2, study)
        for row, record in enumerate(records):
            self.assertEqual(record["timestamp"],
                             int(replay.timestamp_ns[replay.decision_index[row]]))
            self.assertEqual(record["features"], quantized[row].tolist(), row)
            self.assertEqual((record["fill"], record["markout"]), tuple(heads[row].tolist()))
            self.assertEqual(record["action"], eth.ACTIONS[expected[row]], row)
            self.assertEqual(record["accepted"], bool(expected[row] == 2), row)
        self.assertEqual({record["action"] for record in records}, {"cancel", "skip_or_keep"})


class ProtectionThresholdTests(unittest.TestCase):
    def test_int8_threshold_matches_real_threshold_rule(self):
        scores = np.arange(-128, 128)
        for threshold in (-128.0, -127.5, -3.25, 0.0, 0.5, 25.0, 25.999, 126.5, 127.0, 300.0):
            cancel = eth.int8_protection_threshold(threshold)
            np.testing.assert_array_equal(scores > cancel, scores > threshold, threshold)
            self.assertTrue(-128 <= cancel <= 127)
        with self.assertRaises(ValueError):
            eth.int8_protection_threshold(-128.5)

    def test_report_thresholds_and_move_rule(self):
        from boards.nexys_a7.check_eth_model import report_protection_thresholds
        report = {"thresholds": {"teacher": 0.13, "tree_int8": 25.0}}
        same = report_protection_thresholds(report)
        self.assertEqual((same["cancel_threshold"], same["move_threshold"]), (25, 25))
        actions = eth.protection_actions([24, 25, 26, 127], cancel_threshold=25,
                                         move_threshold=25)
        self.assertEqual(actions.tolist(), [0, 0, 2, 2])
        lower = report_protection_thresholds(report, move_threshold=10)
        self.assertEqual((lower["cancel_threshold"], lower["move_threshold"]), (25, 10))
        with self.assertRaises(ValueError):
            report_protection_thresholds(report, move_threshold=200)

    def test_load_models_refuses_mismatched_tree_roles(self):
        import json
        import tempfile

        from boards.nexys_a7.check_eth_model import load_models
        from src.commands.generate_itch_rtl import generate
        from tests.artifacts import protection_tree_artifact

        mlp, posting, protection = mlp_artifact(), tree_artifact(), protection_tree_artifact()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, artifact in (("mlp-int8.json", mlp), ("tree-int8.json", posting),
                                   ("protection-tree-int8.json", protection)):
                (root / name).write_text(json.dumps(artifact))
            (root / "report.json").write_text(json.dumps({"thresholds": {"tree_int8": 3.5}}))
            generate(mlp, posting, root / "posting")
            generate(mlp, protection, root / "protection", tree_role="protection")
            posting_models = root / "posting" / "fpgafin_itch_models.json"
            protection_models = root / "protection" / "fpgafin_itch_models.json"
            self.assertIsNone(load_models(posting_models, root)[3])
            got = load_models(protection_models, root, root / "report.json")
            self.assertEqual(got[2]["artifact_sha256"], protection["artifact_sha256"])
            self.assertEqual(got[3]["cancel_threshold"], 3)
            with self.assertRaisesRegex(ValueError, "protection"):
                load_models(protection_models, root)
            with self.assertRaisesRegex(ValueError, "tree_role"):
                load_models(posting_models, root, root / "report.json")
            with self.assertRaisesRegex(ValueError, "does not match"):
                load_models(protection_models, root, root / "report.json",
                            root / "tree-int8.json")

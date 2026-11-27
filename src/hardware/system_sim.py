"""Drive the board's transport-independent ITCH system (`itch_system_core`) under iverilog.

``slice_reference`` is the Python chain for one replayed slice (book, features,
INT8 quantizer, the tree slot's heads), shared with
``boards/nexys_a7/check_eth_model.py``; ``tree_heads`` gives the tree slot's
two heads, ``[saving, 0]`` for the saving tree behind its port adapter (T71).
``slice_payloads`` builds the setup, configure and ITCH payloads the board
checker sends. ``run_system`` feeds payloads byte by byte into
``boards/nexys_a7/itch_system_core.sv`` with a given set of model cores and
returns every reply payload, read back as ``eth_core_bridge`` reads them. It
skips the transports (RMII/UDP or UART), which ``tests/test_nexys_eth.py`` and
``tests/test_nexys_uart_itch.py`` cover, so a full slice simulates in minutes.
Used by ``src/commands/board_slice_sim.py`` and ``tests/test_saving_board_rtl.py``.
"""

from pathlib import Path

import numpy as np

from src.data.l3_book import CANDIDATES, BookConfig, replay_book
from src.deployment.tree import tree_student_batch
from src.hardware import eth_protocol as eth
from src.hardware.iverilog import sim_directory, simulate
from src.research.contract_itch import quantize_features
from src.research.must_complete_saving import SCHEMA as SAVING_SCHEMA
from src.research.must_complete_saving import saving_tree_score

ROOT = Path(__file__).resolve().parents[2]
BOARD = ROOT / "boards" / "nexys_a7"
SOURCES = [BOARD / "eth_engine.sv", BOARD / "itch_system_core.sv"] + [
    ROOT / "rtl" / name for name in (
        "risk_gate.sv", "itch_parser.sv", "itch_book.sv", "itch_decision_engine.sv",
        "int8_affine_layer.sv", "int8_mlp_head_3layer.sv", "int8_two_head_mlp_3layer.sv")]
CORES = ("serial", "pipelined", "tree")
OPEN_NS = 34_200_000_000_000
ITCH_KINDS = [ord(kind) for kind in "SHAFECXDU"]


def tree_heads(tree, inputs):
    """The tree slot's two INT8 heads: a two-head tree's, or ``[saving, 0]`` (T71 adapter)."""
    if tree.get("schema") == SAVING_SCHEMA:
        saving = saving_tree_score(tree, inputs)
        return np.stack([saving, np.zeros_like(saving)], axis=1)
    return tree_student_batch(tree, inputs)


def slice_reference(events_path, policy, tree, *, candidate, minutes, ladder_base):
    """The Python chain for the first ``minutes`` after the open of one symbol-day.

    Returns a dict: ``events`` (the slice), ``config`` (``BookConfig``),
    ``replay``, ``stop`` (last decision time), ``side``, ``offset``,
    ``quantized`` features, the tree slot's ``heads``, decision ``timestamps``
    and ``ladder_base`` (from the median bid when ``ladder_base <= 0``).
    """
    with np.load(events_path) as data:
        events = {name: data[name] for name in data.files}
    stop = OPEN_NS + int(minutes * 60e9)
    keep = events["timestamp_ns"] <= stop
    events = {name: values[keep] for name, values in events.items()}
    side, offset = CANDIDATES[candidate]
    config = BookConfig(close_exclusion_ns=0)
    replay = replay_book(events, config)
    raw = replay.decision_features[:, candidate]
    quantized = quantize_features(raw, policy["feature_shifts"]).astype(np.int64)
    if ladder_base <= 0:
        bids = replay.best_bid[replay.tradable]
        ladder_base = int(np.median(bids)) // 100 * 100 - 1024 * 100
    return {"events": events, "config": config, "replay": replay, "stop": stop,
            "side": side, "offset": offset, "quantized": quantized,
            "heads": tree_heads(tree, quantized),
            "timestamps": replay.timestamp_ns[replay.decision_index],
            "ladder_base": ladder_base}


def slice_payloads(reference, policy, rule, *, setup_extra=None):
    """``(setup, configure, messages)`` as the board checker sends them for a slice.

    ``rule`` is the configure command's ``threshold`` and ``rebate_q``; the
    risk limits are the checker's permissive demo limits, and the gate is armed.
    """
    events, config = reference["events"], reference["config"]
    setup = eth.itch_setup_request(
        locate=int(events["locate"][events["kind"] != ord("S")][0]),
        ladder_base=reference["ladder_base"], buy=reference["side"] > 0,
        offset=bool(reference["offset"]), model=eth.MODEL_TREE,
        spacing_ns=config.decision_spacing_ns, open_exclusion_ns=config.open_exclusion_ns,
        last_decision_ns=reference["stop"], max_spread=config.maximum_spread_ticks,
        shifts=policy["feature_shifts"], **(setup_extra or {}))
    configure = eth.configure_request(
        **rule, order_shares=100, max_order_shares=1000, max_position=1_000_000,
        max_notional=10**12, reference_price=0, price_band=(1 << 32) - 1, arm=True)
    kinds = np.isin(events["kind"], ITCH_KINDS)
    messages = eth.encode_events({name: values[kinds] for name, values in events.items()})
    return setup, configure, messages


def run_system(cores, payloads, *, byte_cycles=4, gap_cycles=64, first_gap_cycles=10000,
               timeout=None):
    """Simulate ``itch_system_core`` on ``payloads``; returns ``(replies, stdout)``.

    ``cores`` maps ``serial``/``pipelined``/``tree`` to the path of each
    generated ``fpgafin_itch_<core>.sv``. One payload byte enters every
    ``byte_cycles`` clock cycles (4 is the 100 Mb/s wire rate at the board's
    50 MHz), with ``gap_cycles`` idle cycles between payloads and
    ``first_gap_cycles`` after the first one (the setup command waits for the
    book's clear sweep). Replies are read as ``eth_core_bridge`` reads them: one
    byte per cycle by ``tx_index`` after ``tx_start``, ``tx_busy`` meanwhile.
    """
    lines = []
    for number, payload in enumerate(payloads):
        for index, byte in enumerate(payload):
            flags = (index == 0) | ((index == len(payload) - 1) << 1)
            wait = byte_cycles - 1
            if index == len(payload) - 1:
                wait += first_gap_cycles if number == 0 else gap_cycles
            lines.append(f"{flags:x} {byte:02x} {wait:x}")
    with sim_directory() as directory:
        root = Path(directory)
        (root / "stimulus.txt").write_text("\n".join(lines) + "\n")
        (root / "tb.sv").write_text("""
module tb;
  logic clk = 0, rst = 1;
  logic payload_valid = 0, payload_first = 0, payload_last = 0;
  logic [7:0] payload_data = 0;
  logic tx_start, walking = 0;
  logic [6:0] tx_length, tx_index = 0, walk_length = 0;
  logic [7:0] tx_byte;
  logic killed, itch_fault, itch_killed, record_valid;
  logic [31:0] decisions, itch_decisions, record_latency;
  logic [159:0] record_features;
  logic signed [7:0] record_fill, record_markout;
  logic [1:0] record_model;
  integer handle, out, code, flags, data, wait_cycles, bytes_in = 0;
  itch_system_core dut (
      .clk, .rst, .payload_valid, .payload_data, .payload_first, .payload_last,
      .tx_start, .tx_length, .tx_index, .tx_byte, .tx_busy(walking), .kill_button(1'b0),
      .arm_button(1'b0), .model_override_enable(1'b0), .model_override(2'b00), .killed,
      .decisions, .itch_decisions, .itch_fault, .itch_killed, .record_valid,
      .record_features, .record_fill, .record_markout, .record_latency, .record_model);
  always #10 clk = ~clk;
  // The bridge's core side: walk the reply by tx_index, one byte per cycle.
  always @(posedge clk) begin
    if (rst) walking <= 1'b0;
    else if (!walking) begin
      if (tx_start) begin
        walking <= 1'b1;
        walk_length <= tx_length;
        tx_index <= '0;
      end
    end else begin
      $fwrite(out, "%02x", tx_byte);
      if (tx_index + 7'd1 == walk_length) begin
        walking <= 1'b0;
        $fwrite(out, "\\n");
      end
      tx_index <= tx_index + 7'd1;
    end
  end
  initial begin
    out = $fopen("replies.txt", "w");
    handle = $fopen("stimulus.txt", "r");
    repeat (4) @(posedge clk);
    rst = 0;
    repeat (4) @(posedge clk);
    while (!$feof(handle)) begin
      code = $fscanf(handle, "%h %h %h\\n", flags, data, wait_cycles);
      if (code == 3) begin
        @(negedge clk);
        payload_valid = 1;
        payload_first = flags[0];
        payload_last = flags[1];
        payload_data = data[7:0];
        @(negedge clk);
        payload_valid = 0;
        bytes_in = bytes_in + 1;
        repeat (wait_cycles) @(negedge clk);
      end
    end
    repeat (20000) @(negedge clk);
    $fclose(out);
    $display("DONE bytes=%0d decisions=%0d itch_fault=%0d itch_killed=%0d",
             bytes_in, itch_decisions, itch_fault, itch_killed);
    $finish;
  end
endmodule
""")
        files = [str(path) for path in SOURCES]
        files += [str(Path(cores[name]).resolve()) for name in CORES] + ["tb.sv"]
        result = simulate(root, files, timeout=timeout)
        if "DONE" not in result.stdout:
            raise AssertionError(f"simulation did not finish:\n{result.stdout}{result.stderr}")
        replies = [bytes.fromhex(line) for line in
                   (root / "replies.txt").read_text().splitlines() if line]
    return replies, result.stdout


def compare_decisions(reference, records, expected_actions=None):
    """Match ``records`` (parsed A0 replies) to the reference by timestamp.

    Returns counts of exact decisions (timestamp, features, heads), matched
    actions, missing and unexpected timestamps, the first mismatches, and the
    latency histogram (overall and by action).
    """
    quantized, heads = reference["quantized"], reference["heads"]
    received = {record["timestamp"]: record for record in records}
    expected = {int(stamp): i for i, stamp in enumerate(reference["timestamps"])}
    exact, actions_exact, mismatches = 0, 0, []
    for stamp, i in expected.items():
        record = received.get(stamp)
        if record is None:
            continue
        want = {"features": quantized[i].tolist(), "heads": heads[i].tolist()}
        got = {"features": record["features"], "heads": [record["fill"], record["markout"]]}
        if expected_actions is not None:
            actions_exact += record["action"] == eth.ACTIONS[expected_actions[i]]
        if got == want:
            exact += 1
        elif len(mismatches) < 5:
            mismatches.append({"index": i, "timestamp": stamp, "expected": want,
                               "received": got})
    latency = np.asarray([record["latency_cycles"] for record in records], dtype=np.int64)
    by_action = {}
    for record in records:
        name = record["action"] + (" accepted" if record["accepted"] else "")
        cycles = by_action.setdefault(name, {})
        cycles[record["latency_cycles"]] = cycles.get(record["latency_cycles"], 0) + 1
    return {"decisions_expected": len(expected), "decisions_received": len(records),
            "decisions_bit_exact": int(exact), "actions_bit_exact": int(actions_exact),
            "missing_timestamps": sorted(set(expected) - set(received))[:20],
            "unexpected_timestamps": sorted(set(received) - set(expected))[:20],
            "first_mismatches": mismatches,
            "latency_histogram": {int(k): int(v) for k, v in
                                  zip(*np.unique(latency, return_counts=True))},
            "latency_by_action": {name: dict(sorted(cycles.items()))
                                  for name, cycles in sorted(by_action.items())}}

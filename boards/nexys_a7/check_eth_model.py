"""Check the Nexys itch-v1 system on hardware and record a transcript.

Works with either bitstream:

* ``uart_itch`` over the board's USB cable: ``--serial <COMn>`` (1 Mbaud);
* ``eth`` over a wired link: ``--board 192.168.1.128``. That design does not
  answer ARP, so add a static neighbor first:

      netsh interface ipv4 add neighbors "Ethernet" 192.168.1.128 02-00-00-46-50-47

Runs, in order:

1. echo;
2. every shared golden vector through each model core (serial MLP, pipelined
   MLP, tree), requiring bit-exact heads and recording per-model cycle counts;
3. optionally (``--itch``) a replay of one extracted symbol-day slice through
   the on-chip parser/book/feature/model path. Every decision is checked
   against the Python chain (timestamp, INT8 features, tree heads), and the
   last-byte-to-verdict latency histogram is recorded.

``--protect`` replays in protection mode (head 0 against the cancel and move
thresholds; ``itch_decision_engine.sv``) and checks every action against the
Python rule. Without ``--protection-report`` it is a mechanism check on the
posting tree: cancel above the fill head's 75th percentile on the slice, move
above its median. With the real protection model on the board (cores from
``generate_itch_rtl --tree-artifact``, built with ``GENERATED_DIR``)::

    --protect --protection-report results/itch-protection/report.json \
        --models results/itch-protection-rtl/fpgafin_itch_models.json

The tree in the tree slot is then the protection artifact
(``protection-tree-int8.json`` next to the report, or
``--protection-artifact``); its SHA-256 and ``tree_role: protection`` must
match the models file, and the golden vectors and replay are checked against
it. The cancel threshold is the report's validation-chosen
``thresholds["tree_int8"]``, as the engine's INT8 equivalent (the study
cancels when ``score > t``; for an integer score that is ``score >
floor(t)``). Move rule: the move threshold equals the cancel threshold unless
``--move-threshold`` is given. Cancel wins whenever both fire, so the board
then runs exactly the study's ``tree_int8_cancel`` policy (KEEP or CANCEL,
never MOVE); the study found moving worse than cancelling, so no move
threshold was tuned. The Python reference for each decision is
``tree_student_batch(protection artifact, features)[:, 0]`` against the same
thresholds. Board decisions are the candidate quote at the decision spacing,
not the study's per-resting-order monitoring rows: this checks the model and
rule on chip, not the study's value.

``--saving <saving-tree-int8.json>`` checks the must-complete saving tree
in the tree slot (T71; cores from ``python -m src.commands.saving_board_rtl``,
built with ``GENERATED_DIR``)::

    --saving results/t69-saving-tree-rtl/saving-tree-int8.json \
        --models results/t71-saving-board-rtl/fpgafin_itch_models.json

The models file must record ``tree_role: saving`` and the file's SHA-256. The
tree slot's reference heads are ``[saving_tree_score, 0]`` (the port
adapter's), the replay configures ``threshold = 0`` and ``rebate_q = 1``, so
the engine's posting rule is ``saving_score > 0``, and every action is
compared with the Python saving rule: post iff ``saving_tree_score > 0``,
else skip (take now). As for protection, board decisions are the candidate
quote at the decision spacing: this checks the model and rule on chip, not
the saving study's value.

``--echo-only`` stops after step 1 (a link check). ``--controls`` (with
``--itch``) replaces steps 2 and 3 with an interactive check of the buttons
and switches for a person at the board: golden vector 0 through each core;
a post accepted once the host arms the gate; BTNC, then a post refused with
the kill reason; BTNU, then a post accepted; then, for SW2 off and each
SW1:0 setting with SW2 on, the vector again (INFER ignores the switches) and
the ITCH slice, whose heads and latency must show the switch-selected core.
The answers to the yes/no questions are recorded with the replies. The transcript is written
either way; the exit status is 1 if the echo, any golden vector, or any
replayed decision (missing, unexpected, or not bit-exact) fails, and
``failures`` lists what failed.

Results are labelled ``provisional-smoke-hardware``. Cycle counts come from
the board's core-clock counter (25 MHz in both ``uart_itch`` and ``eth``;
recorded as ``clock_hz``); they exclude the transport.
"""

import argparse
import json
import socket
import time
from pathlib import Path

import numpy as np

from src.commands._run_info import file_sha256
from src.deployment.mlp import integer_student_batch
from src.deployment.tree import tree_student_batch
from src.hardware import eth_protocol as eth
from src.hardware.system_sim import ITCH_KINDS, slice_payloads, slice_reference, tree_heads


class UdpTransport:
    def __init__(self, board):
        self.address = (board, eth.BOARD_PORT)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Room for the replies that arrive while the replay is still sending.
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 22)
        self.sock.bind(("", 0))

    def send(self, payload):
        # Block when the send buffer is full, so the 100 Mb/s link paces the
        # replay (poll may have left the socket non-blocking).
        self.sock.settimeout(None)
        self.sock.sendto(payload, self.address)

    def poll(self, timeout):
        # Wait up to timeout for the first datagram, then drain the rest without
        # blocking. A zero timeout makes the socket non-blocking, so an empty
        # read raises BlockingIOError rather than TimeoutError.
        replies = []
        self.sock.settimeout(timeout)
        try:
            while True:
                data, _ = self.sock.recvfrom(2048)
                replies.append(data)
                self.sock.settimeout(0.0)
        except (TimeoutError, BlockingIOError):
            return replies


class SerialTransport:
    def __init__(self, port, baud):
        import serial
        self.port = serial.Serial(port, baud, timeout=0)
        self.port.reset_input_buffer()
        self.buffer = b""

    def send(self, payload):
        self.port.write(eth.uart_frame(payload))

    def poll(self, timeout):
        deadline = time.perf_counter() + timeout
        while True:
            self.buffer += self.port.read(65536)
            payloads, self.buffer = eth.uart_payloads(self.buffer)
            if payloads or time.perf_counter() >= deadline:
                return payloads
            time.sleep(0.001)


# The engine configuration under which its posting rule is ``saving_score > 0``
# (src/commands/saving_board_rtl.py ENGINE_RULE).
SAVING_RULE = {"threshold": 0, "rebate_q": 1}


def request(transport, payload, timeout=2.0):
    transport.send(payload)
    replies = transport.poll(timeout)
    if not replies:
        raise TimeoutError(f"no reply to command {payload[0]:#x}")
    return replies[0]


def check_models(transport, models, mlp, tree):
    inputs = np.asarray(models["golden_inputs"], dtype=np.int64)
    expected = {eth.MODEL_SERIAL: integer_student_batch(mlp, inputs),
                eth.MODEL_PIPELINED: integer_student_batch(mlp, inputs),
                eth.MODEL_TREE: tree_heads(tree, inputs)}
    results = {}
    for model, name in enumerate(eth.MODEL_NAMES):
        cycles, mismatches = [], 0
        for index, row in enumerate(inputs):
            reply = eth.parse_infer_reply(request(transport, eth.infer_request(
                row.tolist(), model=model, buy=True, sequence=index, timestamp=index,
                price=0)))
            if (reply["fill"], reply["markout"]) != tuple(expected[model][index].tolist()):
                mismatches += 1
            cycles.append(reply["model_cycles"])
        results[name] = {"vectors": len(inputs), "mismatches": mismatches,
                         "model_cycles": sorted(set(cycles))}
    return results


def report_protection_thresholds(report, move_threshold=None):
    """Engine thresholds from an ``itch_protection`` report (module docstring rule)."""
    threshold = float(report["thresholds"]["tree_int8"])
    cancel = eth.int8_protection_threshold(threshold)
    if move_threshold is None:
        move, rule = cancel, "same as cancel (KEEP or CANCEL only: the study's tree_int8_cancel)"
    else:
        move, rule = int(move_threshold), "given on the command line (--move-threshold)"
        if not -128 <= move <= 127:
            raise ValueError(f"move threshold {move} is outside INT8")
    return {"cancel_threshold": cancel, "move_threshold": move,
            "threshold_source": "protection report", "report_threshold_tree_int8": threshold,
            "cancel_rule": "score > floor(report thresholds.tree_int8)", "move_rule": rule}


def replay_itch(transport, events_path, policy, tree, *, candidate, minutes, ladder_base,
                protect=False, window=4, mlp=None, protection=None, saving=False):
    """Replay one slice; ``decisions_bit_exact`` compares against the tree.

    ``saving`` (the saving tree in the tree slot) configures the saving rule
    and checks every action against it (``saving`` in the result).

    With ``mlp``, the result also counts the decisions whose features match
    and whose heads equal the tree's or the INT8 MLP's (``heads_exact``), for
    the switch check of ``--controls``.
    """
    reference = slice_reference(events_path, policy, tree, candidate=candidate,
                                minutes=minutes, ladder_base=ladder_base)
    events, replay = reference["events"], reference["replay"]
    quantized, heads = reference["quantized"], reference["heads"]
    timestamps, ladder_base = reference["timestamps"], reference["ladder_base"]
    # Protection mode. With ``protection`` (report_protection_thresholds), the
    # protection model's validation-chosen thresholds; otherwise cancel above
    # the fill head's 75th percentile and move above its median (a mechanism
    # check of the same-cycle rule, not a tuned policy).
    thresholds, expected_actions, provenance = {}, None, {}
    if protect:
        fill = heads[:, 0].astype(np.int64)
        if protection is not None:
            cancel, move = protection["cancel_threshold"], protection["move_threshold"]
            provenance = {key: value for key, value in protection.items()
                          if key not in ("cancel_threshold", "move_threshold")}
        else:
            cancel, move = ((int(np.percentile(fill, 75)), int(np.percentile(fill, 50)))
                            if fill.size else (127, 127))
            provenance = {"threshold_source": "slice percentiles (75th cancel, 50th move)"}
        thresholds = {"protect": True, "cancel_threshold": cancel, "move_threshold": move}
        expected_actions = eth.protection_actions(fill, cancel_threshold=cancel,
                                                  move_threshold=move)
    rule = (dict(SAVING_RULE) if saving else
            {"threshold": int(policy["thresholds"]["tree_int8"]),
             "rebate_q": int(policy["integer_rebate_q"]["tree_int8"])})
    if saving:
        # Post (1) iff saving_tree_score > 0, else skip (0): the saving rule.
        expected_actions = (heads[:, 0] > 0).astype(np.int64)
    # The setup resets the streamed risk gate (killed); the configure command
    # arms it with the rule (the validation-chosen tree policy, or the saving
    # rule) and permissive demo limits.
    setup, configure, messages = slice_payloads(reference, policy, rule,
                                                setup_extra=thresholds)
    request(transport, setup)
    request(transport, configure)
    kinds = np.isin(events["kind"], ITCH_KINDS)
    # Credit-based pacing: a compressed replay can trigger decisions faster than
    # their replies leave on the wire, and the board drops replies once its
    # 8-entry queue is full. Before each datagram, wait (briefly) until at most
    # ``window`` expected decisions are unanswered. Lost replies still show up
    # as missing decisions and count gaps.
    # A payload also ends once it holds ``window`` expected decisions, since one
    # payload's decisions all arrive before the host can wait for replies.
    decision_messages = (np.cumsum(kinds) - 1)[replay.decision_index].tolist()
    packing = {"decision_messages": decision_messages, "max_decisions": window}
    expected_per = eth.decisions_per_datagram(
        decision_messages, eth.itch_datagram_counts(messages, **packing))
    records, sent_expected, pacing_stopped_at = [], 0, None
    started = time.perf_counter()
    for index, (payload, decisions) in enumerate(
            zip(eth.itch_datagrams(messages, **packing), expected_per)):
        deadline = time.perf_counter() + 0.5
        while pacing_stopped_at is None and window and sent_expected - len(records) > window:
            if time.perf_counter() >= deadline:
                # No reply for 0.5 s with decisions outstanding: the board has
                # stopped deciding (a fail-closed fault) or lost replies. Stop
                # pacing; the comparison below still reports what is missing.
                pacing_stopped_at = index
                break
            records += [eth.parse_itch_reply(data) for data in transport.poll(0.01)
                        if data[0] == 0xA0]
        transport.send(payload)
        sent_expected += decisions
        records += [eth.parse_itch_reply(data) for data in transport.poll(0.0)
                    if data[0] == 0xA0]
    while True:
        late = transport.poll(1.0)
        if not late:
            break
        records += [eth.parse_itch_reply(data) for data in late if data[0] == 0xA0]
    elapsed = time.perf_counter() - started
    # Match replies to expected decisions by timestamp, so one lost reply does
    # not shift every later comparison.
    received = {record["timestamp"]: record for record in records}
    expected = {int(stamp): i for i, stamp in enumerate(timestamps)}
    mlp_heads = None if mlp is None else integer_student_batch(mlp, quantized)
    heads_exact = {"features": 0, "tree": 0, "mlp": 0}
    exact, actions_exact, mismatches = 0, 0, []
    for stamp, i in expected.items():
        record = received.get(stamp)
        if record is None:
            continue
        want = {"features": quantized[i].tolist(), "heads": heads[i].tolist()}
        got = {"features": record["features"], "heads": [record["fill"], record["markout"]]}
        if mlp_heads is not None and got["features"] == want["features"]:
            heads_exact["features"] += 1
            heads_exact["tree"] += got["heads"] == want["heads"]
            heads_exact["mlp"] += got["heads"] == mlp_heads[i].tolist()
        if expected_actions is not None:
            actions_exact += record["action"] == eth.ACTIONS[expected_actions[i]]
        if got == want:
            exact += 1
        elif len(mismatches) < 5:
            mismatches.append({"index": i, "timestamp": stamp, "expected": want, "received": got})
    missing = sorted(set(expected) - set(received))
    # The board numbers its decisions; a gap means it decided but the reply
    # never reached the host (dropped from the reply FIFO or lost in transport).
    counts = sorted(record["count"] for record in records)
    count_gaps = sorted(set(range(counts[0], counts[-1] + 1)) - set(counts)) if counts else []
    unexpected = sorted(set(received) - set(expected))
    latency = np.asarray([record["latency_cycles"] for record in records], dtype=np.int64)
    by_action = {}
    for record in records:
        name = record["action"] + (" accepted" if record["accepted"] else "")
        cycles = by_action.setdefault(name, {})
        cycles[record["latency_cycles"]] = cycles.get(record["latency_cycles"], 0) + 1
    return {"symbol_file": str(events_path), "minutes_after_open": minutes,
            "ladder_base": ladder_base, "window": window,
            "pacing_stopped_at_datagram": pacing_stopped_at, "messages": len(messages),
            "decisions_expected": int(len(quantized)), "decisions_received": len(records),
            "decisions_bit_exact": int(exact), "replay_seconds": round(elapsed, 2),
            "missing_timestamps": missing[:20], "unexpected_timestamps": unexpected[:20],
            "decision_count_range": [counts[0], counts[-1]] if counts else None,
            "decision_count_gaps": count_gaps[:20],
            "first_mismatches": mismatches,
            "saving": None if not saving else {
                **rule, "rule": "post iff saving_tree_score > 0, else skip",
                "actions_bit_exact": int(actions_exact),
                "expected_actions": {eth.ACTIONS[k]: int(v) for k, v in
                                     zip(*np.unique(expected_actions, return_counts=True))}},
            "protection": None if not protect else {
                **thresholds, **provenance, "actions_bit_exact": int(actions_exact),
                "expected_actions": {eth.ACTIONS[k]: int(v) for k, v in
                                     zip(*np.unique(expected_actions, return_counts=True))}},
            **({} if mlp_heads is None else {"heads_exact": heads_exact}),
            "latency_cycles": {"min": int(latency.min()) if latency.size else None,
                               "p50": float(np.percentile(latency, 50)) if latency.size else None,
                               "p99": float(np.percentile(latency, 99)) if latency.size else None,
                               "max": int(latency.max()) if latency.size else None},
            "latency_histogram": {int(k): int(v) for k, v in
                                  zip(*np.unique(latency, return_counts=True))},
            "latency_by_action": by_action}


# --controls: the demo's buttons and switches, observed by a person at the board.
#
# Facts from the RTL (not from the guide): rtl/risk_gate.sv answers a killed
# gate with reason 1 (REASON_KILLED) before any limit check; BTNC drives the
# kill input of both risk gates (the INFER path's in eth_engine.sv and the
# streamed one in itch_decision_engine.sv), BTNU their arm input, and the gate
# stays killed until an arm with the kill input low. LED3 is the INFER gate's
# ``killed``; the VGA border is red while the streamed gate is killed. SW2
# with SW1:0 overrides only the ITCH path's model select
# (itch_system_core.sv); INFER (10) always runs the model it requests, and the
# A0 reply's model bits echo the requested model, not the switch. SW1:0 = 3
# selects the tree, as a requested model 3 does.
REASON_KILLED = 1
# The engine compares the 18-bit score with the low 18 bits of the threshold;
# -2**17 is the smallest such value, below every fill * (rebate - markout).
POST_ALWAYS_THRESHOLD = -(1 << 17)
CONTROL_PRICE = 1_000_000
SWITCH_SETTINGS = (
    {"sw2": 0, "sw1_0": 0, "expect": "tree"},          # SW2 off: the requested tree runs
    {"sw2": 1, "sw1_0": 0, "expect": "serial_mlp"},
    {"sw2": 1, "sw1_0": 1, "expect": "pipelined_mlp"},
    {"sw2": 1, "sw1_0": 2, "expect": "tree"},
    {"sw2": 1, "sw1_0": 3, "expect": "tree"},
)


def yes(answer):
    return answer.strip().lower() in ("y", "yes")


def control_configure(transport, *, arm):
    """Post on every score with permissive limits; arm the gates if asked."""
    return request(transport, eth.configure_request(
        threshold=POST_ALWAYS_THRESHOLD, rebate_q=0, order_shares=100,
        max_order_shares=1000, max_position=1_000_000, max_notional=10**12,
        reference_price=0, price_band=(1 << 32) - 1, arm=arm))


def control_post(transport, models, sequence):
    """Send golden vector 0 to the tree with the post-always threshold."""
    return eth.parse_infer_reply(request(transport, eth.infer_request(
        models["golden_inputs"][0], model=eth.MODEL_TREE, buy=True, sequence=sequence,
        timestamp=sequence, price=CONTROL_PRICE)))


def golden_heads(models, model):
    key = "golden_tree_outputs" if model == eth.MODEL_TREE else "golden_mlp_outputs"
    return list(models[key][0])


def check_switch_replay(result, expect, serial_cycles):
    """Failures of one switch setting's replay; ``expect`` names the model."""
    family = "tree" if expect == "tree" else "mlp"
    found = []
    received = result["decisions_received"]
    if not received or received != result["decisions_expected"]:
        found.append(f"{received} decisions received, {result['decisions_expected']} expected")
    heads = result["heads_exact"]
    if heads["features"] != received:
        found.append(f"{received - heads['features']} decisions with other features")
    if heads[family] != received:
        found.append(f"{received - heads[family]} decisions without the {family} heads")
    # Heads cannot tell the two MLP cores apart; the latency can: the serial
    # core alone takes ``serial_cycles`` model cycles, which the decision
    # latency includes.
    latency = result["latency_cycles"]
    if expect == "serial_mlp" and received and latency["min"] < serial_cycles:
        found.append(f"latency {latency['min']} cycles is below the serial MLP's "
                     f"{serial_cycles}")
    if expect != "serial_mlp" and received and latency["max"] >= serial_cycles:
        found.append(f"latency {latency['max']} cycles looks like the serial MLP")
    return found


def run_controls(transport, models, ask, replay, vga=True):
    """The interactive controls sequence; returns the transcript section.

    ``ask(message)`` shows a message to the person at the board and returns
    their answer; ``replay(setting)`` replays the ITCH slice and returns
    ``replay_itch``'s result with ``heads_exact``. A unit test drives both.
    ``vga`` False leaves the monitor out of every question (no monitor
    attached); the section then records ``vga_observed: false``.
    """
    steps, found = [], []

    def step(name, ok, detail, **extra):
        steps.append({"step": name, "ok": bool(ok), **detail, **extra})
        if not ok:
            found.append(f"controls {name}")

    def observe(name, question):
        answer = ask(question + " [y/n]")
        step(name, yes(answer), {"question": question, "answer": answer})

    sequence = 0
    for model, name in enumerate(eth.MODEL_NAMES):
        reply = eth.parse_infer_reply(request(transport, eth.infer_request(
            models["golden_inputs"][0], model=model, buy=True, sequence=sequence,
            timestamp=sequence, price=0)))
        sequence += 1
        heads = [reply["fill"], reply["markout"]]
        step(f"golden vector, {name}", heads == golden_heads(models, model),
             {"heads": heads, "expected": golden_heads(models, model)})

    ask("Controls check. Set SW2, SW1 and SW0 down (off)"
        + (" and keep the VGA monitor in view." if vga else ".") + " Press Enter when ready.")
    control_configure(transport, arm=True)
    reply = control_post(transport, models, sequence)
    sequence += 1
    step("armed by the host: post accepted", reply["post"] and reply["accepted"]
         and reply["reason"] == 0, {"reply": reply})

    if vga:
        observe("BTNC: LED3 on, VGA border red",
                "Press and release BTNC (kill). Is LED3 on and is the VGA border red?")
    else:
        observe("BTNC: LED3 on", "Press and release BTNC (kill). Is LED3 on?")
    reply = control_post(transport, models, sequence)
    sequence += 1
    step("BTNC: post refused with the kill reason", reply["post"] and not reply["accepted"]
         and reply["reason"] == REASON_KILLED,
         {"reply": reply, "expected_reason": REASON_KILLED})

    if vga:
        observe("BTNU: LED3 off, VGA border not red",
                "Press and release BTNU (arm). Is LED3 off and is the VGA border no longer"
                " red?")
    else:
        observe("BTNU: LED3 off", "Press and release BTNU (arm). Is LED3 off?")
    reply = control_post(transport, models, sequence)
    sequence += 1
    step("BTNU: post accepted again", reply["post"] and reply["accepted"]
         and reply["reason"] == 0, {"reply": reply})

    serial_cycles = int(models["latency_cycles"]["serial_mlp"])
    for setting in SWITCH_SETTINGS:
        label = f"SW2={setting['sw2']} SW1:0={setting['sw1_0']:02b}"
        ask(f"Set SW2={setting['sw2']}, SW1={setting['sw1_0'] >> 1},"
            f" SW0={setting['sw1_0'] & 1}. Press Enter when set.")
        # INFER ignores the switches: the tree request still returns the tree.
        reply = eth.parse_infer_reply(request(transport, eth.infer_request(
            models["golden_inputs"][0], model=eth.MODEL_TREE, buy=True, sequence=sequence,
            timestamp=sequence, price=0)))
        sequence += 1
        heads = [reply["fill"], reply["markout"]]
        step(f"{label}: INFER golden vector (switches do not apply)",
             heads == golden_heads(models, eth.MODEL_TREE),
             {"heads": heads, "expected": golden_heads(models, eth.MODEL_TREE)})
        result = replay(setting)
        problems = check_switch_replay(result, setting["expect"], serial_cycles)
        step(f"{label}: ITCH replay runs the {setting['expect']}", not problems,
             {"problems": problems, "replay": result}, **setting)
        if setting["sw2"] == 0 and vga:
            observe(f"{label}: VGA during the replay",
                    "During that replay, did the VGA show the feature bars, the two heads"
                    " and a latency histogram?")
        if setting["sw2"] == 0:
            observe(f"{label}: LED2 and LED4 off after a clean replay",
                    "Are LED2 (CRC error) and LED4 (book fault) off?")
    ask("Set SW2, SW1 and SW0 down (off) again. Press Enter when done.")
    return {"vga_observed": vga, "steps": steps, "failures": found}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--serial", help="COM port for the uart_itch bitstream, e.g. COM3")
    parser.add_argument("--baud", type=int, default=1_000_000)
    parser.add_argument("--board", default="192.168.1.128", help="eth bitstream address")
    parser.add_argument("--models", type=Path,
                        default=Path("rtl/generated/fpgafin_itch_models.json"))
    parser.add_argument("--artifacts", type=Path, default=Path("results/itch-models"))
    parser.add_argument("--itch", type=Path, help="extracted <symbol>.npz to replay")
    parser.add_argument("--minutes", type=float, default=30.0,
                        help="replay this many minutes after the open")
    parser.add_argument("--ladder-base", type=int, default=0)
    parser.add_argument("--candidate", type=int, default=0)
    parser.add_argument("--protect", action="store_true",
                        help="protection mode: check keep/cancel/move against the Python rule")
    parser.add_argument("--protection-report", type=Path,
                        help="with --protect: itch_protection report.json; the tree slot "
                             "holds the protection model and its thresholds apply")
    parser.add_argument("--protection-artifact", type=Path,
                        help="protection tree (default: protection-tree-int8.json next to "
                             "--protection-report)")
    parser.add_argument("--move-threshold", type=int,
                        help="with --protection-report: INT8 move threshold (default: the "
                             "cancel threshold, so no move fires)")
    parser.add_argument("--saving", type=Path,
                        help="the saving tree (saving-tree-int8.json) is in the tree slot: "
                             "check its heads and the saving rule (T71)")
    parser.add_argument("--echo-only", action="store_true",
                        help="link check: send one echo and stop")
    parser.add_argument("--window", type=int, default=4,
                        help="max unanswered expected decisions before the next datagram"
                             " (0: send at full speed)")
    parser.add_argument("--controls", action="store_true",
                        help="interactive buttons and switches check (needs a person at"
                             " the board and --itch); replaces the golden-vector sweep")
    parser.add_argument("--no-vga", action="store_true",
                        help="with --controls: no monitor attached; skip the VGA questions")
    parser.add_argument("--bitstream", type=Path,
                        help="the programmed .bit file; its SHA-256 goes in the transcript")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.controls and not args.itch:
        parser.error("--controls needs --itch for the switch check")
    if args.no_vga and not args.controls:
        parser.error("--no-vga needs --controls")
    if args.protection_report and not args.protect:
        parser.error("--protection-report needs --protect")
    if (args.protection_artifact or args.move_threshold is not None) and \
            not args.protection_report:
        parser.error("--protection-artifact and --move-threshold need --protection-report")
    if args.saving and (args.protect or args.controls):
        parser.error("--saving runs the posting-mode saving rule; not with --protect or "
                     "--controls")
    loaded = None
    if not args.echo_only:
        try:
            loaded = load_models(args.models, args.artifacts, args.protection_report,
                                 args.protection_artifact, args.move_threshold,
                                 saving_artifact=args.saving)
        except ValueError as error:
            raise SystemExit(str(error)) from error
    transport = (SerialTransport(args.serial, args.baud) if args.serial
                 else UdpTransport(args.board))
    transcript = {"label": "provisional-smoke-hardware",
                  "transport": f"serial {args.serial} {args.baud}" if args.serial
                  else f"udp {args.board}",
                  "clock_hz": eth.CLOCK_HZ}
    if args.bitstream:
        transcript["bitstream"] = str(args.bitstream)
        transcript["bitstream_sha256"] = file_sha256(args.bitstream)
    transcript["echo_ok"] = request(transport, bytes([eth.ECHO]) + b"nexys") == \
        bytes([0x81]) + b"nexys"
    if args.echo_only:
        return finish(transcript, args.output)
    models, mlp, tree, protection = loaded
    transcript["models_file"] = str(args.models)
    transcript["tree_role"] = models.get("tree_role", "posting")
    transcript["tree_artifact_sha256"] = models["tree_artifact_sha256"]
    if args.saving:
        transcript["saving_artifact"] = str(args.saving)
        transcript["saving_artifact_sha256"] = models["saving_artifact_sha256"]
    if args.controls:
        policy = json.loads((args.artifacts / "policy.json").read_text())

        def replay(setting):
            return replay_itch(transport, args.itch, policy, tree, candidate=args.candidate,
                               minutes=args.minutes, ladder_base=args.ladder_base,
                               window=args.window, mlp=mlp)

        transcript["controls"] = run_controls(
            transport, models, lambda message: input(message + " "), replay,
            vga=not args.no_vga)
        return finish(transcript, args.output)
    transcript["models"] = check_models(transport, models, mlp, tree)
    if args.itch:
        policy = json.loads((args.artifacts / "policy.json").read_text())
        transcript["itch_replay"] = replay_itch(
            transport, args.itch, policy, tree, candidate=args.candidate,
            minutes=args.minutes, ladder_base=args.ladder_base, protect=args.protect,
            window=args.window, protection=protection, saving=bool(args.saving))
    return finish(transcript, args.output)


def load_models(models_path, artifacts, protection_report=None, protection_artifact=None,
                move_threshold=None, saving_artifact=None):
    """(models, mlp, tree, protection thresholds or None), checked against each other.

    The tree is the posting ``tree-int8.json`` or, with ``protection_report``,
    the protection artifact, or, with ``saving_artifact``, the single-head
    saving tree; the models file must name the same artifacts (and
    ``tree_role: protection`` or ``saving``), and its recorded golden tree
    outputs must equal the tree slot's integer reference. Raises ValueError.
    """
    models = json.loads(Path(models_path).read_text(encoding="utf-8"))
    mlp = json.loads((Path(artifacts) / "mlp-int8.json").read_text(encoding="utf-8"))
    role = models.get("tree_role", "posting")
    protection = None
    if saving_artifact is not None:
        if protection_report is not None:
            raise ValueError("give either a saving artifact or a protection report")
        if role != "saving":
            raise ValueError(f"{models_path} records tree_role {role!r}, not 'saving': "
                             "generate the cores with src.commands.saving_board_rtl")
        tree = json.loads(Path(saving_artifact).read_text(encoding="utf-8"))
        if (mlp["artifact_sha256"], file_sha256(saving_artifact)) != (
                models["mlp_artifact_sha256"], models["saving_artifact_sha256"]):
            raise ValueError(f"generated RTL ({models_path}) does not match the artifacts "
                             f"({artifacts}/mlp-int8.json, {saving_artifact})")
        inputs = np.asarray(models["golden_inputs"], dtype=np.int64)
        if tree_heads(tree, inputs).tolist() != models["golden_tree_outputs"]:
            raise ValueError(f"{models_path}: golden tree outputs differ from {saving_artifact}")
        return models, mlp, tree, None
    if role == "saving":
        raise ValueError(f"{models_path} holds the saving tree; pass --saving")
    if protection_report is None:
        if role != "posting":
            raise ValueError(f"{models_path} holds a {role} tree; pass --protect "
                             "--protection-report")
        tree_path = Path(artifacts) / "tree-int8.json"
    else:
        if role != "protection":
            raise ValueError(f"{models_path} records tree_role {role!r}, not 'protection': "
                             "generate the cores with generate_itch_rtl --tree-artifact")
        report = json.loads(Path(protection_report).read_text(encoding="utf-8"))
        tree_path = (Path(protection_artifact) if protection_artifact
                     else Path(protection_report).parent / "protection-tree-int8.json")
        protection = {**report_protection_thresholds(report, move_threshold),
                      "report": str(protection_report), "artifact": str(tree_path)}
    tree = json.loads(tree_path.read_text(encoding="utf-8"))
    if (mlp["artifact_sha256"], tree["artifact_sha256"]) != (models["mlp_artifact_sha256"],
                                                              models["tree_artifact_sha256"]):
        raise ValueError(f"generated RTL ({models_path}) does not match the artifacts "
                         f"({artifacts}/mlp-int8.json, {tree_path})")
    inputs = np.asarray(models["golden_inputs"], dtype=np.int64)
    if tree_student_batch(tree, inputs).tolist() != models["golden_tree_outputs"]:
        raise ValueError(f"{models_path}: golden tree outputs differ from {tree_path}")
    if protection is not None:
        protection["artifact_sha256"] = tree["artifact_sha256"]
    return models, mlp, tree, protection


def failures(transcript):
    found = [] if transcript["echo_ok"] else ["echo reply does not match"]
    for name, result in transcript.get("models", {}).items():
        if result["mismatches"]:
            found.append(f"{name}: {result['mismatches']} of {result['vectors']} golden "
                         "vectors differ")
    replay = transcript.get("itch_replay")
    if replay:
        received = replay["decisions_received"]
        if replay["decisions_bit_exact"] != received:
            found.append(f"itch replay: {received - replay['decisions_bit_exact']} decisions "
                         "not bit-exact")
        if received != replay["decisions_expected"] or replay["unexpected_timestamps"]:
            found.append(f"itch replay: {received} decisions received, "
                         f"{replay['decisions_expected']} expected")
        for rule in ("protection", "saving"):
            checked = replay.get(rule)
            if checked and checked["actions_bit_exact"] != received:
                found.append(f"itch replay: {received - checked['actions_bit_exact']} "
                             f"{rule} actions differ")
    found += transcript.get("controls", {}).get("failures", [])
    return found


def finish(transcript, output):
    transcript["failures"] = failures(transcript)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(transcript, indent=1) + "\n")
    print(json.dumps(transcript, indent=1))
    return 1 if transcript["failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

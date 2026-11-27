"""Host side of the Nexys Ethernet model protocol (plain bytes in, bytes out).

Frames are Ethernet II / IPv4 (no options) / UDP. Payload commands are
documented in ``boards/nexys_a7/eth_engine.sv`` and the board guide. These
functions build and check frames for both RTL simulation (as RMII dibits)
and the real board (as UDP payloads through the OS socket).
"""

import math
import struct
import zlib

import numpy as np

BOARD_MAC = bytes.fromhex("020000465047")
BOARD_IP = bytes([192, 168, 1, 128])
BOARD_PORT = 5001

ECHO, INFER, ITCH, CONFIGURE, REPORT = 0x01, 0x10, 0x20, 0x30, 0x40
MODEL_SERIAL, MODEL_PIPELINED, MODEL_TREE = 0, 1, 2
MODEL_NAMES = ("serial_mlp", "pipelined_mlp", "tree")
CLOCK_HZ = 50_000_000      # system-core clock on both itch-v1 designs (cycles in replies)


def ipv4_checksum(header):
    total = sum(struct.unpack(f">{len(header) // 2}H", header))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return (~total) & 0xFFFF


def udp_frame(payload, *, source_mac, source_ip, source_port, destination_mac=BOARD_MAC,
              destination_ip=BOARD_IP, destination_port=BOARD_PORT):
    """Ethernet frame without FCS."""
    udp = struct.pack(">HHHH", source_port, destination_port, 8 + len(payload), 0) + payload
    header = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, 0x4000, 64, 17, 0,
                         source_ip, destination_ip)
    header = header[:10] + struct.pack(">H", ipv4_checksum(header)) + header[12:]
    return destination_mac + source_mac + b"\x08\x00" + header + udp


def with_fcs(frame):
    padded = frame + bytes(max(0, 60 - len(frame)))
    return padded + struct.pack("<I", zlib.crc32(padded) & 0xFFFFFFFF)


def rmii_dibits(frame_with_fcs):
    """Preamble, SFD, and bytes as RMII dibits (LSB first)."""
    data = bytes([0x55] * 7 + [0xD5]) + frame_with_fcs
    return [(byte >> shift) & 3 for byte in data for shift in (0, 2, 4, 6)]


def frames_from_dibits(samples):
    """Split captured ``(tx_en, dibit)`` samples into frames (bytes after SFD)."""
    frames, current = [], None
    for enabled, dibit in samples:
        if enabled:
            current = [] if current is None else current
            current.append(dibit)
        elif current is not None:
            frames.append(current)
            current = None
    decoded = []
    for dibits in frames:
        data = bytes(sum(dibits[i + k] << (2 * k) for k in range(4))
                     for i in range(0, len(dibits) - 3, 4))
        start = data.index(0xD5) + 1
        decoded.append(data[start:])
    return decoded


def parse_reply(frame):
    """Check FCS and IPv4 checksum; return ``(udp_payload, header_fields)``."""
    body, fcs = frame[:-4], frame[-4:]
    if struct.pack("<I", zlib.crc32(body) & 0xFFFFFFFF) != fcs:
        raise ValueError("bad FCS")
    if body[12:14] != b"\x08\x00" or ipv4_checksum(body[14:34]) != 0:
        raise ValueError("bad IPv4 header")
    length = struct.unpack(">H", body[38:40])[0] - 8
    return body[42:42 + length], {"destination_mac": body[:6], "source_mac": body[6:12],
                                  "source_ip": body[26:30], "destination_ip": body[30:34],
                                  "source_port": struct.unpack(">H", body[34:36])[0],
                                  "destination_port": struct.unpack(">H", body[36:38])[0]}


def infer_request(features, *, model, buy, sequence, timestamp, price):
    if len(features) != 20 or any(not -128 <= int(v) <= 127 for v in features):
        raise ValueError("20 signed INT8 features are required")
    return struct.pack("<BBHQ20bI", INFER, (model & 3) | (0x80 if buy else 0), sequence,
                       timestamp, *[int(v) for v in features], price)


def parse_infer_reply(payload):
    (kind, flags, sequence, timestamp, fill, markout, post, accept, reason, latency,
     model_cycles) = struct.unpack("<BBHQbbBBBII", payload[:25])
    if kind != 0x90:
        raise ValueError(f"unexpected reply type {kind:#x}")
    return {"model": flags & 3, "buy": bool(flags & 0x80), "sequence": sequence,
            "timestamp": timestamp, "fill": fill, "markout": markout, "post": bool(post),
            "accepted": bool(accept), "reason": reason, "latency_cycles": latency,
            "model_cycles": model_cycles}


def configure_request(*, threshold, rebate_q, order_shares, max_order_shares, max_position,
                      max_notional, reference_price, price_band, arm=False, kill=False):
    return struct.pack("<BibIIIQIIB", CONFIGURE, threshold, rebate_q, order_shares,
                       max_order_shares, max_position, max_notional, reference_price,
                       price_band, (1 if arm else 0) | (2 if kill else 0))


def report_request(*, fill, buy, shares):
    return struct.pack("<BBI", REPORT, (1 if fill else 0) | (2 if buy else 0), shares)


def parse_report_reply(payload):
    kind, position, open_buy, open_sell = struct.unpack("<BiII", payload[:13])
    if kind not in (0xC0, 0xC1):
        raise ValueError(f"unexpected reply type {kind:#x}")
    return {"accepted": kind == 0xC0, "position": position, "open_buy": open_buy,
            "open_sell": open_sell}


def expected_decision(fill, markout, *, rebate_q, threshold):
    """The engine's integer posting rule (``itch_models.integer_score``)."""
    return fill * (rebate_q - markout) > threshold


ACTIONS = ("skip_or_keep", "post", "cancel", "move")


def int8_protection_threshold(threshold):
    """The engine's signed 8-bit threshold equivalent to ``score > threshold``.

    The protection study (``src.research.itch_protection.first_trigger``)
    triggers when an INT8 head exceeds a real threshold (a validation
    quantile, possibly fractional). For
    an integer score ``s``, ``s > t`` holds exactly when ``s > floor(t)``; values
    at or above 127 never trigger and stay 127. Below -128 every score would
    trigger, which the engine's ``>`` cannot express, so that raises.
    """
    value = math.floor(float(threshold))
    if value < -128:
        raise ValueError(f"threshold {threshold} is below the INT8 range")
    return min(value, 127)


def protection_actions(fill, *, cancel_threshold, move_threshold):
    """Protection-mode action codes (``ACTIONS`` indices) for INT8 head-0 scores.

    CANCEL when the score exceeds ``cancel_threshold``, else MOVE when it
    exceeds ``move_threshold``, else KEEP (``itch_decision_engine.sv``).
    """
    fill = np.asarray(fill, dtype=np.int64)
    return np.where(fill > cancel_threshold, 2, np.where(fill > move_threshold, 3, 0))


def itch_setup_request(*, locate, ladder_base, buy, offset, model, spacing_ns,
                       open_exclusion_ns, last_decision_ns, max_spread, shifts,
                       protect=False, cancel_threshold=127, move_threshold=127):
    if len(shifts) != 20 or any(not 0 <= int(s) <= 40 for s in shifts):
        raise ValueError("20 shifts in [0, 40] are required")
    flags = (1 if buy else 0) | (2 if offset else 0) | ((model & 3) << 2) | (
        16 if protect else 0)
    return (struct.pack("<BHIB", 0x31, locate, ladder_base, flags)
            + spacing_ns.to_bytes(6, "little") + open_exclusion_ns.to_bytes(6, "little")
            + last_decision_ns.to_bytes(6, "little") + bytes([max_spread])
            + bytes(int(s) for s in shifts)
            + struct.pack("<bb", cancel_threshold, move_threshold))


def _pack_itch(messages, limit, decision_messages=(), max_decisions=0):
    """Yield (payload, message count) for each command-0x20 UDP payload.

    With ``max_decisions``, a payload also ends after the message that brings it
    to that many expected decisions (``decision_messages`` are their indices).
    """
    decisions_at = set(decision_messages) if max_decisions else set()
    current, count, decisions = bytearray([ITCH]), 0, 0
    for index, message in enumerate(messages):
        record = struct.pack(">H", len(message)) + message
        if len(current) + len(record) > limit:
            yield bytes(current), count
            current, count, decisions = bytearray([ITCH]), 0, 0
        current += record
        count += 1
        if index in decisions_at:
            decisions += 1
            if decisions >= max_decisions:
                yield bytes(current), count
                current, count, decisions = bytearray([ITCH]), 0, 0
    if count:
        yield bytes(current), count


def itch_datagrams(messages, limit=1400, decision_messages=(), max_decisions=0):
    """Pack length-prefixed ITCH messages into command-0x20 UDP payloads.

    ``max_decisions`` (with ``decision_messages``) caps the expected decisions
    per payload, so that one payload cannot overflow the board's reply queue.
    """
    return [payload for payload, _ in
            _pack_itch(messages, limit, decision_messages, max_decisions)]


def itch_datagram_counts(messages, limit=1400, decision_messages=(), max_decisions=0):
    """Number of messages in each payload that ``itch_datagrams`` would build."""
    return [count for _, count in
            _pack_itch(messages, limit, decision_messages, max_decisions)]


def decisions_per_datagram(decision_messages, counts):
    """Expected decisions per datagram, given each decision's message index.

    ``decision_messages`` holds, for every expected decision, the index (into
    the encoded message list) of the message that triggers it; ``counts`` is
    ``itch_datagram_counts``. A host can use this to keep the number of
    unanswered decisions below the board's reply queue.
    """
    ends, per, datagram = [], [0] * len(counts), 0
    total = 0
    for count in counts:
        total += count
        ends.append(total)
    for message in sorted(decision_messages):
        while datagram < len(ends) and message >= ends[datagram]:
            datagram += 1
        if datagram == len(ends):
            raise ValueError(f"decision message {message} is beyond the last datagram")
        per[datagram] += 1
    return per


def parse_itch_reply(payload):
    if payload[0] != 0xA0:
        raise ValueError(f"unexpected reply type {payload[0]:#x}")
    flags = payload[1]
    timestamp = int.from_bytes(payload[2:8], "little")
    features = list(struct.unpack("<20b", payload[8:28]))
    fill, markout, action, accept, reason, latency, count = struct.unpack("<bbBBBII",
                                                                          payload[28:41])
    return {"buy": bool(flags & 0x80), "offset": (flags >> 6) & 1, "model": flags & 3,
            "timestamp": timestamp, "features": features, "fill": fill, "markout": markout,
            "action": ACTIONS[action & 3], "post": action in (1, 3),
            "accepted": bool(accept), "reason": reason, "latency_cycles": latency,
            "count": count}


def encode_events(events):
    """Re-encode decoded book events (``src.data.itch`` columns) as ITCH messages."""
    from ..data.itch import encode_message, stock_name
    out = []
    for i in range(len(events["kind"])):
        kind = chr(int(events["kind"][i]))
        common = {"locate": int(events["locate"][i]),
                  "timestamp_ns": int(events["timestamp_ns"][i])}
        if kind == "S":
            out.append(encode_message("S", timestamp_ns=common["timestamp_ns"],
                                      event=chr(int(events["aux"][i]))))
        elif kind == "H":
            out.append(encode_message("H", **common, symbol=stock_name(events["stock"][i]),
                                      state=chr(int(events["aux"][i]))))
        elif kind in "AF":
            out.append(encode_message(kind, **common, ref=int(events["ref"][i]),
                                      side="B" if events["side"][i] == 1 else "S",
                                      shares=int(events["shares"][i]),
                                      symbol=stock_name(events["stock"][i]),
                                      price=int(events["price"][i])))
        elif kind == "E":
            out.append(encode_message("E", **common, ref=int(events["ref"][i]),
                                      shares=int(events["shares"][i]),
                                      match=int(events["match"][i])))
        elif kind == "C":
            out.append(encode_message("C", **common, ref=int(events["ref"][i]),
                                      shares=int(events["shares"][i]),
                                      match=int(events["match"][i]),
                                      printable=chr(int(events["aux"][i])),
                                      price=int(events["price"][i])))
        elif kind == "X":
            out.append(encode_message("X", **common, ref=int(events["ref"][i]),
                                      shares=int(events["shares"][i])))
        elif kind == "D":
            out.append(encode_message("D", **common, ref=int(events["ref"][i])))
        elif kind == "U":
            out.append(encode_message("U", **common, ref=int(events["ref"][i]),
                                      new_ref=int(events["new_ref"][i]),
                                      shares=int(events["shares"][i]),
                                      price=int(events["price"][i])))
    return out


def _crc16_ccitt_false(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def uart_frame(payload):
    """Frame one payload for ``boards/nexys_a7/uart_payload_link.sv``."""
    if not 1 <= len(payload) <= 1500:
        raise ValueError("UART payloads are 1..1500 bytes")
    body = struct.pack("<H", len(payload)) + payload
    return b"\xa5\x5a" + body + struct.pack("<H", _crc16_ccitt_false(body))


def uart_payloads(stream):
    """Split a received byte stream into checked payloads; return (payloads, rest)."""
    payloads, position = [], 0
    data = bytes(stream)
    while True:
        start = data.find(b"\xa5\x5a", position)
        if start < 0:
            # Keep a trailing A5: a read can end between the two sync bytes.
            return payloads, b"\xa5" if data[position:].endswith(b"\xa5") else b""
        if start + 4 > len(data):
            return payloads, data[start:]
        length = struct.unpack("<H", data[start + 2:start + 4])[0]
        end = start + 4 + length + 2
        if end > len(data):
            return payloads, data[start:]
        body = data[start + 2:start + 4 + length]
        crc = struct.unpack("<H", data[end - 2:end])[0]
        if crc == _crc16_ccitt_false(body):
            payloads.append(data[start + 4:start + 4 + length])
            position = end
        else:
            position = start + 1

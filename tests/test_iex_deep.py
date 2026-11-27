import struct
import unittest
from datetime import date

import numpy as np

from src.data import iex_deep
from src.data.itch import (
    ADD,
    BROKEN_TRADE,
    CANCEL,
    DELETE,
    EVENT_FIELDS,
    EXECUTED,
    EXECUTED_WITH_PRICE,
    REPLACE,
    SYSTEM_EVENT,
    TRADE,
    TRADING_ACTION,
    stock_code,
)

# DEEP+ v1.06 example fields: 2016-08-23 15:32:04.912754610 Eastern, ZIEXT, $99.05.
TS = bytes.fromhex("b28fa5a0ab866d14")
SYMBOL = bytes.fromhex("5a49455854202020")
PRICE = bytes.fromhex("241d0f0000000000")
ORDER = bytes.fromhex("968f060000000000")   # 429974
COLUMN = {name: i for i, name in enumerate(EVENT_FIELDS)}


def ts(offset=0):
    return struct.pack("<q", struct.unpack("<q", TS)[0] + offset)


def add(order=ORDER, side=b"8", size=100, price=PRICE, t=0):
    return b"a" + side + ts(t) + SYMBOL + order + struct.pack("<I", size) + price


def modify(flags, size, price=PRICE, order=ORDER, t=0):
    return b"M" + bytes([flags]) + ts(t) + SYMBOL + order + struct.pack("<I", size) + price


def delete(order=ORDER, t=0):
    return b"R\x00" + ts(t) + SYMBOL + order


def executed(size, price=PRICE, order=ORDER, trade=7, t=0):
    return (b"L\x00" + ts(t) + SYMBOL + order + struct.pack("<I", size) + price
            + struct.pack("<q", trade))


def trade(size=50, trade_id=9, kind=b"T", t=0):
    return kind + b"\x00" + ts(t) + SYMBOL + struct.pack("<I", size) + PRICE + struct.pack(
        "<q", trade_id)


def system(code, t=0):
    return b"S" + code + ts(t)


def status(code, t=0):
    return b"H" + code + ts(t) + SYMBOL + b"    "


def clear(t=0):
    return b"C\x00" + ts(t) + SYMBOL


def segment(messages, first_seq):
    body = b"".join(struct.pack("<H", len(m)) + m for m in messages)
    header = struct.pack("<BBHIIHHqqq", 1, 0, iex_deep.IEX_TP_PROTOCOL, 1, 1, len(body),
                         len(messages), 0, first_seq, 0)
    return header + body


def packet(payload, vlan=False):
    udp = struct.pack(">HHHH", 1, 10378, 8 + len(payload), 0) + payload
    ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, 0, 64, 17, 0,
                     b"\x01\x02\x03\x04", b"\xe9\xd7\x15\x08") + udp
    eth = b"\x01" * 12 + (b"\x81\x00\x00\x01" if vlan else b"") + b"\x08\x00"
    return eth + ip


def block(kind, body):
    body += b"\x00" * (-len(body) % 4)
    total = 12 + len(body)
    return struct.pack("<II", kind, total) + body + struct.pack("<I", total)


def pcapng(packets, link=1):
    out = block(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
    out += block(1, struct.pack("<HHI", link, 0, 65535))
    for i, data in enumerate(packets):
        out += block(6, struct.pack("<IIIII", 0, 0, 1000 + i, len(data), len(data)) + data)
    return out


def other_symbol_add():
    return b"a8" + TS + b"OTHER   " + ORDER + struct.pack("<I", 1) + PRICE


class EasternMidnightTest(unittest.TestCase):
    def test_spec_example_is_15_32_eastern_daylight_time(self):
        epoch = struct.unpack("<q", TS)[0]
        since = epoch - iex_deep.eastern_midnight_epoch_ns("2016-08-23")
        self.assertEqual(since, ((15 * 60 + 32) * 60 + 4) * 10**9 + 912_754_610)

    def test_standard_time_and_switch_days(self):
        utc = (date(2025, 12, 8) - date(1970, 1, 1)).days * iex_deep.NS_PER_DAY
        self.assertEqual(iex_deep.eastern_midnight_epoch_ns("2025-12-08") - utc,
                         5 * iex_deep.NS_PER_HOUR)
        # 2025: DST from 2025-03-09 to 2025-11-02; midnight of each switch day is
        # still on the old offset.
        for day, hours in (("2025-03-09", 5), ("2025-03-10", 4), ("2025-11-02", 4),
                           ("2025-11-03", 5)):
            utc = (date.fromisoformat(day) - date(1970, 1, 1)).days * iex_deep.NS_PER_DAY
            self.assertEqual(iex_deep.eastern_midnight_epoch_ns(day) - utc,
                             hours * iex_deep.NS_PER_HOUR, day)


class ScannerTest(unittest.TestCase):
    def capture(self):
        first = segment([system(b"R"), add(), other_symbol_add(), modify(1, 60)], 1)
        second = segment([executed(10), delete()], 5)          # sequence 5: no gap
        third = segment([trade()], 9)                          # 7 and 8 are missing
        return pcapng([packet(first), packet(second, vlan=True), packet(third)])

    def test_keeps_symbol_and_system_messages_and_counts_gaps(self):
        scanner = iex_deep.DeepPlusScanner(["ZIEXT"])
        rows = scanner.feed(self.capture())
        counters = scanner.finish()
        kinds = [chr(k) for k in rows[:, 2]]
        self.assertEqual(kinds, ["S", "a", "M", "L", "R", "T"])
        self.assertEqual(counters["messages"], 7)
        self.assertEqual(counters["kept"], 6)
        self.assertEqual(counters["sequence_gaps"], 1)
        self.assertEqual(counters["gap_messages"], 2)
        a = rows[1]
        self.assertEqual((a[3], a[4], a[5], a[6]), (ord("8"), 429974, 100, 990500))
        self.assertEqual(a[1], stock_code("ZIEXT"))
        self.assertEqual(rows[3, 7], 7)                        # trade id
        self.assertEqual(rows[1, 8], 1000)                     # capture time (EPB)

    def test_chunk_boundaries_do_not_change_rows(self):
        data = self.capture()
        whole = iex_deep.DeepPlusScanner(["ZIEXT"]).feed(data)
        scanner = iex_deep.DeepPlusScanner(["ZIEXT"], capacity=20)
        parts = [scanner.feed(data[i:i + 7]) for i in range(0, len(data), 7)]
        scanner.finish()
        np.testing.assert_array_equal(np.concatenate(parts), whole)

    def test_rejects_non_pcapng_and_non_ethernet(self):
        with self.assertRaises(ValueError):
            iex_deep.DeepPlusScanner(["ZIEXT"]).feed(b"\xd4\xc3\xb2\xa1" + b"\x00" * 20)
        with self.assertRaises(ValueError):
            iex_deep.DeepPlusScanner(["ZIEXT"]).feed(pcapng([], link=101))

    def test_block_larger_than_the_buffer_fails(self):
        with self.assertRaises(ValueError):
            iex_deep.DeepPlusScanner(["ZIEXT"], capacity=1).feed(self.capture())

    def test_trailing_bytes_fail(self):
        scanner = iex_deep.DeepPlusScanner(["ZIEXT"])
        scanner.feed(self.capture()[:-3])
        with self.assertRaises(ValueError):
            scanner.finish()


def convert(messages, day="2016-08-23"):
    scanner = iex_deep.DeepPlusScanner(["ZIEXT"])
    raw = scanner.feed(pcapng([packet(segment(messages, 1))]))
    converter = iex_deep.DeepPlusConverter("ZIEXT", day)
    converter.feed(raw)
    return converter.finish()


class ConverterTest(unittest.TestCase):
    def test_mapping_onto_itch_events(self):
        other = bytes.fromhex("978f060000000000")
        better = struct.pack("<q", 990400)
        rows, q = convert([
            system(b"R"), status(b"T"), add(),
            modify(1, 60, t=1),                 # kept priority, size down -> CANCEL 40
            modify(0, 60, price=better, t=2),   # reset -> REPLACE to a new ref
            executed(10, price=better, t=3),    # same price -> EXECUTED
            executed(5, price=PRICE, t=4),      # differs from resting -> EXECUTED_WITH_PRICE
            add(order=other, side=b"5", size=30, t=5),
            trade(t=6), trade(kind=b"B", t=7),
            delete(t=8), clear(t=9),
        ])
        c = {name: rows[:, i] for name, i in COLUMN.items()}
        self.assertEqual(list(c["kind"]), [SYSTEM_EVENT, TRADING_ACTION, ADD, CANCEL, REPLACE,
                                           EXECUTED, EXECUTED_WITH_PRICE, ADD, TRADE,
                                           BROKEN_TRADE, DELETE, DELETE])
        self.assertEqual(c["aux"][0], ord("Q"))                 # start of regular hours
        self.assertEqual(c["aux"][1], ord("T"))
        self.assertEqual(c["timestamp_ns"][0],
                         ((15 * 60 + 32) * 60 + 4) * 10**9 + 912_754_610)
        self.assertEqual((c["side"][2], c["shares"][2], c["price"][2]), (1, 100, 990500))
        self.assertEqual(c["shares"][3], 40)
        self.assertEqual((c["ref"][4], c["new_ref"][4], c["price"][4]), (1, 2, 990400))
        self.assertEqual((c["ref"][5], c["shares"][5]), (2, 10))
        self.assertEqual((c["price"][6], c["aux"][6]), (990500, ord("Y")))
        self.assertEqual(c["side"][7], -1)
        self.assertEqual((c["side"][8], c["shares"][8], c["match"][8]), (0, 50, 9))
        self.assertEqual(list(c["ref"][10:]), [2, 3])           # delete 429974, then clear
        self.assertEqual(q["modify_kept_decrease"], 1)
        self.assertEqual(q["modify_reset"], 1)
        self.assertEqual(q["executions_price_differs"], 1)
        self.assertEqual(q["nondisplayed_trades"], 1)
        self.assertEqual(q["clear_book_deleted"], 1)
        self.assertEqual(q["resting_at_end"], 0)

    def test_anomalies_are_counted_not_emitted(self):
        rows, q = convert([delete(), executed(5), add(), executed(500), add(),
                           modify(1, 100), modify(1, 200)])
        kinds = [chr(k) for k in rows[:, COLUMN["kind"]]]
        self.assertEqual(kinds, ["A", "E", "A", "U"])
        self.assertEqual(q["unknown_reference"], 2)
        self.assertEqual(q["overfill"], 1)
        self.assertEqual(q["modify_noop"], 1)              # same size and price
        self.assertEqual(q["duplicate_add"], 0)            # first add was fully executed
        self.assertEqual(q["modify_kept_other"], 1)        # kept priority, size up


if __name__ == "__main__":
    unittest.main()


class ExtractCommandTest(unittest.TestCase):
    def test_extract_writes_itch_layout_manifest_and_quality(self):
        import gzip
        import json
        import tempfile
        from pathlib import Path

        from src.commands import iex_extract
        from src.commands.itch_extract import load_events

        # The executed message carries an earlier timestamp than the add before it:
        # feed order is kept and its time is raised (time_clamped).
        capture = pcapng([packet(segment([system(b"R"), add(t=5), executed(10, t=1)], 1))])
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "x_DPLS.pcap.gz"
            raw.write_bytes(gzip.compress(capture))
            universe = Path(tmp) / "u.json"
            universe.write_text(json.dumps({"symbols": ["ZIEXT", "NOPE"]}))
            out = Path(tmp) / "derived"
            iex_extract.main(["extract", str(raw), "--day", "2016-08-23", "--universe",
                              str(universe), "--output-dir", str(out)])
            manifest = json.loads((out / "manifest.json").read_text())
            quality = json.loads((out / "quality.json").read_text())
            events = load_events(out / "ZIEXT.npz")
        self.assertEqual(manifest["missing_symbols"], ["NOPE"])
        self.assertEqual(manifest["venue"], "iex")
        self.assertEqual(list(events["kind"]), [SYSTEM_EVENT, ADD, EXECUTED])
        self.assertTrue((np.diff(events["timestamp_ns"]) >= 0).all())
        self.assertEqual(events["timestamp_ns"][1], events["timestamp_ns"][2])
        self.assertEqual(quality["per_symbol"]["ZIEXT"]["time_clamped"], 1)
        self.assertEqual(quality["scan"]["kept"], 3)


class RobustnessTest(unittest.TestCase):
    def test_replayed_segment_is_skipped_and_truncated_packet_counted(self):
        first = segment([system(b"R"), add()], 1)
        replay = segment([system(b"R"), add()], 1)          # same sequence numbers again
        short = block(6, struct.pack("<IIIII", 0, 0, 0, 20, 20) + b"\x00" * 20)
        data = pcapng([packet(first), packet(replay)])[:-0 or None] + short
        scanner = iex_deep.DeepPlusScanner(["ZIEXT"])
        rows = scanner.feed(data)
        counters = scanner.finish()
        self.assertEqual(len(rows), 2)
        self.assertEqual(counters["duplicate_segments"], 1)
        self.assertEqual(counters["sequence_gaps"], 0)
        self.assertEqual(counters["truncated_segments"], 1)

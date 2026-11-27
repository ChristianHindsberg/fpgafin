import random
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

from src.data.itch import ItchScanner, encode_message, events_as_columns, frame
from tests.rtl_sim import requires_iverilog, simulate

ROOT = Path(__file__).resolve().parents[1]
LOCATE = 7
KEPT = {ord(kind) for kind in "SHAFECXDU"}


def random_messages(seed=5, count=400):
    rng = random.Random(seed)
    messages = [encode_message("S", timestamp_ns=1, event="O"),
                encode_message("R", locate=LOCATE, timestamp_ns=2, symbol="TEST"),
                encode_message("H", locate=LOCATE, timestamp_ns=3, symbol="TEST", state="T")]
    t = 1_000
    for number in range(count):
        t += rng.randint(0, 5_000_000)
        locate = LOCATE if rng.random() < 0.8 else 8
        kind = rng.choice("AFECXDUPQBS")
        common = {"locate": 0 if kind == "S" else locate, "timestamp_ns": t}
        ref = rng.randint(1, (1 << 40))
        if kind in "AF":
            messages.append(encode_message(kind, **common, ref=ref, side=rng.choice("BS"),
                                           shares=rng.randint(1, 1 << 31), symbol="TEST",
                                           price=rng.randint(1, 1 << 31)))
        elif kind == "E":
            messages.append(encode_message(kind, **common, ref=ref, shares=rng.randint(1, 999),
                                           match=number))
        elif kind == "C":
            messages.append(encode_message(kind, **common, ref=ref, shares=5, match=number,
                                           printable=rng.choice("YN"), price=12345))
        elif kind == "X":
            messages.append(encode_message(kind, **common, ref=ref, shares=rng.randint(1, 99)))
        elif kind == "D":
            messages.append(encode_message(kind, **common, ref=ref))
        elif kind == "U":
            messages.append(encode_message(kind, **common, ref=ref, new_ref=ref + 1,
                                           shares=7, price=999))
        elif kind == "P":
            messages.append(encode_message(kind, **common, ref=0, side="B", shares=1,
                                           symbol="TEST", price=1, match=number))
        elif kind == "Q":
            messages.append(encode_message(kind, **common, shares=10, symbol="TEST", price=1,
                                           match=number))
        elif kind == "B":
            messages.append(encode_message(kind, **common, match=number))
        else:
            messages.append(encode_message("S", **common, event=rng.choice("QM")))
        if number % 97 == 0:   # an unsupported-by-encoder type: NOII, 50 bytes
            messages.append(b"I" + struct.pack(">HH", locate, 0) + t.to_bytes(6, "big")
                            + bytes(39))
    return messages


def datagrams(messages, seed=6):
    rng = random.Random(seed)
    out, start = [], 0
    while start < len(messages):
        size = rng.randint(1, 12)
        out.append(frame(messages[start:start + size]))
        start += size
    return out


@requires_iverilog
class ItchParserRtlTests(unittest.TestCase):
    def run_parser(self, grams):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            lines = []
            for gram in grams:
                for index, byte in enumerate(gram):
                    flags = (1 if index == 0 else 0) | (2 if index == len(gram) - 1 else 0)
                    lines.append(f"{flags:01x}{byte:02x}")
                lines.append("800")     # one idle cycle between datagrams
            (root / "in.hex").write_text("\n".join(lines) + "\n")
            (root / "tb.sv").write_text(f"""
module tb;
  logic clk = 0, rst = 1, in_valid = 0, in_first = 0, in_last = 0;
  logic [7:0] in_data = 0;
  logic out_valid, out_buy, out_error, out_last_in_datagram;
  logic [7:0] out_kind, out_aux;
  logic [47:0] out_timestamp;
  logic [63:0] out_ref, out_new_ref;
  logic [31:0] out_shares, out_price, messages, errors;
  logic [11:0] stimulus [0:{len(lines) - 1}];
  integer i, out;
  itch_parser dut (.clk, .rst, .locate(16'd{LOCATE}), .in_valid, .in_data, .in_first,
                   .in_last, .out_valid, .out_kind, .out_timestamp, .out_ref, .out_new_ref,
                   .out_buy, .out_shares, .out_price, .out_aux, .out_last_in_datagram,
                   .out_error, .messages, .errors);
  always #5 clk = ~clk;
  initial begin
    $readmemh("in.hex", stimulus);
    out = $fopen("out.txt", "w");
    repeat (3) @(negedge clk);
    rst = 0;
    for (i = 0; i < {len(lines)}; i = i + 1) begin
      in_valid = !stimulus[i][11];
      in_first = stimulus[i][8];
      in_last = stimulus[i][9];
      in_data = stimulus[i][7:0];
      @(negedge clk);
    end
    in_valid = 0;
    repeat (4) @(negedge clk);
    $fdisplay(out, "COUNTS %0d %0d", messages, errors);
    $fclose(out);
    $finish;
  end
  always @(posedge clk) if (out_valid)
    $fdisplay(out, "%0d %0d %0d %0d %0d %0d %0d %0d", out_kind, out_timestamp, out_ref,
              out_new_ref, out_buy, out_shares, out_price, out_aux);
endmodule
""")
            simulate(root, [ROOT / "rtl" / "itch_parser.sv", "tb.sv"], check=True)
            rows = (root / "out.txt").read_text().splitlines()
            counts = rows.pop().split()[1:]
            return [tuple(int(v) for v in row.split()) for row in rows], tuple(map(int, counts))

    def expected(self, messages):
        scanner = ItchScanner(locates=[LOCATE])
        events = events_as_columns(scanner.feed(frame(messages)))
        keep = np.isin(events["kind"], list(KEPT))
        keep &= (events["kind"] == ord("S")) | (events["locate"] == LOCATE)
        rows = []
        for i in np.flatnonzero(keep):
            kind = int(events["kind"][i])
            buy = int(kind in (ord("A"), ord("F")) and events["side"][i] == 1)
            rows.append((kind, int(events["timestamp_ns"][i]), int(events["ref"][i]) % (1 << 64),
                         int(events["new_ref"][i]) % (1 << 64), buy, int(events["shares"][i]),
                         int(events["price"][i]), int(events["aux"][i])))
        return rows

    def test_decoded_fields_match_python_scanner(self):
        messages = random_messages()
        got, (count, errors) = self.run_parser(datagrams(messages))
        self.assertEqual(errors, 0)
        self.assertEqual(count, len(messages))
        self.assertEqual(got, self.expected(messages))

    def test_malformed_datagram_is_dropped_without_desynchronizing(self):
        messages = random_messages(seed=8, count=60)
        good = datagrams(messages)
        bad_length = struct.pack(">H", 23) + encode_message("D", locate=LOCATE,
                                                            timestamp_ns=5, ref=1)
        truncated = frame([encode_message("D", locate=LOCATE, timestamp_ns=6, ref=2)])[:-3]
        got, (_, errors) = self.run_parser([bad_length, truncated] + good)
        self.assertEqual(errors, 2)
        self.assertEqual(got, self.expected(messages))


if __name__ == "__main__":
    unittest.main()

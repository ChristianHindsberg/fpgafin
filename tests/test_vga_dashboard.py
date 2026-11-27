import tempfile
import unittest
from pathlib import Path

from tests.rtl_sim import requires_iverilog, simulate

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "boards" / "nexys_a7" / "vga_dashboard.sv"
FEATURES = [127, -128, 0, 1, -1, 85, -86, 40, -40, 100, -100, 3, -3, 64, -64, 20, -20, 7, -7, 50]
FILL, MARKOUT = 90, -70
# (latency in cycles, model, repeat). Bin = clamp(latency - 16, 0, 31):
# bins 0 (underflow), 4 (1033x, the peak), 14 (11x, a rare bin), 30, 31 (2x, overflow).
RECORDS = [(5, 1, 1), (20, 1, 1033), (30, 1, 11), (46, 1, 1), (47, 1, 1), (200, 1, 1)]
MODEL_COLOUR = {0: 0xFFF, 1: 0xF0F, 2: 0x0FF}
GREY, YELLOW, RED, GREEN = 0x888, 0xFF0, 0xF00, 0x0F0


def log_height(count):
    """12 * leading-one position + 1.5 * the next three bits (0 for 0 or 1)."""
    if count == 0:
        return 0
    position = count.bit_length() - 1
    mantissa = ((count << (15 - position)) >> 12) & 7
    return 12 * position + mantissa + (mantissa >> 1)


def histogram(records):
    counts = [0] * 32
    for latency, _model, repeat in records:
        counts[min(max(latency - 16, 0), 31)] += repeat
    return counts


def expected_pixel(h, v, records=RECORDS, killed=False, book_ok=True, switches=0):
    """Intended picture: 12-bit colour, hsync, vsync."""
    hs, vs = not 656 <= h < 752, not 490 <= v < 492
    if not (h < 640 and v < 480):
        return 0, hs, vs
    if h < 4 or h >= 636 or v < 4 or v >= 476:
        return (RED if killed else GREEN if book_ok else 0x444), hs, vs
    colour = 0
    if 6 <= v < 18:
        if 12 <= h < 580 and records and v < 14:
            colour = MODEL_COLOUR[records[-1][1]]
        for k, x in enumerate((584, 600, 616)):
            if x <= h < x + 12 and v < 18:
                colour = 0xFFF if switches >> (2 - k) & 1 else 0x444
    elif 20 <= v < 220:
        shown = (FEATURES + [FILL, MARKOUT]) if records else [0] * 22
        y = 120 - v
        slot, phase = divmod(h - 12, 28)
        if h >= 12 and slot < len(shown) and phase < 20:
            height = (shown[slot] * 3) >> 2
            if (height >= 0 and 0 <= y < height) or (height < 0 and height <= y < 0):
                colour = (0x0F0 if slot == 20 else 0xF00 if slot == 21
                          else 0xF80 if slot % 2 else 0x08F)
        if v == 120:
            colour = GREY
    elif 260 <= v < 460:
        counts = histogram(records)
        peak = max(log_height(count) for count in counts)
        index, phase = divmod(h - 12, 19)
        if (h >= 12 and index < 32 and phase < 15 and counts[index]
                and log_height(counts[index]) + 200 - peak >= 460 - v):
            colour = YELLOW
        if v == 459:
            colour = GREY
    elif 461 <= v < 466:
        index, phase = divmod(h - 12, 19)
        if h >= 12 and phase in (7, 8) and index in (0, 8, 16, 24, 31):
            colour = GREY
    return colour, hs, vs


def run_frame(pixel_divide, ops, killed=False, book_ok=True, switches=0):
    """Simulate one frame after the operations; returns {(h, v): (colour, hs, vs)}.

    An operation is ("record", latency, model, repeat) or ("clear",).
    """
    features = "".join(f"8'h{value & 0xFF:02x}, " for value in reversed(FEATURES))[:-2]
    lines = []
    for op in ops:
        if op[0] == "clear":
            lines.append("    clear = 1; @(posedge clk); #1; clear = 0; @(posedge clk); #1;")
        else:
            _, latency, model, repeat = op
            lines.append(
                f"    record_latency = {latency}; record_model = {model};"
                f" repeat ({repeat}) begin record_valid = 1; @(posedge clk); #1;"
                f" record_valid = 0; @(posedge clk); #1; end")
    testbench = f"""
module tb;
  logic clk = 0, rst = 1, record_valid = 0, clear = 0;
  logic [159:0] record_features = {{{features}}};
  logic signed [7:0] record_fill = 8'sd{FILL}, record_markout = -8'sd{-MARKOUT};
  logic [31:0] record_latency = 0;
  logic [1:0] record_model = 0;
  logic [3:0] r, g, b;
  logic hs, vs, pe;
  logic [9:0] ph, pv;
  integer out, pixels = 0;
  vga_dashboard #(.PIXEL_DIVIDE({pixel_divide})) dut(
      .clk(clk), .rst(rst), .clear(clear), .record_valid(record_valid),
      .record_features(record_features), .record_fill(record_fill),
      .record_markout(record_markout), .record_latency(record_latency),
      .record_model(record_model), .switches(3'd{switches}), .killed(1'b{int(killed)}),
      .book_ok(1'b{int(book_ok)}), .vga_r(r), .vga_g(g), .vga_b(b), .vga_hs(hs),
      .vga_vs(vs));
  always #5 clk = ~clk;
  always @(negedge clk) begin pe = dut.pixel_enable1; ph = dut.h1; pv = dut.v1; end
  initial begin
    out = $fopen("frame.txt", "w");
    repeat (4) @(posedge clk); #1 rst = 0;
{chr(10).join(lines)}
    wait (dut.h == 0 && dut.v == 0);
    while (pixels < 800 * 525) begin
      @(posedge clk); #1;
      if (pe) begin
        $fdisplay(out, "%0d %0d %h%h%h %0d %0d", ph, pv, r, g, b, hs, vs);
        pixels = pixels + 1;
      end
    end
    $fclose(out);
    $finish;
  end
endmodule
"""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "tb.sv").write_text(testbench)
        simulate(root, ["tb.sv", DASHBOARD], check=True, timeout=900)
        words = (root / "frame.txt").read_text().split()
    frame = {}
    for i in range(0, len(words), 5):
        frame[int(words[i]), int(words[i + 1])] = (
            int(words[i + 2], 16), words[i + 3] == "1", words[i + 4] == "1")
    return frame


def record_ops(records):
    return [("record", *record) for record in records]


@requires_iverilog
class VgaDashboardFrameTest(unittest.TestCase):
    def assert_frame(self, frame, **kwargs):
        self.assertEqual(len(frame), 800 * 525)
        mismatches = [(h, v, got, expected_pixel(h, v, **kwargs))
                      for (h, v), got in frame.items() if got != expected_pixel(h, v, **kwargs)]
        self.assertEqual(mismatches[:5], [])

    def test_full_frame_at_50_mhz(self):
        frame = run_frame(2, record_ops(RECORDS))
        self.assert_frame(frame)
        self.check_concrete_pixels(frame)

    def test_full_frame_at_25_mhz(self):
        self.assert_frame(run_frame(1, record_ops(RECORDS)))

    def check_concrete_pixels(self, frame):
        colour = {key: value[0] for key, value in frame.items()}
        # Bar x = 12 + 19 * bin + 5, bar bottom at v = 459, height = 460 - first row.
        # Peak bin 4 (1033): 200 px. Rare bin 14 (11): 120 px, clearly visible.
        self.assertEqual((colour[93, 260], colour[93, 259]), (YELLOW, 0))
        self.assertEqual((colour[283, 340], colour[283, 339]), (YELLOW, 0))
        self.assertEqual(colour[283, 458], YELLOW)
        # Underflow bin 0 (latency 5): 80 px. Overflow bin 31 (latencies 47, 200): 92 px.
        self.assertEqual((colour[17, 380], colour[17, 379]), (YELLOW, 0))
        self.assertEqual((colour[606, 368], colour[606, 367]), (YELLOW, 0))
        # Latency 46 sits in bin 30: one count, 80 px; bin 29 is empty.
        self.assertEqual((colour[587, 380], colour[587, 379]), (YELLOW, 0))
        self.assertEqual(colour[568, 458], 0)
        # Ticks at bins 0, 8, 16, 24, 31 only; the baseline is grey.
        for h in (12 + 7, 12 + 19 * 8 + 7, 12 + 19 * 16 + 8, 12 + 19 * 24 + 7, 12 + 19 * 31 + 7):
            self.assertEqual((colour[h, 461], colour[h, 465], colour[h, 466]), (GREY, GREY, 0))
        self.assertEqual(colour[12 + 19 * 7 + 7, 463], 0)
        self.assertEqual(colour[300, 459], GREY)
        # Last decision ran the pipelined model: magenta strip inside the border.
        self.assertEqual((colour[300, 6], colour[300, 13], colour[300, 14]), (0xF0F, 0xF0F, 0))
        self.assertEqual((colour[579, 10], colour[580, 10]), (0xF0F, 0))
        self.assertEqual((colour[11, 10], colour[2, 2]), (0, GREEN))

    def test_strip_colour_per_model(self):
        for model, rgb in MODEL_COLOUR.items():
            with self.subTest(model=model):
                records = [(30, model, 1)]
                frame = run_frame(2, record_ops(records))
                self.assert_frame(frame, records=records)
                self.assertEqual(frame[300, 10][0], rgb)

    def test_strip_black_before_first_decision(self):
        frame = run_frame(2, [])
        self.assert_frame(frame, records=[])
        self.assertEqual(frame[300, 10][0], 0)

    def test_clear_empties_histogram_and_strip(self):
        frame = run_frame(2, record_ops(RECORDS) + [("clear",)])
        self.assert_frame(frame, records=[])
        self.assertEqual((frame[93, 260][0], frame[300, 10][0]), (0, 0))

    def test_clear_then_new_record_shows_only_the_new_one(self):
        later = [(30, 2, 1)]
        frame = run_frame(2, record_ops(RECORDS) + [("clear",)] + record_ops(later))
        self.assert_frame(frame, records=later)
        self.assertEqual(frame[300, 10][0], 0x0FF)
        self.assertEqual(frame[93, 300][0], 0)        # old peak bin is gone
        self.assertEqual(frame[283, 260][0], YELLOW)  # single count is a full 200 px bar

    def test_switch_squares(self):
        for switches in (0b100, 0b001):
            with self.subTest(switches=switches):
                frame = run_frame(2, [], switches=switches)
                self.assert_frame(frame, records=[], switches=switches)
                for x, bit in ((589, 4), (605, 2), (621, 1)):
                    want = 0xFFF if switches & bit else 0x444
                    self.assertEqual((frame[x, 6][0], frame[x, 17][0], frame[x, 18][0]),
                                     (want, want, 0))
                self.assertEqual((frame[598, 10][0], frame[583, 10][0], frame[628, 10][0]),
                                 (0, 0, 0))

    def test_killed_border_is_red(self):
        frame = run_frame(2, [], killed=True)
        self.assert_frame(frame, records=[], killed=True)
        self.assertEqual(frame[2, 2][0], RED)

    def test_book_fault_border_is_grey(self):
        frame = run_frame(2, [], book_ok=False)
        self.assert_frame(frame, records=[], book_ok=False)
        self.assertEqual(frame[2, 2][0], 0x444)
        frame = run_frame(2, [], killed=True, book_ok=False)
        self.assertEqual(frame[2, 2][0], RED)


if __name__ == "__main__":
    unittest.main()

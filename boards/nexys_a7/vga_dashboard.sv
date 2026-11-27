// 640x480 at 60 Hz dashboard for the Ethernet ITCH demo (12-bit VGA).
//
// Runs on the system clock with a 25 MHz pixel enable: PIXEL_DIVIDE = 2 at
// 50 MHz, 1 at 25 MHz (25.0 MHz is within VESA tolerance of 25.175 MHz for
// common monitors). Panels, top to bottom (pixel coordinates):
//   border (4 px)  : red while the risk gate is killed; else green while the
//                    book is valid; else grey (0x444) = book fault
//   model strip    : v 6..13, h 12..579, the model that ran the last decision
//                    (record_model): serial = white, pipelined = magenta,
//                    tree = cyan, black before the first decision
//   switch squares : v 6..17, 12x12 at h 584, 600 and 616: SW2, SW1, SW0 as
//                    synchronised in the top, white = 1, dark grey = 0
//   features       : v 20..219, 22 bars 28 px apart (20 px wide) centred on
//                    the grey line v = 120, 3/4 pixel per INT8 step: the last
//                    decision's 20 features (blue/orange alternate), then the
//                    fill head (green) and the markout head (red)
//   histogram      : v 260..459, 32 bars 19 px apart (15 px wide), yellow, on
//                    a grey baseline at v = 459; latency ticks (grey, v 461..465)
//                    below bins 0, 8, 16, 24 and 31
// Histogram: bin = clamp(latency - BIN_BASE, 0, 31) with latency in cycles from
// the last ITCH byte to the verdict, so bin 0 is <= 16 (underflow) and bin 31
// is >= 47 (overflow; the serial MLP lands there); the ticks mark latencies
// 16, 24, 32, 40 and >= 47. Bar height is logarithmic: log_height(count) + 200
// - log_height(peak) pixels (nothing for an empty bin), where log_height is
// 12 per doubling plus 1.5 per eighth of the next octave (at most 190). The
// peak bin is 200 px tall, every count of at least 1 shows at least 10 px, and
// 11 against 1033 is 120 against 200 px. Counts saturate at 65535.
// clear (a synchronised BTNU rising edge) empties the histogram, the peak, the
// feature bars and the model strip, to start a new replay from a blank panel.
//
// Timing: no divider or wide search sits in the pixel path. Column counters
// replace the divisions by the bar pitch, the histogram peak is tracked as
// counts change, and the bar heights are registered one cycle after the
// position. The position is delayed by the same register, so the picture is
// one clock late but consistent at either pixel rate.
module vga_dashboard #(
    parameter int FEATURES = 20,
    parameter int BIN_BASE = 16,
    parameter int PIXEL_DIVIDE = 2
) (
    input  logic clk,
    input  logic rst,
    input  logic clear,
    input  logic record_valid,
    input  logic [FEATURES*8-1:0] record_features,
    input  logic signed [7:0] record_fill,
    input  logic signed [7:0] record_markout,
    input  logic [31:0] record_latency,
    input  logic [1:0] record_model,
    input  logic [2:0] switches,   // synchronised SW2..SW0
    input  logic killed,
    input  logic book_ok,
    output logic [3:0] vga_r,
    output logic [3:0] vga_g,
    output logic [3:0] vga_b,
    output logic vga_hs,
    output logic vga_vs
);
  // 640x480: h 640+16+96+48 = 800, v 480+10+2+33 = 525, both syncs negative.
  // Feature bars start at h = 12 with a 28-pixel pitch (20 wide); histogram
  // bars start at h = 12 with a 19-pixel pitch (15 wide).
  logic pixel_enable;
  logic [9:0] h, v;
  logic [5:0] slot, bin;
  logic [4:0] slot_phase, bin_phase;
  always_ff @(posedge clk) begin
    if (rst) begin
      pixel_enable <= 1'b0;
      h <= '0;
      v <= '0;
      slot <= '0;
      bin <= '0;
      slot_phase <= '0;
      bin_phase <= '0;
    end else begin
      pixel_enable <= PIXEL_DIVIDE == 1 ? 1'b1 : ~pixel_enable;
      if (pixel_enable) begin
        if (h == 10'd799) begin
          h <= '0;
          v <= v == 10'd524 ? 10'd0 : v + 10'd1;
        end else h <= h + 10'd1;
        if (h == 10'd11) begin
          slot <= '0;
          bin <= '0;
          slot_phase <= '0;
          bin_phase <= '0;
        end else begin
          if (slot_phase == 5'd27) begin
            slot_phase <= '0;
            slot <= slot + 6'd1;
          end else slot_phase <= slot_phase + 5'd1;
          if (bin_phase == 5'd18) begin
            bin_phase <= '0;
            bin <= bin + 6'd1;
          end else bin_phase <= bin_phase + 5'd1;
        end
      end
    end
  end

  localparam logic [5:0] BARS = 6'(FEATURES + 2), FILL_SLOT = 6'(FEATURES),
                         MARKOUT_SLOT = 6'(FEATURES + 1);
  logic signed [7:0] shown [0:FEATURES+1];
  logic [15:0] histogram [0:31];
  logic [7:0] peak_log;

  // Cheap log2 with a 3-bit mantissa: 12 * (position of the leading one)
  // + 1.5 * (the next three bits), 0 for a count of 0 or 1, at most 190.
  function automatic logic [7:0] log_height(input logic [15:0] count);
    logic [3:0] position;
    logic [15:0] aligned;
    logic [2:0] mantissa;
    position = '0;
    for (int i = 0; i < 16; i++) if (count[i]) position = 4'(i);
    aligned = count << (4'd15 - position);
    mantissa = aligned[14:12];
    return 8'(position) * 8'd12 + 8'(mantissa) + 8'(mantissa >> 1);
  endfunction
  logic [1:0] model_shown;
  logic model_seen;
  // The peak is tracked one clock behind the count update (new_log is the
  // registered log height of the bin just incremented) to keep the latency to
  // count to log to compare path out of one cycle.
  logic [7:0] new_log;
  always_ff @(posedge clk) begin
    if (rst || clear) begin
      new_log <= '0;
      peak_log <= '0;
    end else begin
      new_log <= '0;
      if (record_valid) begin
        logic [31:0] index;
        index = record_latency <= 32'(BIN_BASE) ? 32'd0 : record_latency - 32'(BIN_BASE);
        if (index > 31) index = 31;
        new_log <= log_height(histogram[index[4:0]] + 16'd1);
      end
      if (new_log > peak_log) peak_log <= new_log;
    end
  end

  always_ff @(posedge clk) begin
    if (rst || clear) begin
      for (int i = 0; i < FEATURES + 2; i++) shown[i] <= '0;
      for (int i = 0; i < 32; i++) histogram[i] <= '0;
      model_seen <= 1'b0;
    end else if (record_valid) begin
      logic [31:0] index;
      logic [15:0] count;
      model_shown <= record_model;
      model_seen <= 1'b1;
      for (int i = 0; i < FEATURES; i++) shown[i] <= record_features[i*8 +: 8];
      shown[FEATURES] <= record_fill;
      shown[FEATURES + 1] <= record_markout;
      // bin = clamp(latency - BIN_BASE, 0, 31): bin 0 holds <= BIN_BASE cycles,
      // bin 31 holds >= BIN_BASE + 31.
      index = record_latency <= 32'(BIN_BASE) ? 32'd0 : record_latency - 32'(BIN_BASE);
      if (index > 31) index = 31;
      count = histogram[index[4:0]];
      if (count != 16'hFFFF) histogram[index[4:0]] <= count + 16'd1;
    end
  end

  // Stage 1: registered per-column and per-row operands and the log height
  // of the histogram bin, with the position they belong to. Stage 1b
  // registers the pixel-row comparison operands (bar height from the log
  // height and the peak), so the position is delayed by two registers.
  logic signed [8:0] height, height_a;
  logic [8:0] bar_height, row_height, row_height_a;
  logic [7:0] bar_log;
  logic bar_nonzero;
  logic [9:0] h1, v1, h_a, v_a;
  logic [5:0] slot1, bin1, slot_a, bin_a;
  logic [4:0] slot_phase1, bin_phase1, slot_phase_a, bin_phase_a;
  logic pixel_enable1, pixel_enable_a;
  always_ff @(posedge clk) begin
    {h_a, v_a, slot_a, bin_a, slot_phase_a, bin_phase_a} <= {h, v, slot, bin, slot_phase, bin_phase};
    pixel_enable_a <= pixel_enable;
    height_a <= slot < BARS ? 9'((10'(shown[slot[4:0]]) * 10'sd3) >>> 2) : 9'sd0;
    bar_nonzero <= bin < 32 && histogram[bin[4:0]] != 16'd0;
    bar_log <= log_height(histogram[bin[4:0]]);
    row_height_a <= v < 10'd460 ? 9'(10'd460 - v) : 9'd0;

    {h1, v1, slot1, bin1, slot_phase1, bin_phase1} <=
        {h_a, v_a, slot_a, bin_a, slot_phase_a, bin_phase_a};
    pixel_enable1 <= pixel_enable_a;
    height <= height_a;
    row_height <= row_height_a;
    // Log height: the peak bin is 200 px, each octave fewer counts is 12 px less.
    bar_height <= bar_nonzero ? 9'(bar_log) + 9'd200 - 9'(peak_log) : 9'd0;
  end

  // Stage 2: colour from registered operands and small comparisons.
  logic [3:0] r, g, b;
  logic signed [8:0] y;
  always_comb begin
    {r, g, b} = 12'h000;
    y = 9'sd120 - $signed({1'b0, v1[7:0]});
    if (h1 < 10'd640 && v1 < 10'd480) begin
      if (h1 < 4 || h1 >= 636 || v1 < 4 || v1 >= 476) begin
        {r, g, b} = killed ? 12'hF00 : (book_ok ? 12'h0F0 : 12'h444);
      end else if (v1 >= 6 && v1 < 18) begin
        // Model strip: the model that produced the last decision.
        if (v1 < 14 && h1 >= 12 && h1 < 580 && model_seen)
          {r, g, b} = model_shown == 2'd0 ? 12'hFFF : model_shown == 2'd1 ? 12'hF0F : 12'h0FF;
        // Switch squares, 12x12 at h 584, 600, 616: SW2 SW1 SW0, white = 1.
        if (h1 >= 584 && h1 < 596) {r, g, b} = switches[2] ? 12'hFFF : 12'h444;
        if (h1 >= 600 && h1 < 612) {r, g, b} = switches[1] ? 12'hFFF : 12'h444;
        if (h1 >= 616 && h1 < 628) {r, g, b} = switches[0] ? 12'hFFF : 12'h444;
      end else if (v1 >= 20 && v1 < 220) begin
        // 22 bars, 28 pixels apart, centred on y = 120 (3/4 pixel per INT8 step).
        if (h1 >= 12 && slot1 < BARS && slot_phase1 < 20
            && ((height >= 0 && y >= 0 && y < height) || (height < 0 && y < 0 && y >= height)))
          {r, g, b} = slot1 == FILL_SLOT ? 12'h0F0 : slot1 == MARKOUT_SLOT ? 12'hF00
                    : (slot1[0] ? 12'hF80 : 12'h08F);
        if (v1 == 120) {r, g, b} = 12'h888;
      end else if (v1 >= 260 && v1 < 460) begin
        // Bar height is log_height(count) + 200 - log_height(peak) pixels.
        if (h1 >= 12 && bin1 < 32 && bin_phase1 < 15 && bar_height >= row_height)
          {r, g, b} = 12'hFF0;
        if (v1 == 459) {r, g, b} = 12'h888;
      end else if (v1 >= 461 && v1 < 466) begin
        // Latency ticks below the baseline: bins 0, 8, 16, 24, 31 (16, 24, 32, 40, >= 47).
        if (h1 >= 12 && bin_phase1 >= 7 && bin_phase1 < 9
            && (bin1 == 0 || bin1 == 8 || bin1 == 16 || bin1 == 24 || bin1 == 31))
          {r, g, b} = 12'h888;
      end
    end
  end

  always_ff @(posedge clk) begin
    if (pixel_enable1) begin
      vga_hs <= !(h1 >= 10'd656 && h1 < 10'd752);
      vga_vs <= !(v1 >= 10'd490 && v1 < 10'd492);
      {vga_r, vga_g, vga_b} <= {r, g, b};
    end
  end
endmodule

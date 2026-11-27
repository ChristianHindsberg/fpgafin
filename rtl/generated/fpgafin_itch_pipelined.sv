// Generated from fpgafin-int8-mlp-v1 artifact 66ef1eca0bee0f1b79f1d3f72ba0fa645317c5d1ae4c516b0aa4b47abcec51d2
// Do not edit; regenerate with python -m src.commands.generate_itch_rtl.
// Topology [20, 16, 8, 1] per head; fixed latency 12 cycles, one input per cycle.
module fpgafin_itch_pipelined (
    input  logic clk,
    input  logic rst,
    input  logic in_valid,
    output logic in_ready,
    input  logic [63:0] in_timestamp,
    input  logic [159:0] in_features,
    output logic out_valid,
    output logic [63:0] out_timestamp,
    output logic signed [7:0] fill_probability,
    output logic signed [7:0] conditional_markout
);
  assign in_ready = 1'b1;
  logic signed [7:0] x [0:19];
  always_comb for (int i = 0; i < 20; i++) x[i] = in_features[i*8 +: 8];
  // fill_l0: 20 -> 16, accumulator 16 bits, multiplier 310313604, shift 31, relu
  logic signed [15:0] fill_l0_part [0:15][0:3];
  logic signed [15:0] fill_l0_acc [0:15];
  logic signed [47:0] fill_l0_prod [0:15];
  logic signed [7:0] fill_l0_out [0:15];
  always_ff @(posedge clk) begin
    fill_l0_part[0][0] <= 16'(x[0]) * 16'sd5
        + 16'(x[1]) * 16'sd1
        + 16'(x[2]) * -16'sd1
        + 16'(x[3]) * 16'sd1
        + 16'(x[4]) * 16'sd6;
    fill_l0_part[0][1] <= 16'(x[5]) * 16'sd2
        + 16'(x[6]) * 16'sd1
        + 16'(x[7]) * 16'sd1
        + 16'(x[9]) * 16'sd44;
    fill_l0_part[0][2] <= 16'(x[11]) * 16'sd1
        + 16'(x[12]) * -16'sd1
        + 16'(x[13]) * 16'sd1;
    fill_l0_part[0][3] <= 16'(x[16]) * 16'sd8
        + 16'(x[17]) * 16'sd4
        + 16'(x[18]) * 16'sd6
        + 16'(x[19]) * 16'sd4;
    fill_l0_part[1][0] <= 16'(x[0]) * 16'sd2
        + 16'(x[1]) * -16'sd2
        + 16'(x[3]) * 16'sd2;
    fill_l0_part[1][1] <= 16'(x[5]) * -16'sd1
        + 16'(x[6]) * -16'sd1
        + 16'(x[9]) * -16'sd40;
    fill_l0_part[1][2] <= 16'(x[11]) * -16'sd1
        + 16'(x[12]) * -16'sd4
        + 16'(x[13]) * -16'sd4;
    fill_l0_part[1][3] <= 16'(x[15]) * 16'sd1
        + 16'(x[16]) * -16'sd2
        + 16'(x[17]) * 16'sd2
        + 16'(x[18]) * 16'sd3
        + 16'(x[19]) * 16'sd3;
    fill_l0_part[2][0] <= 16'(x[0]) * -16'sd3
        + 16'(x[1]) * -16'sd1
        + 16'(x[2]) * -16'sd1
        + 16'(x[3]) * 16'sd1
        + 16'(x[4]) * 16'sd2;
    fill_l0_part[2][1] <= 16'(x[5]) * -16'sd2
        + 16'(x[8]) * -16'sd1
        + 16'(x[9]) * -16'sd45;
    fill_l0_part[2][2] <= 16'(x[10]) * -16'sd1
        + 16'(x[11]) * -16'sd1
        + 16'(x[13]) * 16'sd1;
    fill_l0_part[2][3] <= 16'(x[16]) * 16'sd9
        + 16'(x[17]) * -16'sd3
        + 16'(x[18]) * 16'sd3
        + 16'(x[19]) * 16'sd1;
    fill_l0_part[3][0] <= 16'(x[0]) * -16'sd9
        + 16'(x[1]) * -16'sd1
        + 16'(x[2]) * -16'sd2
        + 16'(x[3]) * -16'sd2
        + 16'(x[4]) * 16'sd1;
    fill_l0_part[3][1] <= 16'(x[5]) * -16'sd2
        + 16'(x[6]) * -16'sd1
        + 16'(x[9]) * 16'sd1;
    fill_l0_part[3][2] <= 16'(x[10]) * -16'sd3
        + 16'(x[11]) * -16'sd1
        + 16'(x[12]) * -16'sd1
        + 16'(x[13]) * -16'sd1
        + 16'(x[14]) * -16'sd4;
    fill_l0_part[3][3] <= 16'(x[16]) * -16'sd16
        + 16'(x[17]) * 16'sd3
        + 16'(x[18]) * -16'sd1
        + 16'(x[19]) * 16'sd1;
    fill_l0_part[4][0] <= 16'(x[0]) * 16'sd1
        + 16'(x[2]) * -16'sd1
        + 16'(x[3]) * -16'sd7
        + 16'(x[4]) * 16'sd1;
    fill_l0_part[4][1] <= 16'(x[5]) * -16'sd2
        + 16'(x[6]) * -16'sd1
        + 16'(x[8]) * -16'sd2
        + 16'(x[9]) * -16'sd30;
    fill_l0_part[4][2] <= 16'(x[10]) * -16'sd2
        + 16'(x[13]) * -16'sd1
        + 16'(x[14]) * -16'sd7;
    fill_l0_part[4][3] <= 16'(x[15]) * -16'sd2
        + 16'(x[16]) * 16'sd6
        + 16'(x[17]) * -16'sd2
        + 16'(x[18]) * 16'sd2
        + 16'(x[19]) * -16'sd1;
    fill_l0_part[5][0] <= 16'(x[3]) * 16'sd1
        + 16'(x[4]) * 16'sd1;
    fill_l0_part[5][1] <= 16'(x[9]) * -16'sd7;
    fill_l0_part[5][2] <= 16'(x[10]) * -16'sd1
        + 16'(x[11]) * -16'sd3
        + 16'(x[12]) * -16'sd6
        + 16'(x[13]) * -16'sd1;
    fill_l0_part[5][3] <= 16'(x[15]) * 16'sd2
        + 16'(x[16]) * -16'sd27
        + 16'(x[17]) * -16'sd2
        + 16'(x[18]) * 16'sd6
        + 16'(x[19]) * -16'sd6;
    fill_l0_part[6][0] <= 16'(x[0]) * -16'sd6
        + 16'(x[1]) * -16'sd1
        + 16'(x[3]) * -16'sd1
        + 16'(x[4]) * -16'sd1;
    fill_l0_part[6][1] <= 16'(x[9]) * 16'sd16;
    fill_l0_part[6][2] <= 16'(x[10]) * -16'sd1
        + 16'(x[12]) * 16'sd1
        + 16'(x[13]) * -16'sd1
        + 16'(x[14]) * 16'sd2;
    fill_l0_part[6][3] <= 16'(x[15]) * 16'sd1
        + 16'(x[16]) * -16'sd29
        + 16'(x[17]) * 16'sd1
        + 16'(x[19]) * -16'sd1;
    fill_l0_part[7][0] <= 16'(x[0]) * 16'sd9
        + 16'(x[1]) * -16'sd1
        + 16'(x[3]) * 16'sd3
        + 16'(x[4]) * -16'sd1;
    fill_l0_part[7][1] <= 16'(x[5]) * -16'sd1
        + 16'(x[9]) * 16'sd82;
    fill_l0_part[7][2] <= 16'(x[10]) * 16'sd1
        + 16'(x[11]) * -16'sd1
        + 16'(x[12]) * -16'sd2
        + 16'(x[13]) * -16'sd1;
    fill_l0_part[7][3] <= 16'(x[15]) * -16'sd1
        + 16'(x[16]) * 16'sd5
        + 16'(x[17]) * 16'sd5
        + 16'(x[18]) * 16'sd2
        + 16'(x[19]) * 16'sd2;
    fill_l0_part[8][0] <= 16'(x[1]) * 16'sd1
        + 16'(x[2]) * -16'sd1
        + 16'(x[3]) * 16'sd2;
    fill_l0_part[8][1] <= 16'(x[7]) * 16'sd1
        + 16'(x[8]) * -16'sd1
        + 16'(x[9]) * 16'sd24;
    fill_l0_part[8][2] <= 16'(x[10]) * 16'sd1
        + 16'(x[12]) * -16'sd1;
    fill_l0_part[8][3] <= 16'(x[15]) * 16'sd1
        + 16'(x[16]) * 16'sd4
        + 16'(x[17]) * -16'sd1
        + 16'(x[18]) * 16'sd2
        + 16'(x[19]) * 16'sd2;
    fill_l0_part[9][0] <= 16'(x[0]) * -16'sd8
        + 16'(x[1]) * -16'sd1
        + 16'(x[2]) * 16'sd2
        + 16'(x[3]) * 16'sd3
        + 16'(x[4]) * -16'sd1;
    fill_l0_part[9][1] <= 16'(x[6]) * 16'sd1
        + 16'(x[8]) * 16'sd2
        + 16'(x[9]) * 16'sd127;
    fill_l0_part[9][2] <= 16'sd0;
    fill_l0_part[9][3] <= 16'(x[16]) * 16'sd2
        + 16'(x[19]) * 16'sd2;
    fill_l0_part[10][0] <= 16'(x[0]) * -16'sd7
        + 16'(x[1]) * -16'sd1
        + 16'(x[3]) * 16'sd4
        + 16'(x[4]) * -16'sd1;
    fill_l0_part[10][1] <= 16'(x[8]) * 16'sd1
        + 16'(x[9]) * 16'sd11;
    fill_l0_part[10][2] <= 16'(x[10]) * -16'sd1
        + 16'(x[11]) * -16'sd1
        + 16'(x[12]) * -16'sd1
        + 16'(x[14]) * 16'sd1;
    fill_l0_part[10][3] <= 16'(x[15]) * 16'sd1
        + 16'(x[16]) * -16'sd34
        + 16'(x[17]) * 16'sd1
        + 16'(x[18]) * -16'sd2
        + 16'(x[19]) * -16'sd3;
    fill_l0_part[11][0] <= 16'(x[0]) * -16'sd17
        + 16'(x[1]) * 16'sd1
        + 16'(x[2]) * 16'sd1
        + 16'(x[3]) * -16'sd5
        + 16'(x[4]) * 16'sd3;
    fill_l0_part[11][1] <= 16'(x[6]) * 16'sd1
        + 16'(x[9]) * -16'sd93;
    fill_l0_part[11][2] <= 16'(x[10]) * -16'sd1
        + 16'(x[11]) * 16'sd1
        + 16'(x[13]) * 16'sd1
        + 16'(x[14]) * -16'sd1;
    fill_l0_part[11][3] <= 16'(x[15]) * -16'sd2
        + 16'(x[16]) * -16'sd1
        + 16'(x[17]) * -16'sd3
        + 16'(x[18]) * 16'sd1
        + 16'(x[19]) * -16'sd3;
    fill_l0_part[12][0] <= 16'(x[0]) * 16'sd8
        + 16'(x[1]) * 16'sd1
        + 16'(x[3]) * 16'sd7
        + 16'(x[4]) * -16'sd1;
    fill_l0_part[12][1] <= 16'(x[7]) * -16'sd1
        + 16'(x[9]) * 16'sd2;
    fill_l0_part[12][2] <= 16'(x[10]) * 16'sd1
        + 16'(x[11]) * 16'sd1
        + 16'(x[12]) * 16'sd2;
    fill_l0_part[12][3] <= 16'(x[16]) * 16'sd14
        + 16'(x[17]) * 16'sd1
        + 16'(x[18]) * -16'sd1
        + 16'(x[19]) * -16'sd1;
    fill_l0_part[13][0] <= 16'(x[0]) * -16'sd10
        + 16'(x[2]) * 16'sd1
        + 16'(x[3]) * -16'sd10
        + 16'(x[4]) * 16'sd1;
    fill_l0_part[13][1] <= 16'(x[7]) * -16'sd1
        + 16'(x[8]) * 16'sd1
        + 16'(x[9]) * -16'sd68;
    fill_l0_part[13][2] <= 16'(x[10]) * 16'sd2
        + 16'(x[11]) * 16'sd1
        + 16'(x[12]) * 16'sd1
        + 16'(x[13]) * 16'sd1
        + 16'(x[14]) * 16'sd1;
    fill_l0_part[13][3] <= 16'(x[15]) * 16'sd1
        + 16'(x[16]) * 16'sd10
        + 16'(x[17]) * -16'sd5
        + 16'(x[18]) * -16'sd1;
    fill_l0_part[14][0] <= 16'(x[0]) * -16'sd5
        + 16'(x[4]) * -16'sd3;
    fill_l0_part[14][1] <= 16'(x[6]) * 16'sd1
        + 16'(x[8]) * 16'sd1
        + 16'(x[9]) * 16'sd37;
    fill_l0_part[14][2] <= 16'(x[11]) * -16'sd2
        + 16'(x[12]) * -16'sd1
        + 16'(x[13]) * -16'sd3
        + 16'(x[14]) * 16'sd1;
    fill_l0_part[14][3] <= 16'(x[15]) * 16'sd1
        + 16'(x[16]) * -16'sd32
        + 16'(x[17]) * -16'sd1
        + 16'(x[18]) * -16'sd1
        + 16'(x[19]) * 16'sd5;
    fill_l0_part[15][0] <= 16'(x[0]) * 16'sd6
        + 16'(x[3]) * -16'sd3
        + 16'(x[4]) * 16'sd5;
    fill_l0_part[15][1] <= 16'(x[5]) * -16'sd1
        + 16'(x[6]) * -16'sd1
        + 16'(x[8]) * 16'sd2
        + 16'(x[9]) * 16'sd15;
    fill_l0_part[15][2] <= 16'(x[10]) * -16'sd1
        + 16'(x[11]) * 16'sd3
        + 16'(x[12]) * 16'sd1
        + 16'(x[13]) * 16'sd2;
    fill_l0_part[15][3] <= 16'(x[16]) * -16'sd26
        + 16'(x[17]) * -16'sd2
        + 16'(x[18]) * -16'sd5;
  end
  always_ff @(posedge clk) begin
    fill_l0_acc[0] <= -16'sd490 + fill_l0_part[0][0] + fill_l0_part[0][1] + fill_l0_part[0][2] + fill_l0_part[0][3];
    fill_l0_acc[1] <= -16'sd131 + fill_l0_part[1][0] + fill_l0_part[1][1] + fill_l0_part[1][2] + fill_l0_part[1][3];
    fill_l0_acc[2] <= 16'sd45 + fill_l0_part[2][0] + fill_l0_part[2][1] + fill_l0_part[2][2] + fill_l0_part[2][3];
    fill_l0_acc[3] <= 16'sd9 + fill_l0_part[3][0] + fill_l0_part[3][1] + fill_l0_part[3][2] + fill_l0_part[3][3];
    fill_l0_acc[4] <= 16'sd138 + fill_l0_part[4][0] + fill_l0_part[4][1] + fill_l0_part[4][2] + fill_l0_part[4][3];
    fill_l0_acc[5] <= 16'sd68 + fill_l0_part[5][0] + fill_l0_part[5][1] + fill_l0_part[5][2] + fill_l0_part[5][3];
    fill_l0_acc[6] <= 16'sd28 + fill_l0_part[6][0] + fill_l0_part[6][1] + fill_l0_part[6][2] + fill_l0_part[6][3];
    fill_l0_acc[7] <= -16'sd322 + fill_l0_part[7][0] + fill_l0_part[7][1] + fill_l0_part[7][2] + fill_l0_part[7][3];
    fill_l0_acc[8] <= -16'sd85 + fill_l0_part[8][0] + fill_l0_part[8][1] + fill_l0_part[8][2] + fill_l0_part[8][3];
    fill_l0_acc[9] <= -16'sd166 + fill_l0_part[9][0] + fill_l0_part[9][1] + fill_l0_part[9][2] + fill_l0_part[9][3];
    fill_l0_acc[10] <= 16'sd138 + fill_l0_part[10][0] + fill_l0_part[10][1] + fill_l0_part[10][2] + fill_l0_part[10][3];
    fill_l0_acc[11] <= 16'sd239 + fill_l0_part[11][0] + fill_l0_part[11][1] + fill_l0_part[11][2] + fill_l0_part[11][3];
    fill_l0_acc[12] <= -16'sd68 + fill_l0_part[12][0] + fill_l0_part[12][1] + fill_l0_part[12][2] + fill_l0_part[12][3];
    fill_l0_acc[13] <= 16'sd248 + fill_l0_part[13][0] + fill_l0_part[13][1] + fill_l0_part[13][2] + fill_l0_part[13][3];
    fill_l0_acc[14] <= -16'sd61 + fill_l0_part[14][0] + fill_l0_part[14][1] + fill_l0_part[14][2] + fill_l0_part[14][3];
    fill_l0_acc[15] <= 16'sd181 + fill_l0_part[15][0] + fill_l0_part[15][1] + fill_l0_part[15][2] + fill_l0_part[15][3];
  end
  always_ff @(posedge clk) begin
    fill_l0_prod[0] <= 48'(fill_l0_acc[0]) * 48'sd310313604;
    fill_l0_prod[1] <= 48'(fill_l0_acc[1]) * 48'sd310313604;
    fill_l0_prod[2] <= 48'(fill_l0_acc[2]) * 48'sd310313604;
    fill_l0_prod[3] <= 48'(fill_l0_acc[3]) * 48'sd310313604;
    fill_l0_prod[4] <= 48'(fill_l0_acc[4]) * 48'sd310313604;
    fill_l0_prod[5] <= 48'(fill_l0_acc[5]) * 48'sd310313604;
    fill_l0_prod[6] <= 48'(fill_l0_acc[6]) * 48'sd310313604;
    fill_l0_prod[7] <= 48'(fill_l0_acc[7]) * 48'sd310313604;
    fill_l0_prod[8] <= 48'(fill_l0_acc[8]) * 48'sd310313604;
    fill_l0_prod[9] <= 48'(fill_l0_acc[9]) * 48'sd310313604;
    fill_l0_prod[10] <= 48'(fill_l0_acc[10]) * 48'sd310313604;
    fill_l0_prod[11] <= 48'(fill_l0_acc[11]) * 48'sd310313604;
    fill_l0_prod[12] <= 48'(fill_l0_acc[12]) * 48'sd310313604;
    fill_l0_prod[13] <= 48'(fill_l0_acc[13]) * 48'sd310313604;
    fill_l0_prod[14] <= 48'(fill_l0_acc[14]) * 48'sd310313604;
    fill_l0_prod[15] <= 48'(fill_l0_acc[15]) * 48'sd310313604;
  end
  function automatic logic signed [7:0] fill_l0_requantize(input logic signed [47:0] value);
    logic [47:0] magnitude;
    logic [47:0] rounded;
    begin
      magnitude = value[47] ? 48'(-value) : 48'(value);
      rounded = (magnitude + (48'd1 << 30)) >> 31;
      if (value[47]) begin
        fill_l0_requantize = 8'sd0;
      end else begin
        if (rounded > 48'd127) fill_l0_requantize = 8'sd127;
        else fill_l0_requantize = 8'(rounded);
      end
    end
  endfunction
  always_ff @(posedge clk) begin
    fill_l0_out[0] <= fill_l0_requantize(fill_l0_prod[0]);
    fill_l0_out[1] <= fill_l0_requantize(fill_l0_prod[1]);
    fill_l0_out[2] <= fill_l0_requantize(fill_l0_prod[2]);
    fill_l0_out[3] <= fill_l0_requantize(fill_l0_prod[3]);
    fill_l0_out[4] <= fill_l0_requantize(fill_l0_prod[4]);
    fill_l0_out[5] <= fill_l0_requantize(fill_l0_prod[5]);
    fill_l0_out[6] <= fill_l0_requantize(fill_l0_prod[6]);
    fill_l0_out[7] <= fill_l0_requantize(fill_l0_prod[7]);
    fill_l0_out[8] <= fill_l0_requantize(fill_l0_prod[8]);
    fill_l0_out[9] <= fill_l0_requantize(fill_l0_prod[9]);
    fill_l0_out[10] <= fill_l0_requantize(fill_l0_prod[10]);
    fill_l0_out[11] <= fill_l0_requantize(fill_l0_prod[11]);
    fill_l0_out[12] <= fill_l0_requantize(fill_l0_prod[12]);
    fill_l0_out[13] <= fill_l0_requantize(fill_l0_prod[13]);
    fill_l0_out[14] <= fill_l0_requantize(fill_l0_prod[14]);
    fill_l0_out[15] <= fill_l0_requantize(fill_l0_prod[15]);
  end
  // fill_l1: 16 -> 8, accumulator 18 bits, multiplier 40403920, shift 31, relu
  logic signed [17:0] fill_l1_part [0:7][0:3];
  logic signed [17:0] fill_l1_acc [0:7];
  logic signed [49:0] fill_l1_prod [0:7];
  logic signed [7:0] fill_l1_out [0:7];
  always_ff @(posedge clk) begin
    fill_l1_part[0][0] <= 18'(fill_l0_out[0]) * -18'sd19
        + 18'(fill_l0_out[1]) * -18'sd38
        + 18'(fill_l0_out[2]) * -18'sd37
        + 18'(fill_l0_out[3]) * -18'sd38
        + 18'(fill_l0_out[4]) * -18'sd26;
    fill_l1_part[0][1] <= 18'(fill_l0_out[5]) * -18'sd11
        + 18'(fill_l0_out[6]) * -18'sd4
        + 18'(fill_l0_out[7]) * -18'sd22
        + 18'(fill_l0_out[8]) * -18'sd35
        + 18'(fill_l0_out[9]) * -18'sd28;
    fill_l1_part[0][2] <= 18'(fill_l0_out[10]) * -18'sd38
        + 18'(fill_l0_out[11]) * -18'sd36
        + 18'(fill_l0_out[12]) * 18'sd16
        + 18'(fill_l0_out[13]) * -18'sd17
        + 18'(fill_l0_out[14]) * -18'sd23;
    fill_l1_part[0][3] <= 18'(fill_l0_out[15]) * -18'sd16;
    fill_l1_part[1][0] <= 18'(fill_l0_out[0]) * -18'sd21
        + 18'(fill_l0_out[1]) * -18'sd45
        + 18'(fill_l0_out[2]) * -18'sd102
        + 18'(fill_l0_out[3]) * -18'sd88
        + 18'(fill_l0_out[4]) * -18'sd43;
    fill_l1_part[1][1] <= 18'(fill_l0_out[5]) * -18'sd38
        + 18'(fill_l0_out[6]) * 18'sd8
        + 18'(fill_l0_out[7]) * -18'sd4
        + 18'(fill_l0_out[8]) * 18'sd8
        + 18'(fill_l0_out[9]) * -18'sd52;
    fill_l1_part[1][2] <= 18'(fill_l0_out[10]) * 18'sd3
        + 18'(fill_l0_out[11]) * 18'sd44
        + 18'(fill_l0_out[12]) * -18'sd27
        + 18'(fill_l0_out[13]) * 18'sd5
        + 18'(fill_l0_out[14]) * 18'sd6;
    fill_l1_part[1][3] <= 18'(fill_l0_out[15]) * -18'sd6;
    fill_l1_part[2][0] <= 18'(fill_l0_out[0]) * -18'sd42
        + 18'(fill_l0_out[1]) * -18'sd4
        + 18'(fill_l0_out[2]) * -18'sd25
        + 18'(fill_l0_out[3]) * -18'sd23
        + 18'(fill_l0_out[4]) * 18'sd7;
    fill_l1_part[2][1] <= 18'(fill_l0_out[5]) * -18'sd44
        + 18'(fill_l0_out[6]) * -18'sd17
        + 18'(fill_l0_out[7]) * -18'sd18
        + 18'(fill_l0_out[8]) * -18'sd11
        + 18'(fill_l0_out[9]) * -18'sd15;
    fill_l1_part[2][2] <= 18'(fill_l0_out[10]) * -18'sd45
        + 18'(fill_l0_out[11]) * -18'sd43
        + 18'(fill_l0_out[12]) * -18'sd43
        + 18'(fill_l0_out[13]) * -18'sd38
        + 18'(fill_l0_out[14]) * -18'sd30;
    fill_l1_part[2][3] <= 18'(fill_l0_out[15]) * -18'sd49;
    fill_l1_part[3][0] <= 18'(fill_l0_out[0]) * -18'sd43
        + 18'(fill_l0_out[1]) * -18'sd103
        + 18'(fill_l0_out[2]) * 18'sd9
        + 18'(fill_l0_out[3]) * 18'sd124
        + 18'(fill_l0_out[4]) * 18'sd82;
    fill_l1_part[3][1] <= 18'(fill_l0_out[5]) * -18'sd127
        + 18'(fill_l0_out[6]) * 18'sd18
        + 18'(fill_l0_out[7]) * 18'sd11
        + 18'(fill_l0_out[8]) * 18'sd20
        + 18'(fill_l0_out[9]) * -18'sd84;
    fill_l1_part[3][2] <= 18'(fill_l0_out[10]) * 18'sd51
        + 18'(fill_l0_out[11]) * 18'sd92
        + 18'(fill_l0_out[12]) * 18'sd35
        + 18'(fill_l0_out[13]) * 18'sd7
        + 18'(fill_l0_out[14]) * -18'sd89;
    fill_l1_part[3][3] <= 18'(fill_l0_out[15]) * -18'sd51;
    fill_l1_part[4][0] <= 18'(fill_l0_out[0]) * 18'sd9
        + 18'(fill_l0_out[1]) * -18'sd40
        + 18'(fill_l0_out[2]) * -18'sd35
        + 18'(fill_l0_out[3]) * -18'sd31
        + 18'(fill_l0_out[4]) * -18'sd48;
    fill_l1_part[4][1] <= 18'(fill_l0_out[5]) * -18'sd31
        + 18'(fill_l0_out[6]) * -18'sd26
        + 18'(fill_l0_out[7]) * 18'sd5
        + 18'(fill_l0_out[8]) * -18'sd32
        + 18'(fill_l0_out[9]) * -18'sd42;
    fill_l1_part[4][2] <= 18'(fill_l0_out[10]) * -18'sd18
        + 18'(fill_l0_out[11]) * -18'sd7
        + 18'(fill_l0_out[12]) * 18'sd17
        + 18'(fill_l0_out[13]) * -18'sd19
        + 18'(fill_l0_out[14]) * 18'sd3;
    fill_l1_part[4][3] <= 18'(fill_l0_out[15]) * -18'sd38;
    fill_l1_part[5][0] <= 18'(fill_l0_out[0]) * -18'sd20
        + 18'(fill_l0_out[1]) * -18'sd5
        + 18'(fill_l0_out[2]) * -18'sd44
        + 18'(fill_l0_out[3]) * -18'sd43
        + 18'(fill_l0_out[4]) * -18'sd7;
    fill_l1_part[5][1] <= 18'(fill_l0_out[5]) * -18'sd62
        + 18'(fill_l0_out[6]) * -18'sd43
        + 18'(fill_l0_out[7]) * 18'sd21
        + 18'(fill_l0_out[8]) * -18'sd45
        + 18'(fill_l0_out[9]) * -18'sd30;
    fill_l1_part[5][2] <= 18'(fill_l0_out[10]) * -18'sd31
        + 18'(fill_l0_out[11]) * -18'sd16
        + 18'(fill_l0_out[12]) * -18'sd54
        + 18'(fill_l0_out[13]) * -18'sd18
        + 18'(fill_l0_out[14]) * -18'sd32;
    fill_l1_part[5][3] <= 18'(fill_l0_out[15]) * -18'sd42;
    fill_l1_part[6][0] <= 18'(fill_l0_out[0]) * 18'sd28
        + 18'(fill_l0_out[1]) * 18'sd72
        + 18'(fill_l0_out[2]) * -18'sd9
        + 18'(fill_l0_out[3]) * -18'sd21
        + 18'(fill_l0_out[4]) * -18'sd104;
    fill_l1_part[6][1] <= 18'(fill_l0_out[5]) * 18'sd23
        + 18'(fill_l0_out[6]) * -18'sd22
        + 18'(fill_l0_out[7]) * 18'sd31
        + 18'(fill_l0_out[8]) * 18'sd17
        + 18'(fill_l0_out[9]) * 18'sd39;
    fill_l1_part[6][2] <= 18'(fill_l0_out[10]) * -18'sd48
        + 18'(fill_l0_out[11]) * -18'sd61
        + 18'(fill_l0_out[12]) * -18'sd37
        + 18'(fill_l0_out[13]) * -18'sd11
        + 18'(fill_l0_out[14]) * 18'sd42;
    fill_l1_part[6][3] <= 18'(fill_l0_out[15]) * 18'sd28;
    fill_l1_part[7][0] <= 18'(fill_l0_out[0]) * -18'sd55
        + 18'(fill_l0_out[1]) * 18'sd27
        + 18'(fill_l0_out[2]) * -18'sd35
        + 18'(fill_l0_out[3]) * -18'sd15
        + 18'(fill_l0_out[4]) * -18'sd16;
    fill_l1_part[7][1] <= 18'(fill_l0_out[5]) * -18'sd31
        + 18'(fill_l0_out[6]) * 18'sd31
        + 18'(fill_l0_out[7]) * -18'sd42
        + 18'(fill_l0_out[8]) * -18'sd12
        + 18'(fill_l0_out[9]) * -18'sd47;
    fill_l1_part[7][2] <= 18'(fill_l0_out[10]) * 18'sd2
        + 18'(fill_l0_out[11]) * -18'sd26
        + 18'(fill_l0_out[12]) * -18'sd47
        + 18'(fill_l0_out[13]) * 18'sd62
        + 18'(fill_l0_out[14]) * -18'sd21;
    fill_l1_part[7][3] <= 18'(fill_l0_out[15]) * 18'sd23;
  end
  always_ff @(posedge clk) begin
    fill_l1_acc[0] <= -18'sd72 + fill_l1_part[0][0] + fill_l1_part[0][1] + fill_l1_part[0][2] + fill_l1_part[0][3];
    fill_l1_acc[1] <= 18'sd145 + fill_l1_part[1][0] + fill_l1_part[1][1] + fill_l1_part[1][2] + fill_l1_part[1][3];
    fill_l1_acc[2] <= -18'sd212 + fill_l1_part[2][0] + fill_l1_part[2][1] + fill_l1_part[2][2] + fill_l1_part[2][3];
    fill_l1_acc[3] <= -18'sd359 + fill_l1_part[3][0] + fill_l1_part[3][1] + fill_l1_part[3][2] + fill_l1_part[3][3];
    fill_l1_acc[4] <= -18'sd360 + fill_l1_part[4][0] + fill_l1_part[4][1] + fill_l1_part[4][2] + fill_l1_part[4][3];
    fill_l1_acc[5] <= -18'sd244 + fill_l1_part[5][0] + fill_l1_part[5][1] + fill_l1_part[5][2] + fill_l1_part[5][3];
    fill_l1_acc[6] <= 18'sd274 + fill_l1_part[6][0] + fill_l1_part[6][1] + fill_l1_part[6][2] + fill_l1_part[6][3];
    fill_l1_acc[7] <= -18'sd124 + fill_l1_part[7][0] + fill_l1_part[7][1] + fill_l1_part[7][2] + fill_l1_part[7][3];
  end
  always_ff @(posedge clk) begin
    fill_l1_prod[0] <= 50'(fill_l1_acc[0]) * 50'sd40403920;
    fill_l1_prod[1] <= 50'(fill_l1_acc[1]) * 50'sd40403920;
    fill_l1_prod[2] <= 50'(fill_l1_acc[2]) * 50'sd40403920;
    fill_l1_prod[3] <= 50'(fill_l1_acc[3]) * 50'sd40403920;
    fill_l1_prod[4] <= 50'(fill_l1_acc[4]) * 50'sd40403920;
    fill_l1_prod[5] <= 50'(fill_l1_acc[5]) * 50'sd40403920;
    fill_l1_prod[6] <= 50'(fill_l1_acc[6]) * 50'sd40403920;
    fill_l1_prod[7] <= 50'(fill_l1_acc[7]) * 50'sd40403920;
  end
  function automatic logic signed [7:0] fill_l1_requantize(input logic signed [49:0] value);
    logic [49:0] magnitude;
    logic [49:0] rounded;
    begin
      magnitude = value[49] ? 50'(-value) : 50'(value);
      rounded = (magnitude + (50'd1 << 30)) >> 31;
      if (value[49]) begin
        fill_l1_requantize = 8'sd0;
      end else begin
        if (rounded > 50'd127) fill_l1_requantize = 8'sd127;
        else fill_l1_requantize = 8'(rounded);
      end
    end
  endfunction
  always_ff @(posedge clk) begin
    fill_l1_out[0] <= fill_l1_requantize(fill_l1_prod[0]);
    fill_l1_out[1] <= fill_l1_requantize(fill_l1_prod[1]);
    fill_l1_out[2] <= fill_l1_requantize(fill_l1_prod[2]);
    fill_l1_out[3] <= fill_l1_requantize(fill_l1_prod[3]);
    fill_l1_out[4] <= fill_l1_requantize(fill_l1_prod[4]);
    fill_l1_out[5] <= fill_l1_requantize(fill_l1_prod[5]);
    fill_l1_out[6] <= fill_l1_requantize(fill_l1_prod[6]);
    fill_l1_out[7] <= fill_l1_requantize(fill_l1_prod[7]);
  end
  // fill_l2: 8 -> 1, accumulator 17 bits, multiplier 205323437, shift 31, identity
  logic signed [16:0] fill_l2_part [0:0][0:1];
  logic signed [16:0] fill_l2_acc [0:0];
  logic signed [48:0] fill_l2_prod [0:0];
  logic signed [7:0] fill_l2_out [0:0];
  always_ff @(posedge clk) begin
    fill_l2_part[0][0] <= 17'(fill_l1_out[0]) * 17'sd17
        + 17'(fill_l1_out[1]) * 17'sd18
        + 17'(fill_l1_out[2]) * -17'sd127
        + 17'(fill_l1_out[3]) * 17'sd13
        + 17'(fill_l1_out[4]) * 17'sd48;
    fill_l2_part[0][1] <= 17'(fill_l1_out[5]) * -17'sd31
        + 17'(fill_l1_out[6]) * -17'sd3
        + 17'(fill_l1_out[7]) * 17'sd5;
  end
  always_ff @(posedge clk) begin
    fill_l2_acc[0] <= 17'sd122 + fill_l2_part[0][0] + fill_l2_part[0][1];
  end
  always_ff @(posedge clk) begin
    fill_l2_prod[0] <= 49'(fill_l2_acc[0]) * 49'sd205323437;
  end
  function automatic logic signed [7:0] fill_l2_requantize(input logic signed [48:0] value);
    logic [48:0] magnitude;
    logic [48:0] rounded;
    begin
      magnitude = value[48] ? 49'(-value) : 49'(value);
      rounded = (magnitude + (49'd1 << 30)) >> 31;
      if (value[48]) begin
        if (rounded > 49'd128) fill_l2_requantize = -8'sd128;
        else fill_l2_requantize = 8'(-rounded);
      end else begin
        if (rounded > 49'd127) fill_l2_requantize = 8'sd127;
        else fill_l2_requantize = 8'(rounded);
      end
    end
  endfunction
  always_ff @(posedge clk) begin
    fill_l2_out[0] <= fill_l2_requantize(fill_l2_prod[0]);
  end
  // mark_l0: 20 -> 16, accumulator 16 bits, multiplier 57055742, shift 31, relu
  logic signed [15:0] mark_l0_part [0:15][0:3];
  logic signed [15:0] mark_l0_acc [0:15];
  logic signed [47:0] mark_l0_prod [0:15];
  logic signed [7:0] mark_l0_out [0:15];
  always_ff @(posedge clk) begin
    mark_l0_part[0][0] <= 16'(x[0]) * 16'sd7
        + 16'(x[3]) * 16'sd4
        + 16'(x[4]) * 16'sd4;
    mark_l0_part[0][1] <= 16'(x[5]) * 16'sd2
        + 16'(x[6]) * 16'sd1
        + 16'(x[8]) * 16'sd1
        + 16'(x[9]) * 16'sd19;
    mark_l0_part[0][2] <= 16'(x[11]) * 16'sd2
        + 16'(x[12]) * 16'sd1
        + 16'(x[13]) * 16'sd1
        + 16'(x[14]) * -16'sd2;
    mark_l0_part[0][3] <= 16'(x[15]) * 16'sd2
        + 16'(x[16]) * 16'sd1
        + 16'(x[17]) * -16'sd1
        + 16'(x[19]) * 16'sd4;
    mark_l0_part[1][0] <= 16'(x[0]) * -16'sd15
        + 16'(x[1]) * -16'sd1
        + 16'(x[2]) * -16'sd1
        + 16'(x[3]) * 16'sd28;
    mark_l0_part[1][1] <= 16'(x[5]) * -16'sd2
        + 16'(x[8]) * 16'sd1
        + 16'(x[9]) * -16'sd127;
    mark_l0_part[1][2] <= 16'(x[10]) * 16'sd1;
    mark_l0_part[1][3] <= 16'(x[16]) * -16'sd1;
    mark_l0_part[2][0] <= 16'(x[0]) * -16'sd9
        + 16'(x[2]) * 16'sd1
        + 16'(x[3]) * 16'sd10
        + 16'(x[4]) * 16'sd7;
    mark_l0_part[2][1] <= 16'(x[5]) * -16'sd2
        + 16'(x[6]) * 16'sd1
        + 16'(x[7]) * -16'sd1
        + 16'(x[8]) * 16'sd1
        + 16'(x[9]) * 16'sd82;
    mark_l0_part[2][2] <= 16'(x[10]) * 16'sd1
        + 16'(x[11]) * 16'sd1
        + 16'(x[13]) * 16'sd1
        + 16'(x[14]) * 16'sd1;
    mark_l0_part[2][3] <= 16'(x[15]) * -16'sd2
        + 16'(x[16]) * 16'sd13
        + 16'(x[17]) * 16'sd1
        + 16'(x[18]) * 16'sd4
        + 16'(x[19]) * 16'sd6;
    mark_l0_part[3][0] <= 16'(x[0]) * -16'sd4
        + 16'(x[2]) * -16'sd1
        + 16'(x[3]) * 16'sd6
        + 16'(x[4]) * -16'sd4;
    mark_l0_part[3][1] <= 16'(x[5]) * -16'sd11
        + 16'(x[6]) * -16'sd1
        + 16'(x[8]) * 16'sd3
        + 16'(x[9]) * -16'sd43;
    mark_l0_part[3][2] <= 16'(x[10]) * -16'sd1
        + 16'(x[11]) * -16'sd1
        + 16'(x[12]) * -16'sd4
        + 16'(x[13]) * -16'sd3
        + 16'(x[14]) * -16'sd3;
    mark_l0_part[3][3] <= 16'(x[15]) * -16'sd5
        + 16'(x[16]) * -16'sd5
        + 16'(x[17]) * 16'sd3
        + 16'(x[18]) * 16'sd3;
    mark_l0_part[4][0] <= 16'(x[0]) * -16'sd111
        + 16'(x[1]) * 16'sd1;
    mark_l0_part[4][1] <= 16'(x[5]) * 16'sd7
        + 16'(x[8]) * -16'sd3
        + 16'(x[9]) * 16'sd61;
    mark_l0_part[4][2] <= 16'sd0;
    mark_l0_part[4][3] <= 16'(x[16]) * -16'sd1;
    mark_l0_part[5][0] <= 16'(x[0]) * 16'sd20
        + 16'(x[3]) * -16'sd1;
    mark_l0_part[5][1] <= 16'(x[9]) * 16'sd22;
    mark_l0_part[5][2] <= 16'(x[12]) * -16'sd1
        + 16'(x[13]) * 16'sd1;
    mark_l0_part[5][3] <= 16'(x[16]) * 16'sd5
        + 16'(x[17]) * 16'sd1
        + 16'(x[18]) * -16'sd1
        + 16'(x[19]) * -16'sd1;
    mark_l0_part[6][0] <= 16'(x[0]) * 16'sd7
        + 16'(x[1]) * -16'sd1
        + 16'(x[3]) * 16'sd3
        + 16'(x[4]) * 16'sd1;
    mark_l0_part[6][1] <= 16'(x[5]) * -16'sd2
        + 16'(x[8]) * -16'sd1
        + 16'(x[9]) * -16'sd25;
    mark_l0_part[6][2] <= 16'(x[11]) * -16'sd1
        + 16'(x[13]) * 16'sd1
        + 16'(x[14]) * -16'sd1;
    mark_l0_part[6][3] <= 16'(x[16]) * -16'sd2
        + 16'(x[18]) * 16'sd1
        + 16'(x[19]) * 16'sd1;
    mark_l0_part[7][0] <= 16'(x[0]) * -16'sd1
        + 16'(x[1]) * 16'sd1
        + 16'(x[3]) * -16'sd1;
    mark_l0_part[7][1] <= 16'(x[5]) * 16'sd1
        + 16'(x[9]) * -16'sd16;
    mark_l0_part[7][2] <= 16'(x[10]) * -16'sd1
        + 16'(x[13]) * -16'sd1;
    mark_l0_part[7][3] <= 16'(x[15]) * 16'sd1
        + 16'(x[16]) * -16'sd2
        + 16'(x[19]) * 16'sd1;
    mark_l0_part[8][0] <= 16'(x[0]) * -16'sd2
        + 16'(x[3]) * 16'sd7
        + 16'(x[4]) * 16'sd5;
    mark_l0_part[8][1] <= 16'(x[7]) * -16'sd1
        + 16'(x[9]) * -16'sd26;
    mark_l0_part[8][2] <= 16'(x[10]) * 16'sd1
        + 16'(x[12]) * 16'sd1
        + 16'(x[13]) * -16'sd1;
    mark_l0_part[8][3] <= 16'(x[16]) * -16'sd6
        + 16'(x[17]) * -16'sd2
        + 16'(x[19]) * 16'sd2;
    mark_l0_part[9][0] <= 16'(x[0]) * 16'sd10
        + 16'(x[3]) * 16'sd1
        + 16'(x[4]) * -16'sd4;
    mark_l0_part[9][1] <= 16'(x[5]) * 16'sd1
        + 16'(x[6]) * 16'sd1
        + 16'(x[8]) * 16'sd1
        + 16'(x[9]) * 16'sd19;
    mark_l0_part[9][2] <= 16'(x[10]) * 16'sd1
        + 16'(x[11]) * -16'sd1
        + 16'(x[12]) * -16'sd1
        + 16'(x[14]) * 16'sd1;
    mark_l0_part[9][3] <= 16'(x[15]) * 16'sd1
        + 16'(x[16]) * -16'sd3
        + 16'(x[18]) * -16'sd3
        + 16'(x[19]) * -16'sd7;
    mark_l0_part[10][0] <= 16'(x[0]) * -16'sd29
        + 16'(x[1]) * 16'sd1
        + 16'(x[2]) * -16'sd2
        + 16'(x[3]) * 16'sd38
        + 16'(x[4]) * -16'sd1;
    mark_l0_part[10][1] <= 16'(x[5]) * -16'sd1
        + 16'(x[7]) * -16'sd1
        + 16'(x[8]) * -16'sd1
        + 16'(x[9]) * -16'sd90;
    mark_l0_part[10][2] <= 16'sd0;
    mark_l0_part[10][3] <= 16'sd0;
    mark_l0_part[11][0] <= 16'(x[0]) * -16'sd5
        + 16'(x[1]) * -16'sd1
        + 16'(x[2]) * -16'sd2
        + 16'(x[3]) * 16'sd23
        + 16'(x[4]) * 16'sd2;
    mark_l0_part[11][1] <= 16'(x[5]) * -16'sd2
        + 16'(x[6]) * -16'sd1
        + 16'(x[9]) * -16'sd50;
    mark_l0_part[11][2] <= 16'sd0;
    mark_l0_part[11][3] <= 16'sd0;
    mark_l0_part[12][0] <= 16'(x[0]) * 16'sd4
        + 16'(x[1]) * 16'sd1
        + 16'(x[2]) * 16'sd2
        + 16'(x[3]) * 16'sd2
        + 16'(x[4]) * 16'sd5;
    mark_l0_part[12][1] <= 16'(x[5]) * -16'sd2
        + 16'(x[6]) * -16'sd2
        + 16'(x[7]) * -16'sd1
        + 16'(x[9]) * 16'sd8;
    mark_l0_part[12][2] <= 16'(x[10]) * 16'sd1
        + 16'(x[11]) * -16'sd1
        + 16'(x[12]) * -16'sd1
        + 16'(x[13]) * 16'sd3
        + 16'(x[14]) * 16'sd2;
    mark_l0_part[12][3] <= 16'(x[15]) * 16'sd1
        + 16'(x[16]) * -16'sd8
        + 16'(x[17]) * 16'sd1
        + 16'(x[18]) * 16'sd15
        + 16'(x[19]) * 16'sd1;
    mark_l0_part[13][0] <= 16'(x[0]) * -16'sd2
        + 16'(x[3]) * -16'sd2
        + 16'(x[4]) * -16'sd8;
    mark_l0_part[13][1] <= 16'(x[8]) * -16'sd1
        + 16'(x[9]) * -16'sd21;
    mark_l0_part[13][2] <= 16'(x[12]) * 16'sd1;
    mark_l0_part[13][3] <= 16'(x[16]) * -16'sd5
        + 16'(x[17]) * -16'sd1
        + 16'(x[18]) * 16'sd1
        + 16'(x[19]) * 16'sd2;
    mark_l0_part[14][0] <= 16'(x[0]) * -16'sd7
        + 16'(x[1]) * -16'sd5
        + 16'(x[3]) * 16'sd1
        + 16'(x[4]) * -16'sd1;
    mark_l0_part[14][1] <= 16'(x[5]) * -16'sd22
        + 16'(x[8]) * 16'sd5
        + 16'(x[9]) * -16'sd17;
    mark_l0_part[14][2] <= 16'sd0;
    mark_l0_part[14][3] <= 16'sd0;
    mark_l0_part[15][0] <= 16'(x[0]) * -16'sd1
        + 16'(x[1]) * -16'sd2;
    mark_l0_part[15][1] <= 16'(x[5]) * -16'sd31
        + 16'(x[8]) * 16'sd2
        + 16'(x[9]) * -16'sd33;
    mark_l0_part[15][2] <= 16'sd0;
    mark_l0_part[15][3] <= 16'sd0;
  end
  always_ff @(posedge clk) begin
    mark_l0_acc[0] <= -16'sd207 + mark_l0_part[0][0] + mark_l0_part[0][1] + mark_l0_part[0][2] + mark_l0_part[0][3];
    mark_l0_acc[1] <= 16'sd41 + mark_l0_part[1][0] + mark_l0_part[1][1] + mark_l0_part[1][2] + mark_l0_part[1][3];
    mark_l0_acc[2] <= -16'sd464 + mark_l0_part[2][0] + mark_l0_part[2][1] + mark_l0_part[2][2] + mark_l0_part[2][3];
    mark_l0_acc[3] <= -16'sd102 + mark_l0_part[3][0] + mark_l0_part[3][1] + mark_l0_part[3][2] + mark_l0_part[3][3];
    mark_l0_acc[4] <= 16'sd212 + mark_l0_part[4][0] + mark_l0_part[4][1] + mark_l0_part[4][2] + mark_l0_part[4][3];
    mark_l0_acc[5] <= 16'sd162 + mark_l0_part[5][0] + mark_l0_part[5][1] + mark_l0_part[5][2] + mark_l0_part[5][3];
    mark_l0_acc[6] <= -16'sd7 + mark_l0_part[6][0] + mark_l0_part[6][1] + mark_l0_part[6][2] + mark_l0_part[6][3];
    mark_l0_acc[7] <= -16'sd94 + mark_l0_part[7][0] + mark_l0_part[7][1] + mark_l0_part[7][2] + mark_l0_part[7][3];
    mark_l0_acc[8] <= 16'sd102 + mark_l0_part[8][0] + mark_l0_part[8][1] + mark_l0_part[8][2] + mark_l0_part[8][3];
    mark_l0_acc[9] <= 16'sd234 + mark_l0_part[9][0] + mark_l0_part[9][1] + mark_l0_part[9][2] + mark_l0_part[9][3];
    mark_l0_acc[10] <= 16'sd119 + mark_l0_part[10][0] + mark_l0_part[10][1] + mark_l0_part[10][2] + mark_l0_part[10][3];
    mark_l0_acc[11] <= -16'sd4 + mark_l0_part[11][0] + mark_l0_part[11][1] + mark_l0_part[11][2] + mark_l0_part[11][3];
    mark_l0_acc[12] <= -16'sd404 + mark_l0_part[12][0] + mark_l0_part[12][1] + mark_l0_part[12][2] + mark_l0_part[12][3];
    mark_l0_acc[13] <= 16'sd259 + mark_l0_part[13][0] + mark_l0_part[13][1] + mark_l0_part[13][2] + mark_l0_part[13][3];
    mark_l0_acc[14] <= 16'sd39 + mark_l0_part[14][0] + mark_l0_part[14][1] + mark_l0_part[14][2] + mark_l0_part[14][3];
    mark_l0_acc[15] <= 16'sd7 + mark_l0_part[15][0] + mark_l0_part[15][1] + mark_l0_part[15][2] + mark_l0_part[15][3];
  end
  always_ff @(posedge clk) begin
    mark_l0_prod[0] <= 48'(mark_l0_acc[0]) * 48'sd57055742;
    mark_l0_prod[1] <= 48'(mark_l0_acc[1]) * 48'sd57055742;
    mark_l0_prod[2] <= 48'(mark_l0_acc[2]) * 48'sd57055742;
    mark_l0_prod[3] <= 48'(mark_l0_acc[3]) * 48'sd57055742;
    mark_l0_prod[4] <= 48'(mark_l0_acc[4]) * 48'sd57055742;
    mark_l0_prod[5] <= 48'(mark_l0_acc[5]) * 48'sd57055742;
    mark_l0_prod[6] <= 48'(mark_l0_acc[6]) * 48'sd57055742;
    mark_l0_prod[7] <= 48'(mark_l0_acc[7]) * 48'sd57055742;
    mark_l0_prod[8] <= 48'(mark_l0_acc[8]) * 48'sd57055742;
    mark_l0_prod[9] <= 48'(mark_l0_acc[9]) * 48'sd57055742;
    mark_l0_prod[10] <= 48'(mark_l0_acc[10]) * 48'sd57055742;
    mark_l0_prod[11] <= 48'(mark_l0_acc[11]) * 48'sd57055742;
    mark_l0_prod[12] <= 48'(mark_l0_acc[12]) * 48'sd57055742;
    mark_l0_prod[13] <= 48'(mark_l0_acc[13]) * 48'sd57055742;
    mark_l0_prod[14] <= 48'(mark_l0_acc[14]) * 48'sd57055742;
    mark_l0_prod[15] <= 48'(mark_l0_acc[15]) * 48'sd57055742;
  end
  function automatic logic signed [7:0] mark_l0_requantize(input logic signed [47:0] value);
    logic [47:0] magnitude;
    logic [47:0] rounded;
    begin
      magnitude = value[47] ? 48'(-value) : 48'(value);
      rounded = (magnitude + (48'd1 << 30)) >> 31;
      if (value[47]) begin
        mark_l0_requantize = 8'sd0;
      end else begin
        if (rounded > 48'd127) mark_l0_requantize = 8'sd127;
        else mark_l0_requantize = 8'(rounded);
      end
    end
  endfunction
  always_ff @(posedge clk) begin
    mark_l0_out[0] <= mark_l0_requantize(mark_l0_prod[0]);
    mark_l0_out[1] <= mark_l0_requantize(mark_l0_prod[1]);
    mark_l0_out[2] <= mark_l0_requantize(mark_l0_prod[2]);
    mark_l0_out[3] <= mark_l0_requantize(mark_l0_prod[3]);
    mark_l0_out[4] <= mark_l0_requantize(mark_l0_prod[4]);
    mark_l0_out[5] <= mark_l0_requantize(mark_l0_prod[5]);
    mark_l0_out[6] <= mark_l0_requantize(mark_l0_prod[6]);
    mark_l0_out[7] <= mark_l0_requantize(mark_l0_prod[7]);
    mark_l0_out[8] <= mark_l0_requantize(mark_l0_prod[8]);
    mark_l0_out[9] <= mark_l0_requantize(mark_l0_prod[9]);
    mark_l0_out[10] <= mark_l0_requantize(mark_l0_prod[10]);
    mark_l0_out[11] <= mark_l0_requantize(mark_l0_prod[11]);
    mark_l0_out[12] <= mark_l0_requantize(mark_l0_prod[12]);
    mark_l0_out[13] <= mark_l0_requantize(mark_l0_prod[13]);
    mark_l0_out[14] <= mark_l0_requantize(mark_l0_prod[14]);
    mark_l0_out[15] <= mark_l0_requantize(mark_l0_prod[15]);
  end
  // mark_l1: 16 -> 8, accumulator 17 bits, multiplier 408873434, shift 31, relu
  logic signed [16:0] mark_l1_part [0:7][0:3];
  logic signed [16:0] mark_l1_acc [0:7];
  logic signed [48:0] mark_l1_prod [0:7];
  logic signed [7:0] mark_l1_out [0:7];
  always_ff @(posedge clk) begin
    mark_l1_part[0][0] <= 17'(mark_l0_out[0]) * -17'sd2
        + 17'(mark_l0_out[1]) * 17'sd2
        + 17'(mark_l0_out[2]) * -17'sd3
        + 17'(mark_l0_out[3]) * -17'sd4
        + 17'(mark_l0_out[4]) * 17'sd4;
    mark_l1_part[0][1] <= 17'(mark_l0_out[5]) * 17'sd34
        + 17'(mark_l0_out[7]) * -17'sd6
        + 17'(mark_l0_out[8]) * 17'sd12
        + 17'(mark_l0_out[9]) * -17'sd1;
    mark_l1_part[0][2] <= 17'(mark_l0_out[10]) * -17'sd2
        + 17'(mark_l0_out[12]) * 17'sd2
        + 17'(mark_l0_out[13]) * 17'sd14
        + 17'(mark_l0_out[14]) * 17'sd15;
    mark_l1_part[0][3] <= 17'(mark_l0_out[15]) * 17'sd56;
    mark_l1_part[1][0] <= 17'(mark_l0_out[0]) * -17'sd3
        + 17'(mark_l0_out[1]) * -17'sd1
        + 17'(mark_l0_out[2]) * 17'sd2
        + 17'(mark_l0_out[3]) * -17'sd1
        + 17'(mark_l0_out[4]) * -17'sd4;
    mark_l1_part[1][1] <= 17'(mark_l0_out[5]) * 17'sd1
        + 17'(mark_l0_out[6]) * -17'sd6
        + 17'(mark_l0_out[7]) * 17'sd3
        + 17'(mark_l0_out[8]) * -17'sd5
        + 17'(mark_l0_out[9]) * 17'sd2;
    mark_l1_part[1][2] <= 17'(mark_l0_out[11]) * -17'sd1
        + 17'(mark_l0_out[12]) * -17'sd2
        + 17'(mark_l0_out[13]) * -17'sd1
        + 17'(mark_l0_out[14]) * -17'sd3;
    mark_l1_part[1][3] <= 17'(mark_l0_out[15]) * -17'sd2;
    mark_l1_part[2][0] <= 17'(mark_l0_out[0]) * -17'sd12
        + 17'(mark_l0_out[1]) * -17'sd11
        + 17'(mark_l0_out[3]) * -17'sd8
        + 17'(mark_l0_out[4]) * -17'sd5;
    mark_l1_part[2][1] <= 17'(mark_l0_out[5]) * -17'sd12
        + 17'(mark_l0_out[6]) * -17'sd6
        + 17'(mark_l0_out[7]) * -17'sd4
        + 17'(mark_l0_out[8]) * -17'sd6
        + 17'(mark_l0_out[9]) * -17'sd6;
    mark_l1_part[2][2] <= 17'(mark_l0_out[10]) * -17'sd10
        + 17'(mark_l0_out[11]) * -17'sd1
        + 17'(mark_l0_out[12]) * -17'sd9
        + 17'(mark_l0_out[13]) * -17'sd13
        + 17'(mark_l0_out[14]) * -17'sd4;
    mark_l1_part[2][3] <= 17'(mark_l0_out[15]) * -17'sd15;
    mark_l1_part[3][0] <= 17'(mark_l0_out[0]) * -17'sd10
        + 17'(mark_l0_out[1]) * -17'sd5
        + 17'(mark_l0_out[2]) * -17'sd7
        + 17'(mark_l0_out[3]) * -17'sd2
        + 17'(mark_l0_out[4]) * -17'sd6;
    mark_l1_part[3][1] <= 17'(mark_l0_out[5]) * -17'sd6
        + 17'(mark_l0_out[6]) * -17'sd4
        + 17'(mark_l0_out[7]) * -17'sd3
        + 17'(mark_l0_out[8]) * -17'sd3
        + 17'(mark_l0_out[9]) * -17'sd7;
    mark_l1_part[3][2] <= 17'(mark_l0_out[10]) * -17'sd9
        + 17'(mark_l0_out[11]) * -17'sd6
        + 17'(mark_l0_out[12]) * -17'sd7
        + 17'(mark_l0_out[13]) * -17'sd7
        + 17'(mark_l0_out[14]) * -17'sd5;
    mark_l1_part[3][3] <= 17'(mark_l0_out[15]) * -17'sd10;
    mark_l1_part[4][0] <= 17'(mark_l0_out[0]) * -17'sd3
        + 17'(mark_l0_out[1]) * -17'sd2
        + 17'(mark_l0_out[3]) * -17'sd2
        + 17'(mark_l0_out[4]) * -17'sd2;
    mark_l1_part[4][1] <= 17'(mark_l0_out[5]) * -17'sd6
        + 17'(mark_l0_out[6]) * -17'sd1
        + 17'(mark_l0_out[7]) * -17'sd1
        + 17'(mark_l0_out[8]) * -17'sd1
        + 17'(mark_l0_out[9]) * -17'sd5;
    mark_l1_part[4][2] <= 17'(mark_l0_out[10]) * -17'sd4
        + 17'(mark_l0_out[11]) * 17'sd2
        + 17'(mark_l0_out[12]) * -17'sd6
        + 17'(mark_l0_out[13]) * -17'sd1
        + 17'(mark_l0_out[14]) * -17'sd5;
    mark_l1_part[4][3] <= 17'(mark_l0_out[15]) * -17'sd8;
    mark_l1_part[5][0] <= 17'(mark_l0_out[0]) * 17'sd1
        + 17'(mark_l0_out[1]) * -17'sd1
        + 17'(mark_l0_out[3]) * -17'sd5
        + 17'(mark_l0_out[4]) * -17'sd6;
    mark_l1_part[5][1] <= 17'(mark_l0_out[5]) * -17'sd4
        + 17'(mark_l0_out[6]) * -17'sd3
        + 17'(mark_l0_out[7]) * -17'sd1
        + 17'(mark_l0_out[8]) * -17'sd4
        + 17'(mark_l0_out[9]) * -17'sd2;
    mark_l1_part[5][2] <= 17'(mark_l0_out[10]) * -17'sd5
        + 17'(mark_l0_out[11]) * 17'sd4
        + 17'(mark_l0_out[12]) * -17'sd5
        + 17'(mark_l0_out[13]) * -17'sd3
        + 17'(mark_l0_out[14]) * 17'sd1;
    mark_l1_part[5][3] <= 17'(mark_l0_out[15]) * -17'sd2;
    mark_l1_part[6][0] <= 17'(mark_l0_out[0]) * -17'sd7
        + 17'(mark_l0_out[1]) * -17'sd2
        + 17'(mark_l0_out[2]) * -17'sd5
        + 17'(mark_l0_out[3]) * -17'sd6
        + 17'(mark_l0_out[4]) * -17'sd5;
    mark_l1_part[6][1] <= 17'(mark_l0_out[5]) * -17'sd6
        + 17'(mark_l0_out[6]) * -17'sd5
        + 17'(mark_l0_out[7]) * -17'sd6
        + 17'(mark_l0_out[8]) * -17'sd8
        + 17'(mark_l0_out[9]) * -17'sd3;
    mark_l1_part[6][2] <= 17'(mark_l0_out[10]) * -17'sd4
        + 17'(mark_l0_out[11]) * 17'sd3
        + 17'(mark_l0_out[12]) * -17'sd6
        + 17'(mark_l0_out[13]) * -17'sd4
        + 17'(mark_l0_out[14]) * -17'sd4;
    mark_l1_part[6][3] <= 17'(mark_l0_out[15]) * -17'sd3;
    mark_l1_part[7][0] <= 17'(mark_l0_out[0]) * -17'sd1
        + 17'(mark_l0_out[1]) * 17'sd32
        + 17'(mark_l0_out[2]) * -17'sd4
        + 17'(mark_l0_out[4]) * -17'sd57;
    mark_l1_part[7][1] <= 17'(mark_l0_out[5]) * -17'sd3
        + 17'(mark_l0_out[6]) * -17'sd1
        + 17'(mark_l0_out[7]) * -17'sd2
        + 17'(mark_l0_out[8]) * -17'sd9;
    mark_l1_part[7][2] <= 17'(mark_l0_out[10]) * -17'sd43
        + 17'(mark_l0_out[11]) * 17'sd31
        + 17'(mark_l0_out[13]) * 17'sd10
        + 17'(mark_l0_out[14]) * 17'sd74;
    mark_l1_part[7][3] <= 17'(mark_l0_out[15]) * 17'sd127;
  end
  always_ff @(posedge clk) begin
    mark_l1_acc[0] <= 17'sd58 + mark_l1_part[0][0] + mark_l1_part[0][1] + mark_l1_part[0][2] + mark_l1_part[0][3];
    mark_l1_acc[1] <= -17'sd2 + mark_l1_part[1][0] + mark_l1_part[1][1] + mark_l1_part[1][2] + mark_l1_part[1][3];
    mark_l1_acc[2] <= -17'sd19 + mark_l1_part[2][0] + mark_l1_part[2][1] + mark_l1_part[2][2] + mark_l1_part[2][3];
    mark_l1_acc[3] <= -17'sd13 + mark_l1_part[3][0] + mark_l1_part[3][1] + mark_l1_part[3][2] + mark_l1_part[3][3];
    mark_l1_acc[4] <= -17'sd7 + mark_l1_part[4][0] + mark_l1_part[4][1] + mark_l1_part[4][2] + mark_l1_part[4][3];
    mark_l1_acc[5] <= -17'sd1 + mark_l1_part[5][0] + mark_l1_part[5][1] + mark_l1_part[5][2] + mark_l1_part[5][3];
    mark_l1_acc[6] <= -17'sd6 + mark_l1_part[6][0] + mark_l1_part[6][1] + mark_l1_part[6][2] + mark_l1_part[6][3];
    mark_l1_acc[7] <= 17'sd36 + mark_l1_part[7][0] + mark_l1_part[7][1] + mark_l1_part[7][2] + mark_l1_part[7][3];
  end
  always_ff @(posedge clk) begin
    mark_l1_prod[0] <= 49'(mark_l1_acc[0]) * 49'sd408873434;
    mark_l1_prod[1] <= 49'(mark_l1_acc[1]) * 49'sd408873434;
    mark_l1_prod[2] <= 49'(mark_l1_acc[2]) * 49'sd408873434;
    mark_l1_prod[3] <= 49'(mark_l1_acc[3]) * 49'sd408873434;
    mark_l1_prod[4] <= 49'(mark_l1_acc[4]) * 49'sd408873434;
    mark_l1_prod[5] <= 49'(mark_l1_acc[5]) * 49'sd408873434;
    mark_l1_prod[6] <= 49'(mark_l1_acc[6]) * 49'sd408873434;
    mark_l1_prod[7] <= 49'(mark_l1_acc[7]) * 49'sd408873434;
  end
  function automatic logic signed [7:0] mark_l1_requantize(input logic signed [48:0] value);
    logic [48:0] magnitude;
    logic [48:0] rounded;
    begin
      magnitude = value[48] ? 49'(-value) : 49'(value);
      rounded = (magnitude + (49'd1 << 30)) >> 31;
      if (value[48]) begin
        mark_l1_requantize = 8'sd0;
      end else begin
        if (rounded > 49'd127) mark_l1_requantize = 8'sd127;
        else mark_l1_requantize = 8'(rounded);
      end
    end
  endfunction
  always_ff @(posedge clk) begin
    mark_l1_out[0] <= mark_l1_requantize(mark_l1_prod[0]);
    mark_l1_out[1] <= mark_l1_requantize(mark_l1_prod[1]);
    mark_l1_out[2] <= mark_l1_requantize(mark_l1_prod[2]);
    mark_l1_out[3] <= mark_l1_requantize(mark_l1_prod[3]);
    mark_l1_out[4] <= mark_l1_requantize(mark_l1_prod[4]);
    mark_l1_out[5] <= mark_l1_requantize(mark_l1_prod[5]);
    mark_l1_out[6] <= mark_l1_requantize(mark_l1_prod[6]);
    mark_l1_out[7] <= mark_l1_requantize(mark_l1_prod[7]);
  end
  // mark_l2: 8 -> 1, accumulator 16 bits, multiplier 60742375, shift 31, identity
  logic signed [15:0] mark_l2_part [0:0][0:1];
  logic signed [15:0] mark_l2_acc [0:0];
  logic signed [47:0] mark_l2_prod [0:0];
  logic signed [7:0] mark_l2_out [0:0];
  always_ff @(posedge clk) begin
    mark_l2_part[0][0] <= 16'(mark_l1_out[0]) * 16'sd19
        + 16'(mark_l1_out[1]) * 16'sd6
        + 16'(mark_l1_out[3]) * 16'sd9
        + 16'(mark_l1_out[4]) * 16'sd49;
    mark_l2_part[0][1] <= 16'(mark_l1_out[5]) * -16'sd4
        + 16'(mark_l1_out[6]) * 16'sd7
        + 16'(mark_l1_out[7]) * 16'sd127;
  end
  always_ff @(posedge clk) begin
    mark_l2_acc[0] <= 16'sd148 + mark_l2_part[0][0] + mark_l2_part[0][1];
  end
  always_ff @(posedge clk) begin
    mark_l2_prod[0] <= 48'(mark_l2_acc[0]) * 48'sd60742375;
  end
  function automatic logic signed [7:0] mark_l2_requantize(input logic signed [47:0] value);
    logic [47:0] magnitude;
    logic [47:0] rounded;
    begin
      magnitude = value[47] ? 48'(-value) : 48'(value);
      rounded = (magnitude + (48'd1 << 30)) >> 31;
      if (value[47]) begin
        if (rounded > 48'd128) mark_l2_requantize = -8'sd128;
        else mark_l2_requantize = 8'(-rounded);
      end else begin
        if (rounded > 48'd127) mark_l2_requantize = 8'sd127;
        else mark_l2_requantize = 8'(rounded);
      end
    end
  endfunction
  always_ff @(posedge clk) begin
    mark_l2_out[0] <= mark_l2_requantize(mark_l2_prod[0]);
  end
  logic [11:0] valid_pipe;
  logic [63:0] ts_pipe [0:11];
  always_ff @(posedge clk) begin
    if (rst) valid_pipe <= '0;
    else valid_pipe <= {valid_pipe[10:0], in_valid};
    ts_pipe[0] <= in_timestamp;
    for (int i = 1; i < 12; i++) ts_pipe[i] <= ts_pipe[i - 1];
  end
  assign out_valid = valid_pipe[11];
  assign out_timestamp = ts_pipe[11];
  assign fill_probability = fill_l2_out[0];
  assign conditional_markout = mark_l2_out[0];
endmodule

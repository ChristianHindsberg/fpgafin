// Generated from fpgafin-int8-tree-v1 artifact 14c8df9e521bd2f29e3bc91bd7b8ed0e7ced321fb40c353f7962d296d8846f1d
// Status: provisional. Do not edit; regenerate with python -m src.commands.generate_itch_rtl.
// Fixed latency 3 cycles, one input per cycle.
module fpgafin_itch_tree (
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
  logic [2:0] valid_pipe;
  logic [63:0] ts_pipe [0:2];
  logic signed [31:0] fill_leaf [0:31];
  logic signed [31:0] fill_sum;
  logic signed [7:0] fill_out;
  logic signed [31:0] mark_leaf [0:31];
  logic signed [31:0] mark_sum;
  logic signed [7:0] mark_out;
  always_ff @(posedge clk) begin
    fill_leaf[0] <= (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
        ? (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
          ? (($signed({in_features[63], in_features[63:56]}) <= -9'sd24)
            ? (($signed({in_features[151], in_features[151:144]}) <= 9'sd31)
              ? 32'sd2039
              : 32'sd560)
            : (($signed({in_features[159], in_features[159:152]}) <= 9'sd31)
              ? 32'sd384
              : -32'sd54))
          : (($signed({in_features[151], in_features[151:144]}) <= 9'sd27)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? 32'sd1652
              : 32'sd1164)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? 32'sd4250
              : 32'sd3294)))
        : (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
          ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd3)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd30)
              ? -32'sd179
              : -32'sd384)
            : (($signed({in_features[159], in_features[159:152]}) <= 9'sd29)
              ? -32'sd322
              : -32'sd543))
          : (($signed({in_features[31], in_features[31:24]}) <= 9'sd3)
            ? (($signed({in_features[151], in_features[151:144]}) <= 9'sd26)
              ? 32'sd504
              : 32'sd1220)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd3)
              ? 32'sd514
              : -32'sd5))));
    fill_leaf[1] <= (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
        ? (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
          ? (($signed({in_features[63], in_features[63:56]}) <= -9'sd28)
            ? (($signed({in_features[95], in_features[95:88]}) <= 9'sd0)
              ? 32'sd596
              : 32'sd1989)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd458
              : 32'sd19))
          : (($signed({in_features[151], in_features[151:144]}) <= 9'sd27)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd5)
              ? 32'sd1183
              : 32'sd717)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? 32'sd3258
              : 32'sd2308)))
        : (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
          ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd31)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd129
              : -32'sd312)
            : (($signed({in_features[47], in_features[47:40]}) <= 9'sd3)
              ? -32'sd339
              : -32'sd484))
          : (($signed({in_features[71], in_features[71:64]}) <= 9'sd3)
            ? (($signed({in_features[151], in_features[151:144]}) <= 9'sd26)
              ? 32'sd329
              : 32'sd1103)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd5)
              ? 32'sd300
              : -32'sd86))));
    fill_leaf[2] <= (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
        ? (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
          ? (($signed({in_features[95], in_features[95:88]}) <= 9'sd0)
            ? (($signed({in_features[111], in_features[111:104]}) <= 9'sd0)
              ? -32'sd80
              : 32'sd428)
            : (($signed({in_features[63], in_features[63:56]}) <= -9'sd20)
              ? 32'sd1528
              : 32'sd416))
          : (($signed({in_features[151], in_features[151:144]}) <= 9'sd27)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? 32'sd1129
              : 32'sd710)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? 32'sd2749
              : 32'sd2072)))
        : (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
          ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd4)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd30)
              ? -32'sd118
              : -32'sd258)
            : (($signed({in_features[151], in_features[151:144]}) <= 9'sd29)
              ? -32'sd196
              : -32'sd375))
          : (($signed({in_features[71], in_features[71:64]}) <= 9'sd2)
            ? (($signed({in_features[151], in_features[151:144]}) <= 9'sd27)
              ? 32'sd304
              : 32'sd920)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd3)
              ? 32'sd358
              : 32'sd4))));
    fill_leaf[3] <= (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
        ? (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
          ? (($signed({in_features[151], in_features[151:144]}) <= 9'sd32)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? 32'sd507
              : -32'sd26)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd6)
              ? -32'sd49
              : -32'sd400))
          : (($signed({in_features[151], in_features[151:144]}) <= 9'sd27)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd10)
              ? 32'sd737
              : 32'sd81)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd7)
              ? 32'sd2049
              : 32'sd661)))
        : (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
          ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd31)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd1)
              ? -32'sd2
              : -32'sd185)
            : (($signed({in_features[47], in_features[47:40]}) <= 9'sd4)
              ? -32'sd221
              : -32'sd324))
          : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd33)
              ? 32'sd636
              : -32'sd94)
            : (($signed({in_features[55], in_features[55:48]}) <= 9'sd3)
              ? 32'sd297
              : -32'sd12))));
    fill_leaf[4] <= (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
        ? (($signed({in_features[103], in_features[103:96]}) <= 9'sd2)
          ? (($signed({in_features[151], in_features[151:144]}) <= 9'sd30)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? 32'sd689
              : 32'sd22)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd4)
              ? 32'sd152
              : -32'sd220))
          : (($signed({in_features[151], in_features[151:144]}) <= 9'sd26)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd5)
              ? 32'sd507
              : 32'sd1145)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? 32'sd1922
              : 32'sd1373)))
        : (($signed({in_features[103], in_features[103:96]}) <= 9'sd2)
          ? (($signed({in_features[71], in_features[71:64]}) <= 9'sd1)
            ? (($signed({in_features[111], in_features[111:104]}) <= 9'sd0)
              ? -32'sd123
              : 32'sd52)
            : (($signed({in_features[151], in_features[151:144]}) <= 9'sd29)
              ? -32'sd88
              : -32'sd230))
          : (($signed({in_features[71], in_features[71:64]}) <= 9'sd4)
            ? (($signed({in_features[151], in_features[151:144]}) <= 9'sd26)
              ? 32'sd160
              : 32'sd663)
            : (($signed({in_features[87], in_features[87:80]}) <= 9'sd21)
              ? -32'sd4
              : 32'sd509))));
    fill_leaf[5] <= (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
        ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
          ? (($signed({in_features[63], in_features[63:56]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? 32'sd358
              : -32'sd201)
            : (($signed({in_features[159], in_features[159:152]}) <= 9'sd29)
              ? 32'sd156
              : -32'sd188))
          : (($signed({in_features[31], in_features[31:24]}) <= 9'sd5)
            ? (($signed({in_features[111], in_features[111:104]}) <= 9'sd0)
              ? -32'sd129
              : 32'sd5)
            : (($signed({in_features[151], in_features[151:144]}) <= 9'sd28)
              ? -32'sd78
              : -32'sd215)))
        : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
          ? (($signed({in_features[151], in_features[151:144]}) <= 9'sd26)
            ? (($signed({in_features[87], in_features[87:80]}) <= 9'sd25)
              ? 32'sd360
              : 32'sd1067)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd10)
              ? 32'sd1322
              : -32'sd315))
          : (($signed({in_features[31], in_features[31:24]}) <= 9'sd3)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd33)
              ? 32'sd402
              : -32'sd146)
            : (($signed({in_features[151], in_features[151:144]}) <= 9'sd26)
              ? -32'sd100
              : 32'sd123))));
    fill_leaf[6] <= (($signed({in_features[143], in_features[143:136]}) <= 9'sd31)
        ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
          ? (($signed({in_features[63], in_features[63:56]}) <= -9'sd12)
            ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd15)
              ? 32'sd288
              : 32'sd1238)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd443
              : 32'sd32))
          : (($signed({in_features[103], in_features[103:96]}) <= 9'sd3)
            ? (($signed({in_features[111], in_features[111:104]}) <= 9'sd0)
              ? -32'sd94
              : 32'sd49)
            : (($signed({in_features[55], in_features[55:48]}) <= 9'sd4)
              ? 32'sd353
              : 32'sd14)))
        : (($signed({in_features[31], in_features[31:24]}) <= 9'sd7)
          ? (($signed({in_features[119], in_features[119:112]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? 32'sd59
              : -32'sd174)
            : (($signed({in_features[95], in_features[95:88]}) <= 9'sd0)
              ? -32'sd251
              : 32'sd319))
          : (($signed({in_features[31], in_features[31:24]}) <= 9'sd12)
            ? (($signed({in_features[15], in_features[15:8]}) <= 9'sd17)
              ? -32'sd236
              : -32'sd136)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd397
              : -32'sd213))));
    fill_leaf[7] <= (($signed({in_features[31], in_features[31:24]}) <= 9'sd3)
        ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[23], in_features[23:16]}) <= 9'sd24)
              ? 32'sd408
              : 32'sd1706)
            : (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
              ? -32'sd36
              : 32'sd316))
          : (($signed({in_features[143], in_features[143:136]}) <= 9'sd33)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd0)
              ? -32'sd57
              : -32'sd398)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd433
              : -32'sd219)))
        : (($signed({in_features[151], in_features[151:144]}) <= 9'sd29)
          ? (($signed({in_features[63], in_features[63:56]}) <= -9'sd9)
            ? (($signed({in_features[71], in_features[71:64]}) <= 9'sd24)
              ? 32'sd962
              : 32'sd34)
            : (($signed({in_features[111], in_features[111:104]}) <= 9'sd0)
              ? -32'sd54
              : 32'sd222))
          : (($signed({in_features[31], in_features[31:24]}) <= 9'sd9)
            ? (($signed({in_features[23], in_features[23:16]}) <= 9'sd22)
              ? -32'sd118
              : 32'sd124)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd283
              : -32'sd169))));
    fill_leaf[8] <= (($signed({in_features[103], in_features[103:96]}) <= 9'sd3)
        ? (($signed({in_features[95], in_features[95:88]}) <= 9'sd0)
          ? (($signed({in_features[111], in_features[111:104]}) <= 9'sd0)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd1)
              ? 32'sd42
              : -32'sd148)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd251
              : -32'sd43))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd17)
              ? 32'sd183
              : 32'sd667)
            : (($signed({in_features[95], in_features[95:88]}) <= 9'sd1)
              ? 32'sd90
              : -32'sd42)))
        : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
          ? (($signed({in_features[151], in_features[151:144]}) <= 9'sd26)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd6)
              ? 32'sd409
              : -32'sd56)
            : (($signed({in_features[151], in_features[151:144]}) <= 9'sd35)
              ? 32'sd1050
              : -32'sd567))
          : (($signed({in_features[151], in_features[151:144]}) <= 9'sd26)
            ? (($signed({in_features[87], in_features[87:80]}) <= 9'sd21)
              ? -32'sd57
              : 32'sd419)
            : (($signed({in_features[55], in_features[55:48]}) <= 9'sd4)
              ? 32'sd414
              : 32'sd1))));
    fill_leaf[9] <= (($signed({in_features[143], in_features[143:136]}) <= 9'sd32)
        ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd1)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd687
              : 32'sd114)
            : (($signed({in_features[135], in_features[135:128]}) <= 9'sd0)
              ? -32'sd66
              : 32'sd134))
          : (($signed({in_features[63], in_features[63:56]}) <= -9'sd15)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd529
              : 32'sd10)
            : (($signed({in_features[111], in_features[111:104]}) <= 9'sd0)
              ? -32'sd51
              : 32'sd113)))
        : (($signed({in_features[143], in_features[143:136]}) <= 9'sd34)
          ? (($signed({in_features[119], in_features[119:112]}) <= 9'sd0)
            ? (($signed({in_features[87], in_features[87:80]}) <= 9'sd0)
              ? -32'sd12
              : -32'sd166)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd218
              : -32'sd133))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd3)
              ? -32'sd282
              : -32'sd514)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd4)
              ? -32'sd221
              : -32'sd125))));
    fill_leaf[10] <= (($signed({in_features[31], in_features[31:24]}) <= 9'sd5)
        ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd19)
          ? (($signed({in_features[103], in_features[103:96]}) <= 9'sd4)
            ? (($signed({in_features[111], in_features[111:104]}) <= 9'sd0)
              ? -32'sd28
              : 32'sd152)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd672
              : 32'sd178))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[55], in_features[55:48]}) <= 9'sd15)
              ? 32'sd39
              : 32'sd1248)
            : (($signed({in_features[159], in_features[159:152]}) <= 9'sd29)
              ? 32'sd567
              : -32'sd71)))
        : (($signed({in_features[151], in_features[151:144]}) <= 9'sd29)
          ? (($signed({in_features[15], in_features[15:8]}) <= 9'sd37)
            ? (($signed({in_features[55], in_features[55:48]}) <= 9'sd16)
              ? -32'sd118
              : 32'sd362)
            : (($signed({in_features[55], in_features[55:48]}) <= 9'sd44)
              ? -32'sd241
              : -32'sd474))
          : (($signed({in_features[31], in_features[31:24]}) <= 9'sd12)
            ? (($signed({in_features[15], in_features[15:8]}) <= 9'sd12)
              ? -32'sd132
              : -32'sd42)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd293
              : -32'sd114))));
    fill_leaf[11] <= (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
        ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[111], in_features[111:104]}) <= 9'sd0)
              ? 32'sd275
              : 32'sd724)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd0)
              ? 32'sd133
              : -32'sd20))
          : (($signed({in_features[7], in_features[7:0]}) <= 9'sd3)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd1)
              ? 32'sd114
              : -32'sd52)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd240
              : -32'sd42)))
        : (($signed({in_features[151], in_features[151:144]}) <= 9'sd29)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd405
              : -32'sd18)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd9)
              ? -32'sd57
              : -32'sd438))
          : (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
            ? (($signed({in_features[95], in_features[95:88]}) <= 9'sd0)
              ? -32'sd88
              : 32'sd14)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd4)
              ? 32'sd567
              : -32'sd16))));
    fill_leaf[12] <= (($signed({in_features[159], in_features[159:152]}) <= 9'sd30)
        ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd11)
              ? 32'sd415
              : -32'sd309)
            : (($signed({in_features[15], in_features[15:8]}) <= 9'sd26)
              ? 32'sd35
              : -32'sd164))
          : (($signed({in_features[127], in_features[127:120]}) <= 9'sd0)
            ? (($signed({in_features[119], in_features[119:112]}) <= 9'sd0)
              ? 32'sd48
              : -32'sd142)
            : (($signed({in_features[151], in_features[151:144]}) <= 9'sd27)
              ? 32'sd1
              : -32'sd332)))
        : (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
          ? (($signed({in_features[95], in_features[95:88]}) <= 9'sd0)
            ? (($signed({in_features[111], in_features[111:104]}) <= 9'sd0)
              ? -32'sd104
              : 32'sd9)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd4)
              ? 32'sd141
              : -32'sd96))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? 32'sd757
              : 32'sd141)
            : (($signed({in_features[159], in_features[159:152]}) <= 9'sd32)
              ? 32'sd151
              : -32'sd122))));
    fill_leaf[13] <= (($signed({in_features[159], in_features[159:152]}) <= 9'sd33)
        ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd1)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd566
              : 32'sd54)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? 32'sd103
              : -32'sd79))
          : (($signed({in_features[95], in_features[95:88]}) <= 9'sd0)
            ? (($signed({in_features[119], in_features[119:112]}) <= 9'sd0)
              ? -32'sd1
              : -32'sd111)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd192
              : -32'sd2)))
        : (($signed({in_features[39], in_features[39:32]}) <= 9'sd2)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
              ? -32'sd345
              : -32'sd1001)
            : (($signed({in_features[103], in_features[103:96]}) <= 9'sd1)
              ? -32'sd131
              : -32'sd491))
          : (($signed({in_features[63], in_features[63:56]}) <= -9'sd24)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd329
              : -32'sd99)
            : (($signed({in_features[103], in_features[103:96]}) <= 9'sd44)
              ? -32'sd92
              : 32'sd201))));
    fill_leaf[14] <= (($signed({in_features[31], in_features[31:24]}) <= 9'sd7)
        ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd19)
          ? (($signed({in_features[71], in_features[71:64]}) <= 9'sd1)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? 32'sd197
              : -32'sd29)
            : (($signed({in_features[95], in_features[95:88]}) <= 9'sd31)
              ? -32'sd60
              : 32'sd641))
          : (($signed({in_features[71], in_features[71:64]}) <= 9'sd19)
            ? (($signed({in_features[23], in_features[23:16]}) <= 9'sd12)
              ? -32'sd36
              : 32'sd974)
            : (($signed({in_features[159], in_features[159:152]}) <= 9'sd28)
              ? 32'sd574
              : 32'sd22)))
        : (($signed({in_features[71], in_features[71:64]}) <= 9'sd41)
          ? (($signed({in_features[55], in_features[55:48]}) <= 9'sd18)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd168
              : -32'sd33)
            : (($signed({in_features[55], in_features[55:48]}) <= 9'sd46)
              ? 32'sd68
              : -32'sd162))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd30)
              ? -32'sd435
              : -32'sd190)
            : (($signed({in_features[159], in_features[159:152]}) <= 9'sd29)
              ? -32'sd218
              : -32'sd91))));
    fill_leaf[15] <= (($signed({in_features[159], in_features[159:152]}) <= 9'sd29)
        ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[15], in_features[15:8]}) <= 9'sd33)
              ? 32'sd409
              : -32'sd277)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd7)
              ? 32'sd75
              : -32'sd103))
          : (($signed({in_features[151], in_features[151:144]}) <= 9'sd30)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd1)
              ? 32'sd168
              : 32'sd3)
            : (($signed({in_features[127], in_features[127:120]}) <= 9'sd0)
              ? -32'sd75
              : -32'sd295)))
        : (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
          ? (($signed({in_features[39], in_features[39:32]}) <= 9'sd1)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd230
              : -32'sd68)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd2)
              ? 32'sd24
              : -32'sd54))
          : (($signed({in_features[151], in_features[151:144]}) <= 9'sd27)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd33)
              ? -32'sd15
              : -32'sd430)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd469
              : 32'sd134))));
    fill_leaf[16] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd3)
        ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd3)
          ? (($signed({in_features[119], in_features[119:112]}) <= 9'sd0)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd203
              : 32'sd9)
            : (($signed({in_features[95], in_features[95:88]}) <= 9'sd7)
              ? -32'sd99
              : 32'sd717))
          : (($signed({in_features[95], in_features[95:88]}) <= 9'sd31)
            ? (($signed({in_features[71], in_features[71:64]}) <= 9'sd40)
              ? -32'sd24
              : -32'sd133)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd26)
              ? 32'sd505
              : -32'sd54)))
        : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
          ? (($signed({in_features[151], in_features[151:144]}) <= 9'sd32)
            ? (($signed({in_features[135], in_features[135:128]}) <= 9'sd0)
              ? -32'sd189
              : -32'sd84)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd370
              : -32'sd213))
          : (($signed({in_features[143], in_features[143:136]}) <= 9'sd33)
            ? (($signed({in_features[135], in_features[135:128]}) <= 9'sd0)
              ? -32'sd37
              : 32'sd22)
            : (($signed({in_features[159], in_features[159:152]}) <= 9'sd24)
              ? -32'sd209
              : -32'sd95))));
    fill_leaf[17] <= (($signed({in_features[127], in_features[127:120]}) <= 9'sd0)
        ? (($signed({in_features[143], in_features[143:136]}) <= 9'sd29)
          ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd12)
            ? (($signed({in_features[55], in_features[55:48]}) <= 9'sd16)
              ? 32'sd96
              : 32'sd331)
            : (($signed({in_features[55], in_features[55:48]}) <= 9'sd3)
              ? 32'sd271
              : -32'sd230))
          : (($signed({in_features[119], in_features[119:112]}) <= 9'sd0)
            ? (($signed({in_features[87], in_features[87:80]}) <= 9'sd0)
              ? 32'sd35
              : -32'sd65)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd5)
              ? -32'sd111
              : -32'sd13)))
        : (($signed({in_features[151], in_features[151:144]}) <= 9'sd27)
          ? (($signed({in_features[119], in_features[119:112]}) <= 9'sd29)
            ? (($signed({in_features[87], in_features[87:80]}) <= 9'sd10)
              ? 32'sd22
              : 32'sd241)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd9)
              ? 32'sd873
              : 32'sd119))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd513
              : -32'sd344)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd4)
              ? -32'sd124
              : -32'sd44))));
    fill_leaf[18] <= (($signed({in_features[111], in_features[111:104]}) <= 9'sd9)
        ? (($signed({in_features[103], in_features[103:96]}) <= 9'sd48)
          ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd0)
            ? (($signed({in_features[143], in_features[143:136]}) <= 9'sd33)
              ? 32'sd10
              : -32'sd78)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd246
              : -32'sd70))
          : (($signed({in_features[71], in_features[71:64]}) <= 9'sd3)
            ? (($signed({in_features[151], in_features[151:144]}) <= 9'sd5)
              ? 32'sd107
              : 32'sd506)
            : (($signed({in_features[103], in_features[103:96]}) <= 9'sd118)
              ? -32'sd97
              : 32'sd196)))
        : (($signed({in_features[31], in_features[31:24]}) <= 9'sd10)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? 32'sd588
              : 32'sd140)
            : (($signed({in_features[87], in_features[87:80]}) <= 9'sd6)
              ? 32'sd28
              : 32'sd309))
          : (($signed({in_features[71], in_features[71:64]}) <= 9'sd43)
            ? (($signed({in_features[55], in_features[55:48]}) <= 9'sd46)
              ? 32'sd51
              : -32'sd145)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd260
              : -32'sd113))));
    fill_leaf[19] <= (($signed({in_features[159], in_features[159:152]}) <= 9'sd28)
        ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd12)
              ? 32'sd370
              : -32'sd212)
            : (($signed({in_features[63], in_features[63:56]}) <= -9'sd12)
              ? 32'sd231
              : -32'sd6))
          : (($signed({in_features[151], in_features[151:144]}) <= 9'sd31)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd1)
              ? 32'sd137
              : 32'sd5)
            : (($signed({in_features[143], in_features[143:136]}) <= 9'sd34)
              ? -32'sd86
              : -32'sd322)))
        : (($signed({in_features[39], in_features[39:32]}) <= 9'sd2)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd0)
              ? -32'sd90
              : -32'sd299)
            : (($signed({in_features[103], in_features[103:96]}) <= 9'sd53)
              ? -32'sd29
              : 32'sd261))
          : (($signed({in_features[71], in_features[71:64]}) <= 9'sd1)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? 32'sd180
              : 32'sd5)
            : (($signed({in_features[47], in_features[47:40]}) <= 9'sd18)
              ? -32'sd49
              : 32'sd27))));
    fill_leaf[20] <= (($signed({in_features[31], in_features[31:24]}) <= 9'sd1)
        ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd32)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd361
              : 32'sd32)
            : (($signed({in_features[135], in_features[135:128]}) <= 9'sd0)
              ? -32'sd12
              : 32'sd93))
          : (($signed({in_features[39], in_features[39:32]}) <= 9'sd2)
            ? (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
              ? -32'sd161
              : -32'sd457)
            : (($signed({in_features[159], in_features[159:152]}) <= 9'sd34)
              ? 32'sd24
              : -32'sd210)))
        : (($signed({in_features[95], in_features[95:88]}) <= 9'sd31)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd3)
            ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd3)
              ? 32'sd29
              : -32'sd34)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd142
              : -32'sd28))
          : (($signed({in_features[71], in_features[71:64]}) <= 9'sd23)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd4)
              ? 32'sd774
              : 32'sd318)
            : (($signed({in_features[55], in_features[55:48]}) <= 9'sd26)
              ? 32'sd341
              : -32'sd98))));
    fill_leaf[21] <= (($signed({in_features[111], in_features[111:104]}) <= 9'sd9)
        ? (($signed({in_features[103], in_features[103:96]}) <= 9'sd50)
          ? (($signed({in_features[119], in_features[119:112]}) <= 9'sd0)
            ? (($signed({in_features[71], in_features[71:64]}) <= 9'sd2)
              ? 32'sd35
              : -32'sd32)
            : (($signed({in_features[95], in_features[95:88]}) <= 9'sd3)
              ? -32'sd60
              : 32'sd190))
          : (($signed({in_features[71], in_features[71:64]}) <= 9'sd5)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd35)
              ? 32'sd475
              : -32'sd306)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd41)
              ? 32'sd75
              : -32'sd552)))
        : (($signed({in_features[31], in_features[31:24]}) <= 9'sd9)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[55], in_features[55:48]}) <= 9'sd17)
              ? 32'sd244
              : 32'sd640)
            : (($signed({in_features[159], in_features[159:152]}) <= 9'sd30)
              ? 32'sd136
              : -32'sd22))
          : (($signed({in_features[55], in_features[55:48]}) <= 9'sd44)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd13)
              ? 32'sd85
              : -32'sd90)
            : (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
              ? -32'sd126
              : -32'sd484))));
    fill_leaf[22] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
        ? (($signed({in_features[71], in_features[71:64]}) <= 9'sd0)
          ? (($signed({in_features[119], in_features[119:112]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? 32'sd247
              : 32'sd42)
            : (($signed({in_features[159], in_features[159:152]}) <= 9'sd29)
              ? 32'sd57
              : -32'sd149))
          : (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd34)
              ? 32'sd274
              : -32'sd464)
            : (($signed({in_features[55], in_features[55:48]}) <= 9'sd17)
              ? -32'sd27
              : 32'sd45)))
        : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd5)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd1)
              ? 32'sd40
              : -32'sd79)
            : (($signed({in_features[95], in_features[95:88]}) <= 9'sd0)
              ? -32'sd146
              : -32'sd321))
          : (($signed({in_features[151], in_features[151:144]}) <= 9'sd34)
            ? (($signed({in_features[135], in_features[135:128]}) <= 9'sd0)
              ? -32'sd25
              : 32'sd8)
            : (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
              ? -32'sd122
              : -32'sd747))));
    fill_leaf[23] <= (($signed({in_features[71], in_features[71:64]}) <= 9'sd39)
        ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd19)
          ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd5)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? 32'sd35
              : -32'sd35)
            : (($signed({in_features[95], in_features[95:88]}) <= 9'sd48)
              ? -32'sd53
              : 32'sd361))
          : (($signed({in_features[31], in_features[31:24]}) <= 9'sd4)
            ? (($signed({in_features[23], in_features[23:16]}) <= 9'sd13)
              ? -32'sd32
              : 32'sd657)
            : (($signed({in_features[55], in_features[55:48]}) <= 9'sd47)
              ? 32'sd94
              : -32'sd94)))
        : (($signed({in_features[159], in_features[159:152]}) <= 9'sd31)
          ? (($signed({in_features[55], in_features[55:48]}) <= 9'sd41)
            ? (($signed({in_features[71], in_features[71:64]}) <= 9'sd46)
              ? 32'sd6
              : -32'sd142)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd288
              : -32'sd132))
          : (($signed({in_features[95], in_features[95:88]}) <= 9'sd0)
            ? (($signed({in_features[111], in_features[111:104]}) <= 9'sd0)
              ? -32'sd3
              : -32'sd79)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd188
              : -32'sd86))));
    fill_leaf[24] <= (($signed({in_features[127], in_features[127:120]}) <= 9'sd0)
        ? (($signed({in_features[143], in_features[143:136]}) <= 9'sd30)
          ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd4)
            ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd17)
              ? 32'sd70
              : 32'sd405)
            : (($signed({in_features[15], in_features[15:8]}) <= 9'sd8)
              ? -32'sd89
              : 32'sd43))
          : (($signed({in_features[87], in_features[87:80]}) <= 9'sd0)
            ? (($signed({in_features[119], in_features[119:112]}) <= 9'sd0)
              ? 32'sd18
              : -32'sd46)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd5)
              ? -32'sd88
              : 32'sd3)))
        : (($signed({in_features[151], in_features[151:144]}) <= 9'sd27)
          ? (($signed({in_features[119], in_features[119:112]}) <= 9'sd62)
            ? (($signed({in_features[23], in_features[23:16]}) <= 9'sd9)
              ? 32'sd7
              : 32'sd173)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd6)
              ? 32'sd848
              : 32'sd246))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd3)
              ? -32'sd318
              : -32'sd172)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd3)
              ? -32'sd97
              : -32'sd18))));
    fill_leaf[25] <= (($signed({in_features[71], in_features[71:64]}) <= 9'sd35)
        ? (($signed({in_features[55], in_features[55:48]}) <= 9'sd20)
          ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd4)
            ? (($signed({in_features[119], in_features[119:112]}) <= 9'sd0)
              ? 32'sd28
              : -32'sd53)
            : (($signed({in_features[95], in_features[95:88]}) <= 9'sd46)
              ? -32'sd40
              : 32'sd410))
          : (($signed({in_features[47], in_features[47:40]}) <= 9'sd15)
            ? (($signed({in_features[71], in_features[71:64]}) <= 9'sd1)
              ? 32'sd44
              : -32'sd83)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd21)
              ? 32'sd361
              : 32'sd43)))
        : (($signed({in_features[23], in_features[23:16]}) <= 9'sd49)
          ? (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
            ? (($signed({in_features[55], in_features[55:48]}) <= 9'sd41)
              ? -32'sd33
              : -32'sd103)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd3)
              ? -32'sd799
              : -32'sd298))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[151], in_features[151:144]}) <= 9'sd31)
              ? -32'sd621
              : -32'sd135)
            : (($signed({in_features[159], in_features[159:152]}) <= 9'sd29)
              ? -32'sd267
              : -32'sd106))));
    fill_leaf[26] <= (($signed({in_features[159], in_features[159:152]}) <= 9'sd28)
        ? (($signed({in_features[55], in_features[55:48]}) <= 9'sd46)
          ? (($signed({in_features[23], in_features[23:16]}) <= 9'sd10)
            ? (($signed({in_features[151], in_features[151:144]}) <= 9'sd33)
              ? 32'sd40
              : -32'sd211)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd30)
              ? 32'sd425
              : 32'sd12))
          : (($signed({in_features[23], in_features[23:16]}) <= 9'sd41)
            ? (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
              ? -32'sd133
              : -32'sd466)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd14)
              ? 32'sd239
              : -32'sd431)))
        : (($signed({in_features[39], in_features[39:32]}) <= 9'sd1)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[63], in_features[63:56]}) <= -9'sd24)
              ? -32'sd671
              : -32'sd126)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd4)
              ? -32'sd46
              : 32'sd13))
          : (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
            ? (($signed({in_features[143], in_features[143:136]}) <= 9'sd15)
              ? -32'sd131
              : -32'sd2)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd3)
              ? 32'sd206
              : -32'sd73))));
    fill_leaf[27] <= (($signed({in_features[135], in_features[135:128]}) <= 9'sd0)
        ? (($signed({in_features[143], in_features[143:136]}) <= 9'sd10)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[63], in_features[63:56]}) <= 9'sd0)
              ? -32'sd242
              : -32'sd107)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd2)
              ? -32'sd74
              : 32'sd10))
          : (($signed({in_features[111], in_features[111:104]}) <= 9'sd7)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd28)
              ? 32'sd28
              : -32'sd23)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd178
              : -32'sd9)))
        : (($signed({in_features[143], in_features[143:136]}) <= 9'sd31)
          ? (($signed({in_features[119], in_features[119:112]}) <= 9'sd0)
            ? (($signed({in_features[71], in_features[71:64]}) <= 9'sd1)
              ? 32'sd131
              : 32'sd18)
            : (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
              ? -32'sd18
              : -32'sd259))
          : (($signed({in_features[39], in_features[39:32]}) <= 9'sd2)
            ? (($signed({in_features[143], in_features[143:136]}) <= 9'sd33)
              ? -32'sd27
              : -32'sd107)
            : (($signed({in_features[87], in_features[87:80]}) <= 9'sd0)
              ? 32'sd18
              : -32'sd35))));
    fill_leaf[28] <= (($signed({in_features[47], in_features[47:40]}) <= 9'sd48)
        ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd20)
          ? (($signed({in_features[95], in_features[95:88]}) <= 9'sd2)
            ? (($signed({in_features[95], in_features[95:88]}) <= 9'sd0)
              ? -32'sd7
              : 32'sd95)
            : (($signed({in_features[87], in_features[87:80]}) <= 9'sd15)
              ? -32'sd77
              : 32'sd209))
          : (($signed({in_features[71], in_features[71:64]}) <= 9'sd20)
            ? (($signed({in_features[23], in_features[23:16]}) <= 9'sd13)
              ? -32'sd66
              : 32'sd510)
            : (($signed({in_features[55], in_features[55:48]}) <= 9'sd42)
              ? 32'sd55
              : -32'sd70)))
        : (($signed({in_features[151], in_features[151:144]}) <= 9'sd30)
          ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd4)
            ? (($signed({in_features[71], in_features[71:64]}) <= 9'sd23)
              ? 32'sd177
              : -32'sd148)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd301
              : -32'sd102))
          : (($signed({in_features[63], in_features[63:56]}) <= -9'sd61)
            ? (($signed({in_features[71], in_features[71:64]}) <= 9'sd13)
              ? 32'sd447
              : -32'sd52)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd17)
              ? -32'sd149
              : -32'sd38))));
    fill_leaf[29] <= (($signed({in_features[159], in_features[159:152]}) <= 9'sd34)
        ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
          ? (($signed({in_features[71], in_features[71:64]}) <= 9'sd0)
            ? (($signed({in_features[111], in_features[111:104]}) <= 9'sd0)
              ? 32'sd76
              : 32'sd400)
            : (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
              ? 32'sd422
              : 32'sd0))
          : (($signed({in_features[23], in_features[23:16]}) <= 9'sd8)
            ? (($signed({in_features[63], in_features[63:56]}) <= 9'sd0)
              ? -32'sd28
              : 32'sd14)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd340
              : -32'sd78)))
        : (($signed({in_features[31], in_features[31:24]}) <= 9'sd3)
          ? (($signed({in_features[103], in_features[103:96]}) <= 9'sd0)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd239
              : -32'sd95)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd3)
              ? -32'sd886
              : -32'sd217))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[63], in_features[63:56]}) <= -9'sd24)
              ? -32'sd373
              : -32'sd57)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd5)
              ? -32'sd50
              : 32'sd38))));
    fill_leaf[30] <= (($signed({in_features[39], in_features[39:32]}) <= 9'sd2)
        ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd28)
          ? (($signed({in_features[151], in_features[151:144]}) <= 9'sd32)
            ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd3)
              ? 32'sd73
              : -32'sd51)
            : (($signed({in_features[151], in_features[151:144]}) <= 9'sd34)
              ? -32'sd70
              : -32'sd262))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd30)
              ? -32'sd20
              : -32'sd92)
            : (($signed({in_features[63], in_features[63:56]}) <= 9'sd0)
              ? -32'sd32
              : 32'sd3)))
        : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
          ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd4)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? 32'sd152
              : -32'sd2)
            : (($signed({in_features[15], in_features[15:8]}) <= 9'sd10)
              ? -32'sd51
              : 32'sd36))
          : (($signed({in_features[111], in_features[111:104]}) <= 9'sd0)
            ? (($signed({in_features[151], in_features[151:144]}) <= 9'sd21)
              ? -32'sd97
              : 32'sd3)
            : (($signed({in_features[95], in_features[95:88]}) <= 9'sd7)
              ? -32'sd50
              : 32'sd38))));
    fill_leaf[31] <= (($signed({in_features[71], in_features[71:64]}) <= 9'sd31)
        ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd22)
          ? (($signed({in_features[103], in_features[103:96]}) <= 9'sd79)
            ? (($signed({in_features[111], in_features[111:104]}) <= 9'sd12)
              ? -32'sd6
              : 32'sd109)
            : (($signed({in_features[143], in_features[143:136]}) <= 9'sd19)
              ? 32'sd296
              : -32'sd124))
          : (($signed({in_features[55], in_features[55:48]}) <= 9'sd15)
            ? (($signed({in_features[87], in_features[87:80]}) <= 9'sd41)
              ? -32'sd99
              : 32'sd438)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd22)
              ? 32'sd309
              : 32'sd50)))
        : (($signed({in_features[23], in_features[23:16]}) <= 9'sd43)
          ? (($signed({in_features[63], in_features[63:56]}) <= 9'sd56)
            ? (($signed({in_features[55], in_features[55:48]}) <= 9'sd47)
              ? 32'sd11
              : -32'sd55)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd139
              : -32'sd12))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[151], in_features[151:144]}) <= 9'sd30)
              ? -32'sd469
              : -32'sd114)
            : (($signed({in_features[151], in_features[151:144]}) <= 9'sd29)
              ? -32'sd162
              : -32'sd65))));
    mark_leaf[0] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
        ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd474
              : 32'sd2640)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd471
              : -32'sd255))
          : (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd30)
              ? -32'sd471
              : -32'sd610)
            : (($signed({in_features[151], in_features[151:144]}) <= 9'sd33)
              ? -32'sd3537
              : -32'sd585)))
        : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
          ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd2580
              : 32'sd1189)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd946
              : -32'sd469))
          : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
            ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
              ? 32'sd2719
              : 32'sd2532)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd2312
              : 32'sd552))));
    mark_leaf[1] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
        ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd379
              : 32'sd2112)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd377
              : -32'sd204))
          : (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd30)
              ? -32'sd377
              : -32'sd488)
            : (($signed({in_features[151], in_features[151:144]}) <= 9'sd33)
              ? -32'sd2830
              : -32'sd468)))
        : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
          ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd2247
              : 32'sd891)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd494
              : 32'sd680))
          : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd2186
              : 32'sd2023)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd1849
              : 32'sd441))));
    mark_leaf[2] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
        ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd303
              : 32'sd1690)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd301
              : -32'sd163))
          : (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd30)
              ? -32'sd301
              : -32'sd390)
            : (($signed({in_features[151], in_features[151:144]}) <= 9'sd35)
              ? -32'sd1850
              : -32'sd300)))
        : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
              ? 32'sd1735
              : 32'sd268)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
              ? 32'sd1867
              : -32'sd772))
          : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd463
              : -32'sd563)
            : (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
              ? 32'sd1752
              : 32'sd1610))));
    mark_leaf[3] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
        ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd243
              : 32'sd1352)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd241
              : -32'sd130))
          : (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd30)
              ? -32'sd241
              : -32'sd312)
            : (($signed({in_features[151], in_features[151:144]}) <= 9'sd33)
              ? -32'sd1894
              : -32'sd290)))
        : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
          ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd1562
              : 32'sd569)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd471
              : 32'sd461))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd30)
              ? 32'sd1565
              : 32'sd1403)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
              ? 32'sd1256
              : 32'sd341))));
    mark_leaf[4] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
        ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd194
              : 32'sd1081)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd193
              : -32'sd104))
          : (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd30)
              ? -32'sd193
              : -32'sd250)
            : (($signed({in_features[63], in_features[63:56]}) <= -9'sd42)
              ? -32'sd1642
              : -32'sd211)))
        : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? 32'sd210
              : 32'sd1236)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
              ? 32'sd1330
              : -32'sd710))
          : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd329
              : -32'sd550)
            : (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
              ? 32'sd1130
              : 32'sd1018))));
    mark_leaf[5] <= (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
        ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd155
              : 32'sd865)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd154
              : -32'sd83))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd947
              : 32'sd1331)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd961
              : -32'sd196)))
        : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
          ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd159
              : 32'sd383)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd155
              : -32'sd361))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd1084
              : 32'sd825)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd596
              : 32'sd804))));
    mark_leaf[6] <= (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
        ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd124
              : 32'sd692)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd123
              : -32'sd67))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd758
              : 32'sd1065)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd769
              : -32'sd156)))
        : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd128
              : -32'sd422)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd122
              : 32'sd337))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd868
              : 32'sd660)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd477
              : 32'sd643))));
    mark_leaf[7] <= (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
        ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd99
              : 32'sd554)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd99
              : -32'sd53))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? 32'sd795
              : 32'sd537)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd615
              : -32'sd125)))
        : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
          ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd193
              : 32'sd155)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd99
              : -32'sd280))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd694
              : 32'sd528)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
              ? 32'sd439
              : 32'sd71))));
    mark_leaf[8] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
        ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd80
              : 32'sd443)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd79
              : -32'sd43))
          : (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd94
              : -32'sd79)
            : (($signed({in_features[151], in_features[151:144]}) <= 9'sd35)
              ? -32'sd1030
              : -32'sd46)))
        : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
              ? 32'sd470
              : -32'sd120)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
              ? 32'sd718
              : -32'sd895))
          : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd193
              : -32'sd368)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd0)
              ? 32'sd742
              : 32'sd388))));
    mark_leaf[9] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
        ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd64
              : 32'sd354)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd63
              : -32'sd34))
          : (($signed({in_features[39], in_features[39:32]}) <= 9'sd20)
            ? (($signed({in_features[71], in_features[71:64]}) <= 9'sd0)
              ? -32'sd47
              : -32'sd68)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd729
              : -32'sd87)))
        : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? -32'sd78
              : 32'sd463)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? 32'sd769
              : 32'sd169))
          : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd154
              : -32'sd294)
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd0)
              ? 32'sd594
              : 32'sd310))));
    mark_leaf[10] <= (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
        ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd49)
              ? -32'sd48
              : -32'sd219)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? 32'sd442
              : 32'sd246))
          : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd141
              : -32'sd181)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd141
              : 32'sd723)))
        : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd49
              : -32'sd314)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd58
              : 32'sd245))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd487
              : 32'sd258)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd128
              : 32'sd266))));
    mark_leaf[11] <= (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
        ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd41
              : 32'sd195)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? 32'sd473
              : 32'sd197))
          : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd113
              : -32'sd145)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd113
              : 32'sd578)))
        : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd39
              : -32'sd251)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd46
              : 32'sd196))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd389
              : 32'sd206)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd102
              : 32'sd212))));
    mark_leaf[12] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
        ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd33
              : 32'sd156)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd86
              : 32'sd30))
          : (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd37)
              ? -32'sd33
              : -32'sd79)
            : (($signed({in_features[63], in_features[63:56]}) <= -9'sd50)
              ? -32'sd1426
              : -32'sd46)))
        : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? -32'sd90
              : 32'sd244)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
              ? 32'sd409
              : -32'sd898))
          : (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd451
              : -32'sd85)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? -32'sd180
              : 32'sd167))));
    mark_leaf[13] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
        ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd26
              : 32'sd125)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd69
              : 32'sd24))
          : (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd37
              : -32'sd24)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd175
              : 32'sd1409)))
        : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
              ? 32'sd191
              : -32'sd121)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? 32'sd475
              : 32'sd12))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
              ? 32'sd361
              : -32'sd19)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? -32'sd243
              : 32'sd287))));
    mark_leaf[14] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
        ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd21
              : 32'sd100)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd55
              : 32'sd20))
          : (($signed({in_features[159], in_features[159:152]}) <= 9'sd38)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd33
              : -32'sd19)
            : (($signed({in_features[55], in_features[55:48]}) <= 9'sd22)
              ? 32'sd242
              : -32'sd2289)))
        : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
          ? (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd38
              : 32'sd270)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd158
              : -32'sd785))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
              ? 32'sd288
              : -32'sd15)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? -32'sd194
              : 32'sd230))));
    mark_leaf[15] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
        ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
              ? 32'sd59
              : -32'sd148)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd44
              : 32'sd16))
          : (($signed({in_features[39], in_features[39:32]}) <= 9'sd20)
            ? (($signed({in_features[71], in_features[71:64]}) <= 9'sd0)
              ? -32'sd1
              : -32'sd18)
            : (($signed({in_features[47], in_features[47:40]}) <= 9'sd7)
              ? -32'sd406
              : 32'sd2)))
        : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
          ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
            ? (($signed({in_features[71], in_features[71:64]}) <= 9'sd0)
              ? 32'sd62
              : 32'sd263)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd83
              : -32'sd89))
          : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd126
              : -32'sd628)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? -32'sd81
              : 32'sd228))));
    mark_leaf[16] <= (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
        ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd26
              : 32'sd70)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? 32'sd251
              : 32'sd12))
          : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? -32'sd1
              : 32'sd60)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd372
              : 32'sd17)))
        : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd12
              : -32'sd178)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd16
              : 32'sd133))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd5)
              ? 32'sd118
              : 32'sd262)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd73
              : 32'sd49))));
    mark_leaf[17] <= (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
        ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
            ? (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
              ? 32'sd39
              : -32'sd125)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? 32'sd201
              : 32'sd10))
          : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd16
              : 32'sd29)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? -32'sd227
              : 32'sd228)))
        : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd9
              : -32'sd142)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd13
              : 32'sd107))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd214
              : 32'sd82)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd59
              : 32'sd39))));
    mark_leaf[18] <= (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
        ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd118)
              ? -32'sd25
              : -32'sd281)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? 32'sd113
              : 32'sd8))
          : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd3)
              ? -32'sd5
              : 32'sd34)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? 32'sd64
              : -32'sd273)))
        : (($signed({in_features[7], in_features[7:0]}) <= 9'sd5)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd7
              : -32'sd93)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd51
              : -32'sd16))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[39], in_features[39:32]}) <= 9'sd6)
              ? 32'sd181
              : -32'sd143)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd45
              : 32'sd30))));
    mark_leaf[19] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
        ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
          ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd15
              : -32'sd49)
            : (($signed({in_features[23], in_features[23:16]}) <= 9'sd23)
              ? -32'sd72
              : -32'sd3091))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd37)
              ? -32'sd6
              : -32'sd186)
            : (($signed({in_features[127], in_features[127:120]}) <= 9'sd30)
              ? 32'sd1
              : 32'sd97)))
        : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? -32'sd113
              : 32'sd106)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? 32'sd281
              : -32'sd55))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? 32'sd96
              : -32'sd51)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? -32'sd167
              : 32'sd178))));
    mark_leaf[20] <= (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
        ? (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? 32'sd17
              : 32'sd95)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? -32'sd6
              : 32'sd35))
          : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd40
              : -32'sd328)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd100
              : 32'sd93)))
        : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd5
              : -32'sd97)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd8
              : 32'sd78))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
              ? 32'sd116
              : -32'sd78)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
              ? -32'sd32
              : 32'sd213))));
    mark_leaf[21] <= (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
        ? (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? 32'sd71
              : -32'sd18)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? -32'sd5
              : 32'sd28))
          : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd32
              : -32'sd263)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd80
              : 32'sd74)))
        : (($signed({in_features[7], in_features[7:0]}) <= 9'sd5)
          ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd4
              : -32'sd62)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd37
              : -32'sd10))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[39], in_features[39:32]}) <= 9'sd6)
              ? 32'sd109
              : -32'sd109)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
              ? -32'sd20
              : 32'sd110))));
    mark_leaf[22] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
        ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
          ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd10
              : -32'sd43)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd17)
              ? 32'sd342
              : -32'sd1925))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd30)
              ? -32'sd4
              : -32'sd146)
            : (($signed({in_features[127], in_features[127:120]}) <= 9'sd30)
              ? 32'sd4
              : 32'sd81)))
        : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
          ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd24
              : 32'sd131)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd62
              : -32'sd89))
          : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd41
              : -32'sd444)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? -32'sd38
              : 32'sd156))));
    mark_leaf[23] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
        ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
          ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd8
              : -32'sd35)
            : (($signed({in_features[23], in_features[23:16]}) <= 9'sd23)
              ? 32'sd1
              : -32'sd2107))
          : (($signed({in_features[151], in_features[151:144]}) <= 9'sd36)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd38)
              ? -32'sd1
              : -32'sd1002)
            : (($signed({in_features[63], in_features[63:56]}) <= -9'sd42)
              ? 32'sd494
              : 32'sd33)))
        : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
          ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd19
              : 32'sd105)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd49
              : -32'sd71))
          : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? -32'sd305
              : 32'sd45)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? -32'sd30
              : 32'sd125))));
    mark_leaf[24] <= (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
        ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd39
              : 32'sd10)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? 32'sd112
              : -32'sd19))
          : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? 32'sd6
              : -32'sd106)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? -32'sd32
              : 32'sd349)))
        : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? -32'sd3
              : -32'sd72)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd105
              : 32'sd17))
          : (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd35
              : 32'sd4)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd178
              : -32'sd99))));
    mark_leaf[25] <= (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
        ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd30)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
              ? -32'sd2
              : 32'sd163)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? 32'sd26
              : -32'sd4))
          : (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd139
              : 32'sd58)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd25
              : -32'sd7)))
        : (($signed({in_features[127], in_features[127:120]}) <= 9'sd30)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd38)
              ? -32'sd2
              : -32'sd273)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd169
              : 32'sd1))
          : (($signed({in_features[159], in_features[159:152]}) <= 9'sd31)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd29)
              ? 32'sd106
              : -32'sd492)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd2114
              : 32'sd63))));
    mark_leaf[26] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
        ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd38)
          ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd30)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
              ? -32'sd2
              : -32'sd53)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
              ? 32'sd84
              : -32'sd533))
          : (($signed({in_features[31], in_features[31:24]}) <= 9'sd14)
            ? -32'sd2065
            : (($signed({in_features[71], in_features[71:64]}) <= 9'sd19)
              ? 32'sd328
              : 32'sd59)))
        : (($signed({in_features[39], in_features[39:32]}) <= 9'sd26)
          ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd35
              : -32'sd6)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd10
              : 32'sd9))
          : (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? 32'sd39
              : -32'sd106)
            : 32'sd2014)));
    mark_leaf[27] <= (($signed({in_features[151], in_features[151:144]}) <= 9'sd36)
        ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
          ? (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd34)
              ? 32'sd1
              : 32'sd49)
            : (($signed({in_features[127], in_features[127:120]}) <= 9'sd30)
              ? -32'sd2
              : -32'sd248))
          : (($signed({in_features[23], in_features[23:16]}) <= 9'sd27)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd223
              : 32'sd373)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd1878
              : 32'sd1669)))
        : (($signed({in_features[55], in_features[55:48]}) <= 9'sd21)
          ? (($signed({in_features[63], in_features[63:56]}) <= -9'sd42)
            ? (($signed({in_features[63], in_features[63:56]}) <= -9'sd46)
              ? 32'sd506
              : 32'sd277)
            : (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
              ? -32'sd2
              : 32'sd80))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[23], in_features[23:16]}) <= 9'sd22)
              ? -32'sd700
              : -32'sd205)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd28)
              ? 32'sd69
              : 32'sd240))));
    mark_leaf[28] <= (($signed({in_features[159], in_features[159:152]}) <= 9'sd30)
        ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd32)
          ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
            ? (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? 32'sd42
              : -32'sd5)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd5)
              ? 32'sd0
              : -32'sd15))
          : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? 32'sd58
              : 32'sd3)
            : (($signed({in_features[159], in_features[159:152]}) <= 9'sd29)
              ? 32'sd185
              : -32'sd411)))
        : (($signed({in_features[127], in_features[127:120]}) <= 9'sd30)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
            ? (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
              ? 32'sd11
              : -32'sd1)
            : (($signed({in_features[47], in_features[47:40]}) <= 9'sd0)
              ? -32'sd57
              : -32'sd4))
          : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? 32'sd57
              : -32'sd20)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd1478
              : 32'sd208))));
    mark_leaf[29] <= (($signed({in_features[151], in_features[151:144]}) <= 9'sd36)
        ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
          ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd8
              : 32'sd1)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
              ? 32'sd8
              : -32'sd56))
          : (($signed({in_features[23], in_features[23:16]}) <= 9'sd28)
            ? (($signed({in_features[63], in_features[63:56]}) <= -9'sd42)
              ? -32'sd1158
              : 32'sd133)
            : (($signed({in_features[151], in_features[151:144]}) <= 9'sd35)
              ? -32'sd1693
              : 32'sd824)))
        : (($signed({in_features[55], in_features[55:48]}) <= 9'sd21)
          ? (($signed({in_features[63], in_features[63:56]}) <= -9'sd42)
            ? (($signed({in_features[63], in_features[63:56]}) <= -9'sd50)
              ? 32'sd440
              : 32'sd268)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
              ? -32'sd4
              : 32'sd69))
          : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
            ? (($signed({in_features[143], in_features[143:136]}) <= 9'sd36)
              ? -32'sd278
              : -32'sd678)
            : (($signed({in_features[23], in_features[23:16]}) <= 9'sd22)
              ? 32'sd60
              : 32'sd217))));
    mark_leaf[30] <= (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
        ? (($signed({in_features[143], in_features[143:136]}) <= 9'sd14)
          ? (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd30)
              ? -32'sd7
              : 32'sd46)
            : (($signed({in_features[127], in_features[127:120]}) <= 9'sd30)
              ? -32'sd2
              : -32'sd674))
          : (($signed({in_features[127], in_features[127:120]}) <= 9'sd30)
            ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd38)
              ? -32'sd1
              : -32'sd239)
            : (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
              ? 32'sd49
              : 32'sd210)))
        : (($signed({in_features[39], in_features[39:32]}) <= 9'sd25)
          ? (($signed({in_features[39], in_features[39:32]}) <= 9'sd5)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd4)
              ? 32'sd7
              : -32'sd8)
            : (($signed({in_features[31], in_features[31:24]}) <= 9'sd2)
              ? -32'sd68
              : 32'sd6))
          : (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
            ? (($signed({in_features[7], in_features[7:0]}) <= 9'sd2)
              ? 32'sd29
              : -32'sd78)
            : 32'sd1646)));
    mark_leaf[31] <= (($signed({in_features[151], in_features[151:144]}) <= 9'sd36)
        ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd36)
          ? (($signed({in_features[159], in_features[159:152]}) <= 9'sd30)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd36)
              ? 32'sd2
              : 32'sd44)
            : (($signed({in_features[127], in_features[127:120]}) <= 9'sd56)
              ? -32'sd1
              : -32'sd90))
          : (($signed({in_features[23], in_features[23:16]}) <= 9'sd23)
            ? (($signed({in_features[71], in_features[71:64]}) <= 9'sd6)
              ? -32'sd99
              : 32'sd433)
            : (($signed({in_features[7], in_features[7:0]}) <= 9'sd1)
              ? -32'sd1397
              : 32'sd1324)))
        : (($signed({in_features[63], in_features[63:56]}) <= -9'sd42)
          ? (($signed({in_features[63], in_features[63:56]}) <= -9'sd46)
            ? (($signed({in_features[31], in_features[31:24]}) <= 9'sd13)
              ? 32'sd353
              : 32'sd243)
            : 32'sd188)
          : (($signed({in_features[55], in_features[55:48]}) <= 9'sd21)
            ? (($signed({in_features[127], in_features[127:120]}) <= 9'sd41)
              ? 32'sd32
              : 32'sd294)
            : (($signed({in_features[79], in_features[79:72]}) <= 9'sd0)
              ? -32'sd406
              : 32'sd81))));
  end
  always_ff @(posedge clk) fill_sum <= 32'sd3388 + fill_leaf[0] + fill_leaf[1] + fill_leaf[2] + fill_leaf[3] + fill_leaf[4] + fill_leaf[5] + fill_leaf[6] + fill_leaf[7] + fill_leaf[8] + fill_leaf[9] + fill_leaf[10] + fill_leaf[11] + fill_leaf[12] + fill_leaf[13] + fill_leaf[14] + fill_leaf[15] + fill_leaf[16] + fill_leaf[17] + fill_leaf[18] + fill_leaf[19] + fill_leaf[20] + fill_leaf[21] + fill_leaf[22] + fill_leaf[23] + fill_leaf[24] + fill_leaf[25] + fill_leaf[26] + fill_leaf[27] + fill_leaf[28] + fill_leaf[29] + fill_leaf[30] + fill_leaf[31];
  function automatic logic signed [7:0] fill_requantize(input logic signed [31:0] value);
    logic [31:0] magnitude;
    logic [31:0] rounded;
    logic signed [32:0] signed_value;
    begin
      magnitude = value[31] ? 32'(-value) : 32'(value);
      rounded = (magnitude + 32'd128) >> 8;
      signed_value = value[31] ? -$signed({1'b0, rounded})
                               : $signed({1'b0, rounded});
      if (signed_value > 33'sd127) fill_requantize = 8'sd127;
      else if (signed_value < -33'sd128) fill_requantize = -8'sd128;
      else fill_requantize = signed_value[7:0];
    end
  endfunction
  always_ff @(posedge clk) fill_out <= fill_requantize(fill_sum);
  always_ff @(posedge clk) mark_sum <= 32'sd17985 + mark_leaf[0] + mark_leaf[1] + mark_leaf[2] + mark_leaf[3] + mark_leaf[4] + mark_leaf[5] + mark_leaf[6] + mark_leaf[7] + mark_leaf[8] + mark_leaf[9] + mark_leaf[10] + mark_leaf[11] + mark_leaf[12] + mark_leaf[13] + mark_leaf[14] + mark_leaf[15] + mark_leaf[16] + mark_leaf[17] + mark_leaf[18] + mark_leaf[19] + mark_leaf[20] + mark_leaf[21] + mark_leaf[22] + mark_leaf[23] + mark_leaf[24] + mark_leaf[25] + mark_leaf[26] + mark_leaf[27] + mark_leaf[28] + mark_leaf[29] + mark_leaf[30] + mark_leaf[31];
  function automatic logic signed [7:0] mark_requantize(input logic signed [31:0] value);
    logic [31:0] magnitude;
    logic [31:0] rounded;
    logic signed [32:0] signed_value;
    begin
      magnitude = value[31] ? 32'(-value) : 32'(value);
      rounded = (magnitude + 32'd128) >> 8;
      signed_value = value[31] ? -$signed({1'b0, rounded})
                               : $signed({1'b0, rounded});
      if (signed_value > 33'sd127) mark_requantize = 8'sd127;
      else if (signed_value < -33'sd128) mark_requantize = -8'sd128;
      else mark_requantize = signed_value[7:0];
    end
  endfunction
  always_ff @(posedge clk) mark_out <= mark_requantize(mark_sum);
  always_ff @(posedge clk) begin
    if (rst) valid_pipe <= '0;
    else valid_pipe <= {valid_pipe[1:0], in_valid};
    ts_pipe[0] <= in_timestamp;
    ts_pipe[1] <= ts_pipe[0];
    ts_pipe[2] <= ts_pipe[1];
  end
  assign out_valid = valid_pipe[2];
  assign out_timestamp = ts_pipe[2];
  assign fill_probability = fill_out;
  assign conditional_markout = mark_out;
endmodule

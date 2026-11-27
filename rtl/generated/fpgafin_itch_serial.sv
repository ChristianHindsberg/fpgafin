// Generated from fpgafin-int8-mlp-v1 artifact 66ef1eca0bee0f1b79f1d3f72ba0fa645317c5d1ae4c516b0aa4b47abcec51d2
// Provisional until full-corpus selection and physical synthesis.
// Unstalled protocol cycles: input accept to output valid 1258; minimum initiation interval 833.
module fpgafin_itch_serial (
    input logic clk, input logic rst,
    input logic in_valid, output logic in_ready,
    input logic [63:0] in_timestamp,
    input logic signed [159:0] in_features,
    output logic out_valid, input logic out_ready,
    output logic [63:0] out_timestamp,
    output logic signed [7:0] fill_probability,
    output logic signed [7:0] conditional_markout
);
  int8_two_head_mlp_3layer #(
    .INPUTS(20), .HIDDEN_1(16), .HIDDEN_2(8),
    .FILL_L0_WEIGHTS(2560'h000500fffdfd020202fffaff01010304fbffffff01fe000202000602ff030306fefffb01fd0100ff0501fefe03fd0204e6e00a0effde020405e3e506f009fe0800010100fe010001ff0102fe0000010000010100ff010000000200f9fc00000002fd010001000000ffffffffff01fc0101ff010200ff00fffe01fa00ff00fcff03fe010101ff0000ff00fd00ffffff01ff000201ffff000101fffffefdff00000f25bc02a30b7f185210f9e201d3d82c02010100000102ff000000fe00ff00000000ffff000000010000000000000001ff01000001000100000000ffff00ff01ff00000000000000ff0000fefefeff0205fd01ff03ffff00ffff010101020006fd00f607fb04030203ff01f9fe01020100000100010002ff000000fffeff00ff0000000101ffff01ffff0000fffffe0106fbf608eff9f80009fa0001f7fd0205),
    .FILL_L0_BIASES(1024'h00000000000000b5ffffffffffffffc300000000000000f8ffffffffffffffbc00000000000000ef000000000000008affffffffffffff5affffffffffffffabfffffffffffffebe000000000000001c0000000000000044000000000000008a0000000000000009000000000000002dffffffffffffff7dfffffffffffffe16),
    .FILL_L0_MULTIPLIER(32'sd310313604),
    .FILL_L0_SHIFT(31),
    .FILL_L1_WEIGHTS(1024'h171cd6dacdcffaf0eb2ae003a7e206e93ef5eeed07da05efd1dbca1123d5e510e6c3f0f95cd52cdc02d0e1ee33d303dad127e2d6acf1cce4f411d3e014f508ddd61f15050beefcea1fead5e612ef08fce117c2e181d4daf5f098f9d05207d5e6f1ebd5e17ce9a8daddf7d4dd09e79adb1b48fbd899fcd3dac91cec09d5d6ebed),
    .FILL_L1_BIASES(512'hffffffffffffff840000000000000112ffffffffffffff0cfffffffffffffe98fffffffffffffe99ffffffffffffff2c0000000000000091ffffffffffffffb8),
    .FILL_L1_MULTIPLIER(32'sd40403920),
    .FILL_L1_SHIFT(31),
    .FILL_L2_WEIGHTS(64'h05fde1300d811211),
    .FILL_L2_BIAS(64'h000000000000007a),
    .FILL_L2_MULTIPLIER(32'sd205323437),
    .FILL_L2_SHIFT(31),
    .MARK_L0_WEIGHTS(2560'h000002010000f9020101ff00000600040000010f0000fd000001ff00030400000000ff01000000fe00000100030100ff0000fbf80000fdfafefe05fffb0dff01000000010000010001000000fbfe0002000000020000010000ff0000fd0100fe00000003000000ffff010100fd010001000001ff0000ff010000ff00fc000001000000ff0000ff0000ff0000ff0100020000000100000101ff000000ff010100dfefeb08cea613e6f0e7163dd55281130205ff0000ff010000ff00fd03010101000000ff00ff00ff0000000000ff0000000000feff00010000000000ff010001e1ea00fefeff010001fe0007f5fefe0200fff80502fffc0500010000fc0700040001fe0217260107ff03ff00060a1c0400000002fefe000000000000ff01ff00fefb0001ff01000001ff00010000ff00fff9fe04fbe30afeff071491fcf7f107),
    .MARK_L0_BIASES(1024'h000000000000000700000000000000270000000000000103fffffffffffffe6cfffffffffffffffc000000000000007700000000000000ea0000000000000066ffffffffffffffa2fffffffffffffff900000000000000a200000000000000d4ffffffffffffff9afffffffffffffe300000000000000029ffffffffffffff31),
    .MARK_L0_MULTIPLIER(32'sd57055742),
    .MARK_L0_SHIFT(31),
    .MARK_L1_WEIGHTS(1024'h7ffdfef8f6f1fe384afc01fbfbfcfd0f0afcfdfff9f3ff0e00fafbfaf9f7fe021f030402faffff00d5fcfbfcf7f600fe00fdfefbf9fa02fff7f8fcfffdfafb0cfefafffffdfc03fafffbfdfffcfafa00fdfafcfafaf40122c7fbfafefafbfc0400fafbfefef8fffcfcfb0000f90002fd20fefffefbf5ff02fff901fdf6f4fdfe),
    .MARK_L1_BIASES(512'h0000000000000024fffffffffffffffafffffffffffffffffffffffffffffff9fffffffffffffff3ffffffffffffffedfffffffffffffffe000000000000003a),
    .MARK_L1_MULTIPLIER(32'sd408873434),
    .MARK_L1_SHIFT(31),
    .MARK_L2_WEIGHTS(64'h7f07fc3109000613),
    .MARK_L2_BIAS(64'h0000000000000094),
    .MARK_L2_MULTIPLIER(32'sd60742375),
    .MARK_L2_SHIFT(31)
  ) core (.*);
endmodule

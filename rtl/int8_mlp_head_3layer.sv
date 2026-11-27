// Three-affine-layer INT8 MLP head assembled from fpgafin-int8-layer-v1.
// Inputs are already quantized according to the exported head's input scale.
module int8_mlp_head_3layer #(
    parameter int INPUTS = 1,
    parameter int HIDDEN_1 = 1,
    parameter int HIDDEN_2 = 1,
    parameter logic signed [INPUTS*HIDDEN_1*8-1:0] L0_WEIGHTS = '0,
    parameter logic signed [HIDDEN_1*64-1:0] L0_BIASES = '0,
    parameter logic signed [31:0] L0_MULTIPLIER = 32'sd1,
    parameter int L0_SHIFT = 0,
    parameter logic signed [HIDDEN_1*HIDDEN_2*8-1:0] L1_WEIGHTS = '0,
    parameter logic signed [HIDDEN_2*64-1:0] L1_BIASES = '0,
    parameter logic signed [31:0] L1_MULTIPLIER = 32'sd1,
    parameter int L1_SHIFT = 0,
    parameter logic signed [HIDDEN_2*8-1:0] L2_WEIGHTS = '0,
    parameter logic signed [63:0] L2_BIAS = '0,
    parameter logic signed [31:0] L2_MULTIPLIER = 32'sd1,
    parameter int L2_SHIFT = 0
) (
    input  logic clk,
    input  logic rst,
    input  logic in_valid,
    output logic in_ready,
    input  logic [63:0] in_timestamp,
    input  logic signed [INPUTS*8-1:0] in_features,
    output logic out_valid,
    input  logic out_ready,
    output logic [63:0] out_timestamp,
    output logic signed [7:0] out_value
);
    logic l0_valid, l0_ready;
    logic [63:0] l0_timestamp;
    logic signed [HIDDEN_1*8-1:0] l0_features;
    logic l1_valid, l1_ready;
    logic [63:0] l1_timestamp;
    logic signed [HIDDEN_2*8-1:0] l1_features;

    int8_affine_layer #(
        .INPUTS(INPUTS), .OUTPUTS(HIDDEN_1),
        .WEIGHTS_PACKED(L0_WEIGHTS), .BIASES_PACKED(L0_BIASES),
        .REQUANT_MULTIPLIER(L0_MULTIPLIER), .REQUANT_SHIFT(L0_SHIFT),
        .RELU(1'b1)
    ) layer_0 (
        .clk, .rst, .in_valid, .in_ready, .in_timestamp, .in_features,
        .out_valid(l0_valid), .out_ready(l0_ready),
        .out_timestamp(l0_timestamp), .out_features(l0_features)
    );

    int8_affine_layer #(
        .INPUTS(HIDDEN_1), .OUTPUTS(HIDDEN_2),
        .WEIGHTS_PACKED(L1_WEIGHTS), .BIASES_PACKED(L1_BIASES),
        .REQUANT_MULTIPLIER(L1_MULTIPLIER), .REQUANT_SHIFT(L1_SHIFT),
        .RELU(1'b1)
    ) layer_1 (
        .clk, .rst, .in_valid(l0_valid), .in_ready(l0_ready),
        .in_timestamp(l0_timestamp), .in_features(l0_features),
        .out_valid(l1_valid), .out_ready(l1_ready),
        .out_timestamp(l1_timestamp), .out_features(l1_features)
    );

    int8_affine_layer #(
        .INPUTS(HIDDEN_2), .OUTPUTS(1),
        .WEIGHTS_PACKED(L2_WEIGHTS), .BIASES_PACKED(L2_BIAS),
        .REQUANT_MULTIPLIER(L2_MULTIPLIER), .REQUANT_SHIFT(L2_SHIFT),
        .RELU(1'b0)
    ) layer_2 (
        .clk, .rst, .in_valid(l1_valid), .in_ready(l1_ready),
        .in_timestamp(l1_timestamp), .in_features(l1_features),
        .out_valid, .out_ready, .out_timestamp, .out_features(out_value)
    );
endmodule

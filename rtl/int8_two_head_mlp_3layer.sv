// Atomic parallel composition of fill and markout INT8 MLP heads.
// Neither input nor output can be consumed by only one head.
module int8_two_head_mlp_3layer #(
    parameter int INPUTS = 1,
    parameter int HIDDEN_1 = 1,
    parameter int HIDDEN_2 = 1,
    parameter logic signed [INPUTS*HIDDEN_1*8-1:0] FILL_L0_WEIGHTS = '0,
    parameter logic signed [HIDDEN_1*64-1:0] FILL_L0_BIASES = '0,
    parameter logic signed [31:0] FILL_L0_MULTIPLIER = 32'sd1,
    parameter int FILL_L0_SHIFT = 0,
    parameter logic signed [HIDDEN_1*HIDDEN_2*8-1:0] FILL_L1_WEIGHTS = '0,
    parameter logic signed [HIDDEN_2*64-1:0] FILL_L1_BIASES = '0,
    parameter logic signed [31:0] FILL_L1_MULTIPLIER = 32'sd1,
    parameter int FILL_L1_SHIFT = 0,
    parameter logic signed [HIDDEN_2*8-1:0] FILL_L2_WEIGHTS = '0,
    parameter logic signed [63:0] FILL_L2_BIAS = '0,
    parameter logic signed [31:0] FILL_L2_MULTIPLIER = 32'sd1,
    parameter int FILL_L2_SHIFT = 0,
    parameter logic signed [INPUTS*HIDDEN_1*8-1:0] MARK_L0_WEIGHTS = '0,
    parameter logic signed [HIDDEN_1*64-1:0] MARK_L0_BIASES = '0,
    parameter logic signed [31:0] MARK_L0_MULTIPLIER = 32'sd1,
    parameter int MARK_L0_SHIFT = 0,
    parameter logic signed [HIDDEN_1*HIDDEN_2*8-1:0] MARK_L1_WEIGHTS = '0,
    parameter logic signed [HIDDEN_2*64-1:0] MARK_L1_BIASES = '0,
    parameter logic signed [31:0] MARK_L1_MULTIPLIER = 32'sd1,
    parameter int MARK_L1_SHIFT = 0,
    parameter logic signed [HIDDEN_2*8-1:0] MARK_L2_WEIGHTS = '0,
    parameter logic signed [63:0] MARK_L2_BIAS = '0,
    parameter logic signed [31:0] MARK_L2_MULTIPLIER = 32'sd1,
    parameter int MARK_L2_SHIFT = 0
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
    output logic signed [7:0] fill_probability,
    output logic signed [7:0] conditional_markout
);
    logic fill_in_ready, mark_in_ready;
    logic fill_out_valid, mark_out_valid;
    logic fill_out_ready, mark_out_ready;
    logic [63:0] fill_timestamp, mark_timestamp;
    logic accept_input;

    assign in_ready = fill_in_ready && mark_in_ready;
    assign accept_input = in_valid && in_ready;
    assign out_valid = fill_out_valid && mark_out_valid;
    assign fill_out_ready = out_ready && mark_out_valid;
    assign mark_out_ready = out_ready && fill_out_valid;
    assign out_timestamp = fill_timestamp;

    int8_mlp_head_3layer #(
        .INPUTS(INPUTS), .HIDDEN_1(HIDDEN_1), .HIDDEN_2(HIDDEN_2),
        .L0_WEIGHTS(FILL_L0_WEIGHTS), .L0_BIASES(FILL_L0_BIASES),
        .L0_MULTIPLIER(FILL_L0_MULTIPLIER), .L0_SHIFT(FILL_L0_SHIFT),
        .L1_WEIGHTS(FILL_L1_WEIGHTS), .L1_BIASES(FILL_L1_BIASES),
        .L1_MULTIPLIER(FILL_L1_MULTIPLIER), .L1_SHIFT(FILL_L1_SHIFT),
        .L2_WEIGHTS(FILL_L2_WEIGHTS), .L2_BIAS(FILL_L2_BIAS),
        .L2_MULTIPLIER(FILL_L2_MULTIPLIER), .L2_SHIFT(FILL_L2_SHIFT)
    ) fill_head (
        .clk, .rst, .in_valid(accept_input), .in_ready(fill_in_ready),
        .in_timestamp, .in_features, .out_valid(fill_out_valid),
        .out_ready(fill_out_ready), .out_timestamp(fill_timestamp),
        .out_value(fill_probability)
    );

    int8_mlp_head_3layer #(
        .INPUTS(INPUTS), .HIDDEN_1(HIDDEN_1), .HIDDEN_2(HIDDEN_2),
        .L0_WEIGHTS(MARK_L0_WEIGHTS), .L0_BIASES(MARK_L0_BIASES),
        .L0_MULTIPLIER(MARK_L0_MULTIPLIER), .L0_SHIFT(MARK_L0_SHIFT),
        .L1_WEIGHTS(MARK_L1_WEIGHTS), .L1_BIASES(MARK_L1_BIASES),
        .L1_MULTIPLIER(MARK_L1_MULTIPLIER), .L1_SHIFT(MARK_L1_SHIFT),
        .L2_WEIGHTS(MARK_L2_WEIGHTS), .L2_BIAS(MARK_L2_BIAS),
        .L2_MULTIPLIER(MARK_L2_MULTIPLIER), .L2_SHIFT(MARK_L2_SHIFT)
    ) markout_head (
        .clk, .rst, .in_valid(accept_input), .in_ready(mark_in_ready),
        .in_timestamp, .in_features, .out_valid(mark_out_valid),
        .out_ready(mark_out_ready), .out_timestamp(mark_timestamp),
        .out_value(conditional_markout)
    );

`ifndef SYNTHESIS
    always_ff @(posedge clk) begin
        if (!rst && fill_out_valid && mark_out_valid &&
                fill_timestamp != mark_timestamp)
            $fatal(1, "two-head timestamp mismatch");
    end
`endif
endmodule

// Sequential board-independent fpgafin-int8-layer-v1 affine/ReLU primitive.
//
// Packing follows the exporter: input/output zero occupy the least-significant
// slices and weights are row-major (input, then output).  Each bias and every
// ordered MAC saturates to signed 64 bits.  Requantization uses a positive
// signed-32 multiplier, a signed-96 product, and nearest/ties-away rounding.
module int8_affine_layer #(
    parameter int INPUTS = 1,
    parameter int OUTPUTS = 1,
    parameter logic signed [INPUTS*OUTPUTS*8-1:0] WEIGHTS_PACKED = '0,
    parameter logic signed [OUTPUTS*64-1:0] BIASES_PACKED = '0,
    parameter logic signed [31:0] REQUANT_MULTIPLIER = 32'sd1,
    parameter int REQUANT_SHIFT = 0,
    parameter bit RELU = 1'b0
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
    output logic signed [OUTPUTS*8-1:0] out_features
);
    localparam int INPUT_INDEX_W = INPUTS <= 1 ? 1 : $clog2(INPUTS);
    localparam int OUTPUT_INDEX_W = OUTPUTS <= 1 ? 1 : $clog2(OUTPUTS);
    localparam logic signed [63:0] ACC_MAX = 64'sh7fff_ffff_ffff_ffff;
    localparam logic signed [63:0] ACC_MIN = 64'sh8000_0000_0000_0000;
    // Zero-padded so the next-bias select is in range for every value the
    // index register can hold; Vivado rejects a static out-of-range select
    // even on the guarded last-output path.
    localparam int BIAS_SLOTS = (1 << OUTPUT_INDEX_W) + 1;
    localparam logic signed [BIAS_SLOTS*64-1:0] BIASES_PADDED =
        {{(BIAS_SLOTS - OUTPUTS)*64{1'b0}}, BIASES_PACKED};

    typedef enum logic [2:0] {
        IDLE = 3'd0, MAC = 3'd1, REQUANT = 3'd2,
        OUTPUT = 3'd3, REQUANT_MULTIPLY = 3'd4
    } state_t;
    state_t state;

    logic [INPUT_INDEX_W-1:0] input_index;
    logic [OUTPUT_INDEX_W-1:0] output_index;
    logic [63:0] timestamp_reg;
    logic signed [INPUTS*8-1:0] features_reg;
    logic signed [63:0] accumulator;
    logic signed [7:0] input_value;
    logic signed [7:0] weight_value;
    logic signed [15:0] product_value;
    logic signed [63:0] mac_result;
    logic [4:0] requant_bit_index;
    logic signed [95:0] requant_product;
    logic signed [95:0] requant_multiplicand;

    function automatic logic signed [63:0] saturating_add_product(
        input logic signed [63:0] accumulator_value,
        input logic signed [15:0] product
    );
        logic signed [64:0] sum_wide;
        logic signed [64:0] product_wide;
        logic signed [64:0] maximum_wide;
        logic signed [64:0] minimum_wide;
        begin
            product_wide = {{49{product[15]}}, product};
            maximum_wide = {1'b0, ACC_MAX};
            minimum_wide = {1'b1, ACC_MIN};
            sum_wide = {accumulator_value[63], accumulator_value} + product_wide;
            if (sum_wide > maximum_wide)
                saturating_add_product = ACC_MAX;
            else if (sum_wide < minimum_wide)
                saturating_add_product = ACC_MIN;
            else
                saturating_add_product = sum_wide[63:0];
        end
    endfunction

    function automatic logic signed [7:0] requantize(
        input logic signed [95:0] product
    );
        logic [95:0] magnitude;
        logic [95:0] rounded_magnitude;
        logic signed [95:0] rounded;
        begin
            magnitude = product[95] ? (~product + 96'd1) : product;
            if (REQUANT_SHIFT == 0)
                rounded_magnitude = magnitude;
            else
                rounded_magnitude =
                    (magnitude + (96'd1 << (REQUANT_SHIFT - 1))) >> REQUANT_SHIFT;
            rounded = product[95] ? -$signed(rounded_magnitude) :
                                      $signed(rounded_magnitude);

            if (RELU && rounded < 0)
                requantize = 8'sd0;
            else if (rounded > 96'sd127)
                requantize = 8'sd127;
            else if (rounded < -96'sd128)
                requantize = -8'sd128;
            else
                requantize = rounded[7:0];
        end
    endfunction

    always @* begin
        input_value = $signed(features_reg[input_index*8 +: 8]);
        weight_value = $signed(
            WEIGHTS_PACKED[(int'(input_index)*OUTPUTS
                            + int'(output_index))*8 +: 8]);
        product_value = input_value * weight_value;
        mac_result = saturating_add_product(accumulator, product_value);
    end

    assign out_valid = state == OUTPUT;
    // A consumed result may be replaced immediately by a newly accepted input.
    assign in_ready = state == IDLE || (state == OUTPUT && out_ready);

    always_ff @(posedge clk) begin
        if (rst) begin
            state <= IDLE;
            input_index <= '0;
            output_index <= '0;
            timestamp_reg <= '0;
            features_reg <= '0;
            accumulator <= '0;
            requant_bit_index <= '0;
            requant_product <= '0;
            requant_multiplicand <= '0;
            out_timestamp <= '0;
            out_features <= '0;
        end else begin
            case (state)
                IDLE: begin
                    if (in_valid) begin
                        timestamp_reg <= in_timestamp;
                        features_reg <= in_features;
                        input_index <= '0;
                        output_index <= '0;
                        accumulator <= BIASES_PACKED[0 +: 64];
                        state <= MAC;
                    end
                end
                MAC: begin
                    accumulator <= mac_result;
                    if (input_index == INPUT_INDEX_W'(INPUTS - 1)) begin
                        input_index <= '0;
                        requant_bit_index <= '0;
                        requant_product <= '0;
                        requant_multiplicand <= {{32{mac_result[63]}}, mac_result};
                        state <= REQUANT_MULTIPLY;
                    end else begin
                        input_index <= input_index + 1'b1;
                    end
                end
                REQUANT_MULTIPLY: begin
                    if (REQUANT_MULTIPLIER[requant_bit_index])
                        requant_product <= requant_product + requant_multiplicand;
                    requant_multiplicand <= requant_multiplicand <<< 1;
                    if (requant_bit_index == 5'd30)
                        state <= REQUANT;
                    else
                        requant_bit_index <= requant_bit_index + 1'b1;
                end
                REQUANT: begin
                    out_features[output_index*8 +: 8] <= requantize(requant_product);
                    if (output_index == OUTPUT_INDEX_W'(OUTPUTS - 1)) begin
                        out_timestamp <= timestamp_reg;
                        state <= OUTPUT;
                end else begin
                    output_index <= output_index + 1'b1;
                    accumulator <= BIASES_PADDED[
                            (int'(output_index) + 1)*64 +: 64];
                    state <= MAC;
                    end
                end
                OUTPUT: begin
                    if (out_ready) begin
                        if (in_valid) begin
                            timestamp_reg <= in_timestamp;
                            features_reg <= in_features;
                            input_index <= '0;
                            output_index <= '0;
                            accumulator <= BIASES_PACKED[0 +: 64];
                            state <= MAC;
                        end else begin
                            state <= IDLE;
                        end
                    end
                end
                default: state <= IDLE;
            endcase
        end
    end
endmodule

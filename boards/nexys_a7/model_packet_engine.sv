// Stop-and-wait UART packet engine for the provisional 50-input student.
// CRC-16/CCITT-FALSE covers version through final payload byte, low byte first.
// Request: A5 5A 01 type seq:u16 len:u16 payload crc:u16.
// Types: 01 echo (0..64 bytes), 02 infer (timestamp:u64 + 50 int8),
//        03 bundle identity (empty). Responses are 81/82/83 or E0 + error code.
// An oversized request is drained (declared payload + CRC) before E0/01 is sent.
module nexys_model_packet_engine (
    input wire clk,
    input wire rst,
    input wire [7:0] rx_data,
    input wire rx_valid,
    output reg [7:0] tx_data,
    output wire tx_valid,
    input wire tx_ready,
    output reg [15:0] dropped_bytes = 0
);
    localparam [3:0] SYNC0=0, SYNC1=1, HEADER=2, PAYLOAD=3,
                     CRC0=4, CRC1=5, MODEL_IN=6, MODEL_OUT=7, TX=8, DRAIN=9;
    localparam [255:0] BUNDLE_SHA =
        256'haef2042bd02d08710d800e19c63a68a99d0bee4e8a2ba85327f6e824429e3a18;
    reg [3:0] state = SYNC0;
    reg [7:0] payload [0:63];
    reg [2:0] header_index = 0;
    reg [5:0] payload_index = 0;
    reg [7:0] version = 0, request_type = 0;
    reg [15:0] packet_seq = 0, request_len = 0;
    reg [16:0] drain_remaining = 0;
    reg [15:0] receive_crc = 16'hffff;
    reg [7:0] crc_low = 0;
    reg [7:0] response_type = 0;
    reg [6:0] response_len = 0;
    reg [6:0] send_index = 0;
    reg [15:0] send_crc = 16'hffff;
    reg [31:0] inference_cycles = 0;

    function automatic [15:0] crc_byte(input [15:0] old_crc, input [7:0] value);
        reg [15:0] next_crc;
        integer bit_number;
        begin
            next_crc = old_crc ^ {value, 8'h00};
            for (bit_number = 0; bit_number < 8; bit_number = bit_number + 1)
                next_crc = next_crc[15] ? (next_crc << 1) ^ 16'h1021 : next_crc << 1;
            crc_byte = next_crc;
        end
    endfunction

    wire signed [399:0] model_features;
    wire [63:0] model_timestamp;
    genvar feature_index, time_index;
    generate
        for (feature_index = 0; feature_index < 50; feature_index = feature_index + 1) begin: feature_pack
            assign model_features[8*feature_index +: 8] = payload[8+feature_index];
        end
        for (time_index = 0; time_index < 8; time_index = time_index + 1) begin: time_pack
            assign model_timestamp[8*time_index +: 8] = payload[time_index];
        end
    endgenerate
    wire model_in_ready, model_out_valid;
    wire [63:0] model_out_timestamp;
    wire signed [7:0] fill_probability, conditional_markout;
    fpgafin_provisional_student student (
        .clk(clk), .rst(rst), .in_valid(state == MODEL_IN),
        .in_ready(model_in_ready), .in_timestamp(model_timestamp),
        .in_features(model_features), .out_valid(model_out_valid),
        .out_ready(state == MODEL_OUT), .out_timestamp(model_out_timestamp),
        .fill_probability(fill_probability),
        .conditional_markout(conditional_markout)
    );

    assign tx_valid = state == TX;
    always @* begin
        tx_data = 0;
        case (send_index)
            0: tx_data = 8'hA5;
            1: tx_data = 8'h5A;
            2: tx_data = 8'h01;
            3: tx_data = response_type;
            4: tx_data = packet_seq[7:0];
            5: tx_data = packet_seq[15:8];
            6: tx_data = {1'b0, response_len};
            7: tx_data = 0;
            default: begin
                if (send_index < 8 + response_len) tx_data = payload[send_index - 8];
                else if (send_index == 8 + response_len) tx_data = send_crc[7:0];
                else tx_data = send_crc[15:8];
            end
        endcase
    end

    integer i;
    always @(posedge clk) begin
        if (rst) begin
            state <= SYNC0;
            header_index <= 0;
            payload_index <= 0;
            receive_crc <= 16'hffff;
            send_crc <= 16'hffff;
            send_index <= 0;
            dropped_bytes <= 0;
            inference_cycles <= 0;
        end else begin
            if (rx_valid && (state == MODEL_IN || state == MODEL_OUT || state == TX)) begin
                if (dropped_bytes != 16'hffff) dropped_bytes <= dropped_bytes + 1'b1;
            end
            case (state)
                SYNC0: if (rx_valid && rx_data == 8'hA5) state <= SYNC1;
                SYNC1: if (rx_valid) begin
                    if (rx_data == 8'h5A) begin
                        state <= HEADER;
                        header_index <= 0;
                        receive_crc <= 16'hffff;
                    end else if (rx_data != 8'hA5) state <= SYNC0;
                end
                HEADER: if (rx_valid) begin
                    receive_crc <= crc_byte(receive_crc, rx_data);
                    case (header_index)
                        0: version <= rx_data;
                        1: request_type <= rx_data;
                        2: packet_seq[7:0] <= rx_data;
                        3: packet_seq[15:8] <= rx_data;
                        4: request_len[7:0] <= rx_data;
                        5: begin
                            request_len[15:8] <= rx_data;
                            payload_index <= 0;
                            if ({rx_data, request_len[7:0]} > 64) begin
                                response_type <= 8'hE0;
                                response_len <= 1;
                                payload[0] <= 8'h01; // length error
                                send_index <= 0;
                                send_crc <= 16'hffff;
                                drain_remaining <= {1'b0, rx_data, request_len[7:0]} + 17'd2;
                                state <= DRAIN;
                            end else if ({rx_data, request_len[7:0]} == 0) state <= CRC0;
                            else state <= PAYLOAD;
                        end
                    endcase
                    header_index <= header_index + 1'b1;
                end
                PAYLOAD: if (rx_valid) begin
                    payload[payload_index] <= rx_data;
                    receive_crc <= crc_byte(receive_crc, rx_data);
                    if ({10'b0, payload_index} + 16'd1 == request_len) state <= CRC0;
                    payload_index <= payload_index + 1'b1;
                end
                DRAIN: if (rx_valid) begin
                    if (drain_remaining == 1) state <= TX;
                    drain_remaining <= drain_remaining - 1'b1;
                end
                CRC0: if (rx_valid) begin
                    crc_low <= rx_data;
                    state <= CRC1;
                end
                CRC1: if (rx_valid) begin
                    send_index <= 0;
                    send_crc <= 16'hffff;
                    if ({rx_data, crc_low} != receive_crc) begin
                        response_type <= 8'hE0;
                        response_len <= 1;
                        payload[0] <= 8'h02; // CRC error
                        state <= TX;
                    end else if (version != 1) begin
                        response_type <= 8'hE0;
                        response_len <= 1;
                        payload[0] <= 8'h03; // version error
                        state <= TX;
                    end else if (request_type == 8'h01) begin
                        response_type <= 8'h81;
                        response_len <= request_len[6:0];
                        state <= TX;
                    end else if (request_type == 8'h02 && request_len == 58) begin
                        state <= MODEL_IN;
                    end else if (request_type == 8'h03 && request_len == 0) begin
                        for (i = 0; i < 32; i = i + 1)
                            payload[i] <= BUNDLE_SHA[255 - 8*i -: 8];
                        response_type <= 8'h83;
                        response_len <= 32;
                        state <= TX;
                    end else begin
                        response_type <= 8'hE0;
                        response_len <= 1;
                        payload[0] <= 8'h04; // type/shape error
                        state <= TX;
                    end
                end
                MODEL_IN: if (model_in_ready) begin
                    inference_cycles <= 0;
                    state <= MODEL_OUT;
                end
                MODEL_OUT: begin
                    inference_cycles <= inference_cycles + 1'b1;
                    if (model_out_valid) begin
                        for (i = 0; i < 8; i = i + 1)
                            payload[i] <= model_out_timestamp[8*i +: 8];
                        payload[8] <= fill_probability;
                        payload[9] <= conditional_markout;
                        payload[10] <= inference_cycles[7:0];
                        payload[11] <= inference_cycles[15:8];
                        payload[12] <= inference_cycles[23:16];
                        payload[13] <= inference_cycles[31:24];
                        response_type <= 8'h82;
                        response_len <= 14;
                        send_index <= 0;
                        send_crc <= 16'hffff;
                        state <= TX;
                    end
                end
                TX: if (tx_ready) begin
                    if (send_index >= 2 && send_index < 8 + response_len)
                        send_crc <= crc_byte(send_crc, tx_data);
                    if (send_index == 9 + response_len) state <= SYNC0;
                    else send_index <= send_index + 1'b1;
                end
                default: state <= SYNC0;
            endcase
        end
    end
endmodule

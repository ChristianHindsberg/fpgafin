module nexys_uart_tx #(
    parameter integer CLOCKS_PER_BIT = 868
) (
    input wire clk,
    input wire rst,
    input wire [7:0] data,
    input wire valid,
    output wire ready,
    output reg serial_out = 1'b1
);
    localparam integer COUNT_BITS = $clog2(CLOCKS_PER_BIT + 1);
    localparam [COUNT_BITS-1:0] BIT_PERIOD = COUNT_BITS'(CLOCKS_PER_BIT - 1);
    localparam [1:0] IDLE = 0, START = 1, DATA = 2, STOP = 3;
    reg [1:0] state = IDLE;
    reg [COUNT_BITS-1:0] count = 0;
    reg [2:0] bit_index = 0;
    reg [7:0] shift = 0;
    assign ready = state == IDLE && !rst;

    always @(posedge clk) begin
        if (rst) begin
            state <= IDLE;
            serial_out <= 1;
            count <= 0;
            bit_index <= 0;
        end else case (state)
            IDLE: if (valid) begin
                shift <= data;
                bit_index <= 0;
                serial_out <= 0;
                count <= BIT_PERIOD;
                state <= START;
            end
            START: if (count == 0) begin
                serial_out <= shift[0];
                count <= BIT_PERIOD;
                state <= DATA;
            end else count <= count - 1'b1;
            DATA: if (count == 0) begin
                if (bit_index == 7) begin
                    serial_out <= 1;
                    state <= STOP;
                end else begin
                    bit_index <= bit_index + 1'b1;
                    serial_out <= shift[bit_index + 1'b1];
                end
                count <= BIT_PERIOD;
            end else count <= count - 1'b1;
            STOP: if (count == 0) state <= IDLE;
            else count <= count - 1'b1;
        endcase
    end
endmodule

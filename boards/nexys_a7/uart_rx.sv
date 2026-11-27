module nexys_uart_rx #(
    parameter integer CLOCKS_PER_BIT = 868
) (
    input wire clk,
    input wire rst,
    input wire serial_in,
    output reg [7:0] data,
    output reg valid
);
    localparam integer COUNT_BITS = $clog2(CLOCKS_PER_BIT + 1);
    localparam [COUNT_BITS-1:0] BIT_PERIOD = COUNT_BITS'(CLOCKS_PER_BIT - 1);
    localparam [COUNT_BITS-1:0] HALF_PERIOD = COUNT_BITS'((CLOCKS_PER_BIT / 2) - 1);
    localparam [1:0] IDLE = 0, START = 1, DATA = 2, STOP = 3;
    (* ASYNC_REG = "TRUE" *) reg [1:0] synced = 2'b11;
    reg [1:0] state = IDLE;
    reg [COUNT_BITS-1:0] count = 0;
    reg [2:0] bit_index = 0;
    reg [7:0] shift = 0;

    always @(posedge clk) begin
        synced <= {synced[0], serial_in};
        valid <= 0;
        if (rst) begin
            state <= IDLE;
            count <= 0;
            bit_index <= 0;
        end else case (state)
            IDLE: if (!synced[1]) begin
                count <= HALF_PERIOD;
                state <= START;
            end
            START: if (count == 0) begin
                if (!synced[1]) begin
                    count <= BIT_PERIOD;
                    bit_index <= 0;
                    state <= DATA;
                end else state <= IDLE;
            end else count <= count - 1'b1;
            DATA: if (count == 0) begin
                shift[bit_index] <= synced[1];
                count <= BIT_PERIOD;
                if (bit_index == 7) state <= STOP;
                else bit_index <= bit_index + 1'b1;
            end else count <= count - 1'b1;
            STOP: if (count == 0) begin
                if (synced[1]) begin
                    data <= shift;
                    valid <= 1;
                end
                state <= IDLE;
            end else count <= count - 1'b1;
        endcase
    end
endmodule

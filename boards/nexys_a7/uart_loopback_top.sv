// UART proof, 115200 baud at the board's 100 MHz clock.
// LED[0] blinks; LED[1] latches on receive-FIFO overflow until reset.
module fpgafin_nexys_uart_loopback_top #(
    parameter integer CLOCKS_PER_BIT = 868
) (
    input wire CLK100MHZ,
    input wire CPU_RESETN,
    input wire UART_TXD_IN,
    output wire UART_RXD_OUT,
    output wire [1:0] LED
);
    (* ASYNC_REG = "TRUE" *) reg [1:0] reset_sync = 2'b00;
    always @(posedge CLK100MHZ or negedge CPU_RESETN) begin
        if (!CPU_RESETN) reset_sync <= 0;
        else reset_sync <= {reset_sync[0], 1'b1};
    end
    wire rst = !reset_sync[1];

    wire [7:0] rx_data;
    wire rx_valid;
    wire tx_ready;
    reg [7:0] queue [0:15];
    reg [3:0] write_ptr = 0;
    reg [3:0] read_ptr = 0;
    reg [4:0] used = 0;
    reg overflow = 0;
    reg [25:0] heartbeat = 0;
    wire tx_valid = used != 0;
    wire pop = tx_valid && tx_ready;
    wire push = rx_valid && (used != 16 || pop);

    nexys_uart_rx #(.CLOCKS_PER_BIT(CLOCKS_PER_BIT)) rx (
        .clk(CLK100MHZ), .rst(rst), .serial_in(UART_TXD_IN),
        .data(rx_data), .valid(rx_valid)
    );
    nexys_uart_tx #(.CLOCKS_PER_BIT(CLOCKS_PER_BIT)) tx (
        .clk(CLK100MHZ), .rst(rst), .data(queue[read_ptr]),
        .valid(tx_valid), .ready(tx_ready), .serial_out(UART_RXD_OUT)
    );

    always @(posedge CLK100MHZ) begin
        if (rst) begin
            write_ptr <= 0;
            read_ptr <= 0;
            used <= 0;
            overflow <= 0;
            heartbeat <= 0;
        end else begin
            heartbeat <= heartbeat + 1'b1;
            if (push) begin
                queue[write_ptr] <= rx_data;
                write_ptr <= write_ptr + 1'b1;
            end
            if (pop) read_ptr <= read_ptr + 1'b1;
            case ({push, pop})
                2'b10: used <= used + 1'b1;
                2'b01: used <= used - 1'b1;
                default: used <= used;
            endcase
            if (rx_valid && !push) overflow <= 1;
        end
    end
    assign LED = {overflow, heartbeat[25]};
endmodule

// Provisional model-only Nexys shell. The response has two independent heads.
module fpgafin_nexys_model_uart_top #(
    parameter integer CLOCKS_PER_BIT = 868
) (
    input wire CLK100MHZ,
    input wire CPU_RESETN,
    input wire UART_TXD_IN,
    output wire UART_RXD_OUT,
    output wire [1:0] LED
);
    // On the board the design runs at 50 MHz: the serial student's MAC path
    // routes to ~15 ns and misses 100 MHz (see the board guide). Simulation
    // and lint keep the 100 MHz input; cycle counts are identical.
    wire clk;
    wire clock_locked;
`ifdef SYNTHESIS
    localparam integer UART_CLOCKS_PER_BIT = CLOCKS_PER_BIT / 2;
    wire mmcm_clock, mmcm_feedback;
    MMCME2_BASE #(
        .CLKIN1_PERIOD(10.0), .CLKFBOUT_MULT_F(10.0), .CLKOUT0_DIVIDE_F(20.0)
    ) mmcm (
        .CLKIN1(CLK100MHZ), .CLKFBIN(mmcm_feedback), .CLKFBOUT(mmcm_feedback),
        .CLKOUT0(mmcm_clock), .LOCKED(clock_locked), .PWRDWN(1'b0), .RST(1'b0)
    );
    BUFG clock_buffer (.I(mmcm_clock), .O(clk));
`else
    localparam integer UART_CLOCKS_PER_BIT = CLOCKS_PER_BIT;
    assign clk = CLK100MHZ;
    assign clock_locked = 1'b1;
`endif
    (* ASYNC_REG = "TRUE" *) reg [1:0] reset_sync = 2'b00;
    always @(posedge clk or negedge CPU_RESETN) begin
        if (!CPU_RESETN) reset_sync <= 0;
        else reset_sync <= {reset_sync[0], clock_locked};
    end
    wire rst = !reset_sync[1];
    wire [7:0] rx_data, tx_data;
    wire rx_valid, tx_valid, tx_ready;
    wire [15:0] dropped_bytes;
    reg [25:0] heartbeat = 0;
    always @(posedge clk) begin
        if (rst) heartbeat <= 0;
        else heartbeat <= heartbeat + 1'b1;
    end
    nexys_uart_rx #(.CLOCKS_PER_BIT(UART_CLOCKS_PER_BIT)) rx (
        .clk(clk), .rst(rst), .serial_in(UART_TXD_IN),
        .data(rx_data), .valid(rx_valid)
    );
    nexys_uart_tx #(.CLOCKS_PER_BIT(UART_CLOCKS_PER_BIT)) tx (
        .clk(clk), .rst(rst), .data(tx_data),
        .valid(tx_valid), .ready(tx_ready), .serial_out(UART_RXD_OUT)
    );
    nexys_model_packet_engine engine (
        .clk(clk), .rst(rst), .rx_data(rx_data),
        .rx_valid(rx_valid), .tx_data(tx_data), .tx_valid(tx_valid),
        .tx_ready(tx_ready), .dropped_bytes(dropped_bytes)
    );
    assign LED = {(|dropped_bytes), heartbeat[25]};
endmodule

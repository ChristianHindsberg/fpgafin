// Nexys A7 itch-v1 system over the USB-UART (no Ethernet cable needed).
//
// The same itch_system_core as the Ethernet design, framed by
// uart_payload_link at 1 Mbaud (50 clocks per bit at 50 MHz; the FT2232
// bridge supports it). The system clock is 50 MHz (20 ns per cycle). It was
// 25 MHz until the book's price-index divide and second-level search and the
// pipelined MLP's accumulate were split over existing or extra stages
// (2026-10-09). Commands and replies are identical to the UDP
// protocol in boards/nexys_a7/README.md; only the transport differs, so the
// UART is a correctness and on-chip-latency test, not a throughput one.
// BTNC kills the risk gates; BTNU arms them. SW2 enables the switch model
// select SW1:0 for the ITCH path. LED0 heartbeat, LED1 a frame received,
// LED2 UART CRC error seen, LED3 killed, LED4 ITCH book fault.
module fpgafin_nexys_uart_itch_top #(
    parameter integer CLOCKS_PER_BIT = 50
) (
    input  wire CLK100MHZ,
    input  wire CPU_RESETN,
    input  wire BTNC,
    input  wire BTNU,
    input  wire [2:0] SW,
    input  wire UART_TXD_IN,
    output wire UART_RXD_OUT,
    output wire [3:0] VGA_R,
    output wire [3:0] VGA_G,
    output wire [3:0] VGA_B,
    output wire VGA_HS,
    output wire VGA_VS,
    output wire [4:0] LED
);
    wire clk, clock_locked;
`ifdef SYNTHESIS
    wire mmcm_clock, feedback;
    MMCME2_BASE #(
        .CLKIN1_PERIOD(10.0), .CLKFBOUT_MULT_F(10.0), .CLKOUT0_DIVIDE_F(20.0)
    ) mmcm (
        .CLKIN1(CLK100MHZ), .CLKFBIN(feedback), .CLKFBOUT(feedback),
        .CLKOUT0(mmcm_clock), .LOCKED(clock_locked), .PWRDWN(1'b0), .RST(1'b0)
    );
    BUFG clock_buffer (.I(mmcm_clock), .O(clk));
`else
    assign clk = CLK100MHZ;
    assign clock_locked = 1'b1;
`endif
    (* ASYNC_REG = "TRUE" *) reg [1:0] reset_sync = 2'b00;
    always @(posedge clk or negedge CPU_RESETN) begin
        if (!CPU_RESETN) reset_sync <= 2'b00;
        else reset_sync <= {reset_sync[0], clock_locked};
    end
    wire rst = !reset_sync[1];

    wire [7:0] rx_data, uart_data;
    wire rx_valid, uart_valid, uart_ready;
    nexys_uart_rx #(.CLOCKS_PER_BIT(CLOCKS_PER_BIT)) receiver (
        .clk(clk), .rst(rst), .serial_in(UART_TXD_IN), .data(rx_data), .valid(rx_valid));
    nexys_uart_tx #(.CLOCKS_PER_BIT(CLOCKS_PER_BIT)) transmitter (
        .clk(clk), .rst(rst), .data(uart_data), .valid(uart_valid), .ready(uart_ready),
        .serial_out(UART_RXD_OUT));

    wire payload_valid, payload_first, payload_last, frame_done, frame_ok;
    wire [7:0] payload_data, tx_byte;
    wire [15:0] crc_errors;
    wire tx_start, tx_busy;
    wire [6:0] tx_length, tx_index;
    uart_payload_link link (
        .clk(clk), .rst(rst), .rx_valid(rx_valid), .rx_data(rx_data),
        .payload_valid(payload_valid), .payload_data(payload_data),
        .payload_first(payload_first), .payload_last(payload_last),
        .frame_done(frame_done), .frame_ok(frame_ok), .crc_errors(crc_errors),
        .tx_start(tx_start), .tx_length(tx_length), .tx_index(tx_index), .tx_byte(tx_byte),
        .tx_busy(tx_busy), .uart_valid(uart_valid), .uart_data(uart_data),
        .uart_ready(uart_ready));

    reg [1:0] kill_sync = 0, arm_sync = 0;
    reg arm_prev = 0;   // BTNU rising edge clears the dashboard histogram
    reg [2:0] switch_sync0 = 0, switch_sync1 = 0;
    always @(posedge clk) begin
        kill_sync <= {kill_sync[0], BTNC};
        arm_sync <= {arm_sync[0], BTNU};
        arm_prev <= arm_sync[1];
        switch_sync0 <= SW;
        switch_sync1 <= switch_sync0;
    end
    wire killed, itch_fault, itch_killed, record_valid;
    wire [31:0] decisions, itch_decisions, record_latency;
    wire [159:0] record_features;
    wire [1:0] record_model;
    wire signed [7:0] record_fill, record_markout;
    itch_system_core system (
        .clk(clk), .rst(rst), .payload_valid(payload_valid), .payload_data(payload_data),
        .payload_first(payload_first), .payload_last(payload_last), .tx_start(tx_start),
        .tx_length(tx_length), .tx_index(tx_index), .tx_byte(tx_byte), .tx_busy(tx_busy),
        .kill_button(kill_sync[1]), .arm_button(arm_sync[1]),
        .model_override_enable(switch_sync1[2]), .model_override(switch_sync1[1:0]),
        .killed(killed), .decisions(decisions), .itch_decisions(itch_decisions),
        .itch_fault(itch_fault), .itch_killed(itch_killed), .record_valid(record_valid),
        .record_features(record_features), .record_fill(record_fill),
        .record_markout(record_markout), .record_latency(record_latency), .record_model(record_model));
    vga_dashboard #(.PIXEL_DIVIDE(2)) dashboard (
        .clk(clk), .rst(rst), .clear(arm_sync[1] && !arm_prev),
        .record_valid(record_valid),
        .record_features(record_features), .record_fill(record_fill),
        .record_markout(record_markout), .record_latency(record_latency), .record_model(record_model),
        .switches(switch_sync1),
        .killed(itch_killed), .book_ok(!itch_fault), .vga_r(VGA_R), .vga_g(VGA_G),
        .vga_b(VGA_B), .vga_hs(VGA_HS), .vga_vs(VGA_VS));

    reg [24:0] heartbeat = 0;
    reg frame_seen = 0;
    always @(posedge clk) begin
        heartbeat <= heartbeat + 1'b1;
        if (rst) frame_seen <= 0;
        else if (frame_done) frame_seen <= ~frame_seen;
    end
    assign LED = {itch_fault, killed, crc_errors != 0, frame_seen, heartbeat[24]};
endmodule

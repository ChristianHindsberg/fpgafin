// Nexys A7 Ethernet model design: 100 Mb/s RMII to the LAN8720A PHY.
//
// The FPGA drives the PHY reference clock (ETH_REFCLK) from an MMCM output
// that leads the internal 50 MHz clock by 45 degrees (2.5 ns). The PHY sees
// REFCLK after the ODDR/OBUF delay, so the lead offsets that delay: RX data
// (2-14 ns after REFCLK at the PHY) arrives before the internal sampling edge,
// and TX data launched by the internal clock meets the PHY's 4 ns setup. The
// margins are estimates until a Vivado timing report confirms them. The PHY is held in reset until the
// clock has been locked for about 21 ms. BTNC kills the risk gate; BTNU arms
// it. LED0 heartbeat, LED1 RX activity, LED2 CRC error seen, LED3 killed,
// LED4 ITCH book fault. SW2 enables the switch model select SW1:0 (0 serial
// MLP, 1 pipelined MLP, 2 tree) for the ITCH path. VGA shows the dashboard.
// The RMII/UDP transport runs at 50 MHz; the system core, the controls, and
// the dashboard run on a second 50 MHz MMCM output (25 MHz until 2026-10-09),
// crossing through eth_core_bridge. The dashboard keeps a 25 MHz pixel rate.
module fpgafin_nexys_eth_top (
    input  wire CLK100MHZ,
    input  wire CPU_RESETN,
    input  wire BTNC,
    input  wire BTNU,
    input  wire [2:0] SW,
    output wire [3:0] VGA_R,
    output wire [3:0] VGA_G,
    output wire [3:0] VGA_B,
    output wire VGA_HS,
    output wire VGA_VS,
    output wire ETH_REFCLK,
    output wire ETH_RSTN,
    input  wire ETH_CRSDV,
    input  wire [1:0] ETH_RXD,
    output wire ETH_TXEN,
    output wire [1:0] ETH_TXD,
    output wire ETH_MDC,
    inout  wire ETH_MDIO,
    output wire [4:0] LED
);
    wire clk, refclk, core_clk, clock_locked;
`ifdef SYNTHESIS
    wire clk0, clk1, clk2, feedback;
    MMCME2_BASE #(
        .CLKIN1_PERIOD(10.0), .CLKFBOUT_MULT_F(10.0),
        .CLKOUT0_DIVIDE_F(20.0), .CLKOUT1_DIVIDE(20), .CLKOUT1_PHASE(-45.0),
        .CLKOUT2_DIVIDE(20)
    ) mmcm (
        .CLKIN1(CLK100MHZ), .CLKFBIN(feedback), .CLKFBOUT(feedback),
        .CLKOUT0(clk0), .CLKOUT1(clk1), .CLKOUT2(clk2), .LOCKED(clock_locked),
        .PWRDWN(1'b0), .RST(1'b0)
    );
    BUFG clock_buffer (.I(clk0), .O(clk));
    BUFG refclk_buffer (.I(clk1), .O(refclk));
    BUFG core_clock_buffer (.I(clk2), .O(core_clk));
    ODDR #(.DDR_CLK_EDGE("SAME_EDGE")) refclk_forward (
        .Q(ETH_REFCLK), .C(refclk), .CE(1'b1), .D1(1'b1), .D2(1'b0), .R(1'b0), .S(1'b0));
`else
    assign clk = CLK100MHZ;
    assign refclk = CLK100MHZ;
    assign core_clk = CLK100MHZ;
    assign clock_locked = 1'b1;
    assign ETH_REFCLK = refclk;
`endif
    (* ASYNC_REG = "TRUE" *) reg [1:0] reset_sync = 2'b00;
    always @(posedge clk or negedge CPU_RESETN) begin
        if (!CPU_RESETN) reset_sync <= 2'b00;
        else reset_sync <= {reset_sync[0], clock_locked};
    end
    wire rst = !reset_sync[1];
    // The core domain releases reset only once the PHY is out of reset too.
    (* ASYNC_REG = "TRUE" *) reg [1:0] core_reset_sync = 2'b00;
    always @(posedge core_clk or negedge CPU_RESETN) begin
        if (!CPU_RESETN) core_reset_sync <= 2'b00;
        else core_reset_sync <= {core_reset_sync[0], clock_locked && ETH_RSTN};
    end
    wire core_rst = !core_reset_sync[1];
    reg [20:0] phy_reset_count = 0;
    always @(posedge clk) begin
        if (rst) phy_reset_count <= 0;
        else if (!phy_reset_count[20]) phy_reset_count <= phy_reset_count + 1'b1;
    end
    assign ETH_RSTN = phy_reset_count[20];
    assign ETH_MDC = 1'b0;            // management interface unused (PHY strap defaults)
    assign ETH_MDIO = 1'bz;

    (* IOB = "TRUE" *) reg crs_dv_q;
    (* IOB = "TRUE" *) reg [1:0] rxd_q;
    (* IOB = "TRUE" *) reg tx_en_q;
    (* IOB = "TRUE" *) reg [1:0] txd_q;
    wire tx_en;
    wire [1:0] txd;
    always @(posedge clk) begin
        crs_dv_q <= ETH_CRSDV;
        rxd_q <= ETH_RXD;
        tx_en_q <= tx_en;
        txd_q <= txd;
    end
    assign ETH_TXEN = tx_en_q;
    assign ETH_TXD = txd_q;

    reg [24:0] heartbeat = 0;
    always @(posedge clk) heartbeat <= heartbeat + 1'b1;
    reg [1:0] kill_sync = 0, arm_sync = 0;
    reg arm_prev = 0;   // BTNU rising edge clears the dashboard histogram
    always @(posedge core_clk) begin
        kill_sync <= {kill_sync[0], BTNC};
        arm_sync <= {arm_sync[0], BTNU};
        arm_prev <= arm_sync[1];
    end
    wire killed, rx_activity, crc_errors_seen;
    wire [31:0] decisions, itch_decisions, record_latency;
    wire itch_fault, record_valid, itch_killed;
    wire [159:0] record_features;
    wire [1:0] record_model;
    wire signed [7:0] record_fill, record_markout;
    reg [2:0] switch_sync0 = 0, switch_sync1 = 0;
    always @(posedge core_clk) begin
        switch_sync0 <= SW;
        switch_sync1 <= switch_sync0;
    end
    eth_model_core core (
        .clk(clk), .rst(rst || !ETH_RSTN), .core_clk(core_clk), .core_rst(core_rst),
        .rmii_crs_dv(crs_dv_q), .rmii_rxd(rxd_q),
        .rmii_tx_en(tx_en), .rmii_txd(txd), .kill_button(kill_sync[1]),
        .arm_button(arm_sync[1]), .killed(killed), .rx_activity(rx_activity),
        .crc_errors_seen(crc_errors_seen), .decisions(decisions),
        .itch_decisions(itch_decisions), .itch_fault(itch_fault),
        .model_override_enable(switch_sync1[2]), .model_override(switch_sync1[1:0]),
        .record_valid(record_valid), .record_features(record_features),
        .record_fill(record_fill), .record_markout(record_markout),
        .record_latency(record_latency), .record_model(record_model), .itch_killed(itch_killed));
    vga_dashboard #(.PIXEL_DIVIDE(2)) dashboard (
        .clk(core_clk), .rst(core_rst), .clear(arm_sync[1] && !arm_prev),
        .record_valid(record_valid),
        .record_features(record_features), .record_fill(record_fill),
        .record_markout(record_markout), .record_latency(record_latency), .record_model(record_model),
        .switches(switch_sync1),
        .killed(itch_killed), .book_ok(!itch_fault), .vga_r(VGA_R), .vga_g(VGA_G),
        .vga_b(VGA_B), .vga_hs(VGA_HS), .vga_vs(VGA_VS));
    assign LED = {itch_fault, killed, crc_errors_seen, rx_activity, heartbeat[24]};
endmodule

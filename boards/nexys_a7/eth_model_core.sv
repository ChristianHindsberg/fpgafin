// Ethernet transport around itch_system_core: RMII receive, UDP filter, the
// shared system core, UDP transmit, RMII transmit. The transport runs on the
// 50 MHz RMII reference clock (``clk``); the system core runs on ``core_clk``
// (a second 50 MHz MMCM output on the board; 25 MHz until 2026-10-09) behind
// eth_core_bridge. Latency counters count core cycles from the last payload
// byte arriving in the core domain.
module eth_model_core #(
    parameter logic [47:0] LOCAL_MAC = 48'h02_00_00_46_50_47,
    parameter logic [31:0] LOCAL_IP = 32'hC0_A8_01_80,
    parameter logic [15:0] LOCAL_PORT = 16'd5001,
    parameter int FEATURES = 20
) (
    input  logic clk,
    input  logic rst,
    input  logic core_clk,
    input  logic core_rst,
    input  logic rmii_crs_dv,
    input  logic [1:0] rmii_rxd,
    output logic rmii_tx_en,
    output logic [1:0] rmii_txd,
    input  logic kill_button,
    input  logic arm_button,
    output logic killed,
    output logic rx_activity,
    output logic crc_errors_seen,         // network domain; also set by a bridge overflow
    output logic [31:0] decisions,
    output logic [31:0] itch_decisions,
    output logic itch_fault,
    // demo: switch-selected model for the ITCH path, and the decision record
    input  logic model_override_enable,
    input  logic [1:0] model_override,
    output logic record_valid,
    output logic [FEATURES*8-1:0] record_features,
    output logic signed [7:0] record_fill,
    output logic signed [7:0] record_markout,
    output logic [31:0] record_latency,
    output logic [1:0] record_model,
    output logic itch_killed
);
  logic byte_valid, frame_start, frame_end, frame_good;
  logic [7:0] byte_data;
  rmii_rx receiver (.clk, .rst, .crs_dv(rmii_crs_dv), .rxd(rmii_rxd), .byte_valid,
                    .byte_data, .frame_start, .frame_end, .frame_good);

  logic payload_valid, payload_first, payload_last, frame_done, frame_ok;
  logic [7:0] payload_data;
  logic [47:0] peer_mac;
  logic [31:0] peer_ip;
  logic [15:0] peer_port;
  udp_rx #(.LOCAL_MAC(LOCAL_MAC), .LOCAL_IP(LOCAL_IP), .LOCAL_PORT(LOCAL_PORT)) filter (
      .clk, .rst, .byte_valid, .byte_data, .frame_start, .frame_end, .frame_good,
      .payload_valid, .payload_data, .payload_first, .payload_last, .frame_done, .frame_ok,
      .peer_mac, .peer_ip, .peer_port);

  logic tx_start, tx_busy;
  logic [6:0] tx_length, tx_index;
  logic [7:0] tx_byte;
  logic core_valid, core_first, core_last, core_tx_start, core_tx_busy, rx_overflow;
  logic [7:0] core_data, core_tx_byte;
  logic [6:0] core_tx_length, core_tx_index;
  eth_core_bridge bridge (
      .net_clk(clk), .net_rst(rst), .core_clk, .core_rst, .rx_valid(payload_valid),
      .rx_data(payload_data), .rx_first(payload_first), .rx_last(payload_last), .rx_overflow,
      .net_tx_start(tx_start), .net_tx_length(tx_length), .net_tx_index(tx_index),
      .net_tx_byte(tx_byte), .net_tx_busy(tx_busy), .core_payload_valid(core_valid),
      .core_payload_data(core_data), .core_payload_first(core_first),
      .core_payload_last(core_last), .core_tx_start, .core_tx_length, .core_tx_index,
      .core_tx_byte, .core_tx_busy);

  itch_system_core #(.FEATURES(FEATURES)) system (
      .clk(core_clk), .rst(core_rst), .payload_valid(core_valid), .payload_data(core_data),
      .payload_first(core_first), .payload_last(core_last), .tx_start(core_tx_start),
      .tx_length(core_tx_length), .tx_index(core_tx_index), .tx_byte(core_tx_byte),
      .tx_busy(core_tx_busy), .kill_button, .arm_button,
      .model_override_enable, .model_override, .killed, .decisions, .itch_decisions,
      .itch_fault, .itch_killed, .record_valid, .record_features, .record_fill,
      .record_markout, .record_latency, .record_model);

  logic mac_start, mac_last, mac_ready, mac_busy;
  logic [7:0] mac_data;
  udp_tx #(.LOCAL_MAC(LOCAL_MAC), .LOCAL_IP(LOCAL_IP), .LOCAL_PORT(LOCAL_PORT)) builder (
      .clk, .rst, .start(tx_start), .payload_length(tx_length), .peer_mac, .peer_ip,
      .peer_port, .payload_index(tx_index), .payload_byte(tx_byte), .busy(tx_busy),
      .mac_start, .mac_data, .mac_last, .mac_ready, .mac_busy);
  rmii_tx transmitter (.clk, .rst, .start(mac_start), .in_data(mac_data), .in_last(mac_last),
                       .in_ready(mac_ready), .busy(mac_busy), .tx_en(rmii_tx_en),
                       .txd(rmii_txd));

  always_ff @(posedge clk) begin
    if (rst) begin
      rx_activity <= 1'b0;
      crc_errors_seen <= 1'b0;
    end else begin
      if (frame_start) rx_activity <= ~rx_activity;
      if ((frame_done && !frame_ok) || rx_overflow) crc_errors_seen <= 1'b1;
    end
  end
endmodule

// Formal harness: the risk gate composed with the Nexys command engine.
//
// boards/nexys_a7/eth_engine.sv is instantiated unchanged; every input (UDP
// payload bytes and flags, buttons, model results, transmit handshake, the
// ITCH clear flag) is free in every cycle, so any packet sequence the host
// could send is covered: report (0x40), configure (0x30, which changes the
// limits at any time), infer (0x10, which drives the gate), echo, ITCH setup.
// The job defines RISK_GATE_COMPOSED, so the gate inside the engine assumes
// nothing about its configuration or reports and instead asserts
//   * fill/cancel shares never exceed the open shares on that side (the
//     assumption of formal/risk_gate_props.sv, here an obligation the engine's
//     0x40 refusal must discharge),
//   * max_position <= F_CAP (the engine writes it from a 32-bit field),
// together with its exposure, kill, reset, notional, band and rate
// properties (exposures bounded by F_CAP, not by the current max_position,
// which a 0x30 configure can lower below the exposure already held).
// The only environment assumption is the gate's own: the run starts in reset.
module eth_report_props (
    input logic clk,
    input logic rst,
    input logic kill_button,
    input logic arm_button,
    input logic payload_valid,
    input logic [7:0] payload_data,
    input logic payload_first,
    input logic payload_last,
    input logic [2:0] model_done,
    // The yosys front end has no unpacked-array ports, so run_formal.py reads
    // the engine with its two model-result ports declared packed (JOBS
    // "rewrites"; the declarations are matched exactly or the job fails).
    input logic [0:2][7:0] model_fill,
    input logic [0:2][7:0] model_markout,
    input logic [6:0] tx_index,
    input logic tx_busy,
    input logic itch_clearing
);
  logic [2:0] model_start;
  logic [63:0] model_timestamp;
  logic [159:0] model_features;
  logic tx_start, killed, wants_tx, itch_reset, itch_buy, itch_offset, itch_protect;
  logic cfg_arm, cfg_kill;
  logic [6:0] tx_length;
  logic [7:0] tx_byte, itch_max_spread;
  logic [31:0] decisions, itch_ladder_base, cfg_order_shares, cfg_max_order_shares;
  logic [31:0] cfg_reference_price, cfg_price_band;
  logic [15:0] itch_locate;
  logic [1:0] itch_model;
  logic [47:0] itch_spacing_ns, itch_open_exclusion_ns, itch_last_decision_ns;
  logic [119:0] itch_shifts;
  logic signed [7:0] itch_cancel_threshold, itch_move_threshold, cfg_rebate_q;
  logic signed [31:0] cfg_threshold;
  logic [38:0] cfg_max_position;
  logic [63:0] cfg_max_notional;

  eth_engine #(.FEATURES(20)) engine (.*);
endmodule

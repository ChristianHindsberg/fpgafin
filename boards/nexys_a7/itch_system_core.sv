// Transport-independent core of the itch-v1 board system: command engine,
// on-chip ITCH decision path, the three generated model cores, and reply
// arbitration. The Ethernet top (eth_model_core) and the USB-UART top
// (uart_itch_top) wrap it with their own framing; both deliver one payload
// per datagram or frame with first/last flags, and both read replies by
// index from ``tx_byte``.
//
// The model modules are generated from the selected itch-v1 artifacts by
// python -m src.commands.generate_itch_rtl:
//   fpgafin_itch_serial    (serial INT8 MLP, ordered MACs)
//   fpgafin_itch_pipelined (fully parallel pipelined MLP)
//   fpgafin_itch_tree      (weights-in-logic tree ensemble)
module itch_system_core #(
    parameter int FEATURES = 20
) (
    input  logic clk,
    input  logic rst,
    // payload in (one command per datagram or frame)
    input  logic payload_valid,
    input  logic [7:0] payload_data,
    input  logic payload_first,
    input  logic payload_last,
    // reply out
    output logic tx_start,
    output logic [6:0] tx_length,
    input  logic [6:0] tx_index,
    output logic [7:0] tx_byte,
    input  logic tx_busy,
    // controls and status
    input  logic kill_button,
    input  logic arm_button,
    input  logic model_override_enable,
    input  logic [1:0] model_override,
    output logic killed,
    output logic [31:0] decisions,
    output logic [31:0] itch_decisions,
    output logic itch_fault,
    output logic itch_killed,
    output logic record_valid,
    output logic [FEATURES*8-1:0] record_features,
    output logic signed [7:0] record_fill,
    output logic signed [7:0] record_markout,
    output logic [31:0] record_latency,
    output logic [1:0] record_model
);
  // Payloads that start with command 0x20 carry ITCH messages for the
  // on-chip path; all others go to the command engine.
  logic itch_datagram;
  always_ff @(posedge clk) begin
    if (rst) itch_datagram <= 1'b0;
    else if (payload_valid && payload_first) itch_datagram <= payload_data == 8'h20;
  end
  logic engine_valid, itch_valid, itch_first_byte;
  assign engine_valid = payload_valid && !(payload_first ? payload_data == 8'h20
                                                         : itch_datagram);
  assign itch_valid = payload_valid && !payload_first && itch_datagram;
  always_ff @(posedge clk) begin
    if (rst) itch_first_byte <= 1'b0;
    else if (payload_valid) itch_first_byte <= payload_first;
  end

  logic [2:0] model_start, model_done, engine_start, itch_start;
  logic [63:0] model_timestamp;
  logic [FEATURES*8-1:0] model_features, engine_features, itch_features;
  logic signed [7:0] model_fill [0:2];
  logic signed [7:0] model_markout [0:2];
  logic [63:0] unused_timestamp [0:2];
  logic [2:0] unused_ready;

  fpgafin_itch_serial serial (
      .clk, .rst, .in_valid(model_start[0]), .in_ready(unused_ready[0]),
      .in_timestamp(model_timestamp), .in_features(model_features),
      .out_valid(model_done[0]), .out_ready(1'b1), .out_timestamp(unused_timestamp[0]),
      .fill_probability(model_fill[0]), .conditional_markout(model_markout[0]));
  fpgafin_itch_pipelined pipelined (
      .clk, .rst, .in_valid(model_start[1]), .in_ready(unused_ready[1]),
      .in_timestamp(model_timestamp), .in_features(model_features),
      .out_valid(model_done[1]), .out_timestamp(unused_timestamp[1]),
      .fill_probability(model_fill[1]), .conditional_markout(model_markout[1]));
  fpgafin_itch_tree tree (
      .clk, .rst, .in_valid(model_start[2]), .in_ready(unused_ready[2]),
      .in_timestamp(model_timestamp), .in_features(model_features),
      .out_valid(model_done[2]), .out_timestamp(unused_timestamp[2]),
      .fill_probability(model_fill[2]), .conditional_markout(model_markout[2]));

  // The two requesters share the model cores; the ITCH path wins a tie and
  // the host does not interleave benchmark INFER commands with a replay.
  logic itch_busy, itch_clearing;
  assign model_start = itch_start | engine_start;
  assign model_features = (itch_start != 0 || itch_busy) ? itch_features : engine_features;

  logic engine_tx_start, wants_tx, itch_tx_start;
  logic [6:0] engine_tx_length;
  logic [7:0] engine_tx_byte;
  logic itch_reset, itch_buy, itch_offset, cfg_arm, cfg_kill;
  logic [15:0] itch_locate;
  logic [31:0] itch_ladder_base, cfg_order_shares, cfg_max_order_shares;
  logic [31:0] cfg_reference_price, cfg_price_band;
  logic [1:0] itch_model;
  logic [47:0] itch_spacing_ns, itch_open_exclusion_ns, itch_last_decision_ns;
  logic [7:0] itch_max_spread;
  logic [6*FEATURES-1:0] itch_shifts;
  logic itch_protect;
  logic signed [7:0] itch_cancel_threshold, itch_move_threshold;
  logic signed [31:0] cfg_threshold;
  logic signed [7:0] cfg_rebate_q;
  logic [38:0] cfg_max_position;
  logic [63:0] cfg_max_notional;
  eth_engine #(.FEATURES(FEATURES)) engine (
      .clk, .rst, .kill_button, .arm_button, .payload_valid(engine_valid), .payload_data,
      .payload_first, .payload_last, .model_start(engine_start), .model_timestamp,
      .model_features(engine_features), .model_done, .model_fill, .model_markout,
      .tx_start(engine_tx_start), .tx_length(engine_tx_length), .tx_index,
      .tx_byte(engine_tx_byte), .tx_busy(tx_busy || itch_tx_start), .killed, .decisions,
      .wants_tx, .itch_reset, .itch_clearing, .itch_locate, .itch_ladder_base, .itch_buy, .itch_offset,
      .itch_model, .itch_spacing_ns, .itch_open_exclusion_ns, .itch_last_decision_ns,
      .itch_max_spread, .itch_shifts, .itch_protect, .itch_cancel_threshold,
      .itch_move_threshold, .cfg_threshold, .cfg_rebate_q, .cfg_order_shares,
      .cfg_max_order_shares, .cfg_max_position, .cfg_max_notional, .cfg_reference_price,
      .cfg_price_band, .cfg_arm, .cfg_kill);

  logic record_post, record_accept;
  logic [1:0] record_action;
  logic [47:0] record_timestamp;
  logic [7:0] record_reason;
  logic [31:0] parse_errors;
  itch_decision_engine #(.FEATURES(FEATURES)) itch (
      .clk, .rst, .book_reset(itch_reset), .locate(itch_locate),
      .ladder_base(itch_ladder_base), .candidate_buy(itch_buy),
      .candidate_offset(itch_offset),
      .model_select(model_override_enable ? model_override : itch_model),
      .spacing_ns(itch_spacing_ns), .open_exclusion_ns(itch_open_exclusion_ns),
      .last_decision_ns(itch_last_decision_ns), .maximum_spread_ticks(itch_max_spread),
      .shifts(itch_shifts), .threshold(cfg_threshold), .rebate_q(cfg_rebate_q),
      .protect_mode(itch_protect), .cancel_threshold(itch_cancel_threshold),
      .move_threshold(itch_move_threshold),
      .order_shares(cfg_order_shares), .max_order_shares(cfg_max_order_shares),
      .max_position(cfg_max_position), .max_notional(cfg_max_notional),
      .reference_price(cfg_reference_price), .price_band(cfg_price_band), .kill(cfg_kill),
      .arm(cfg_arm), .in_valid(itch_valid), .in_data(payload_data),
      .in_first(itch_valid && itch_first_byte), .in_last(payload_last),
      .model_start(itch_start), .model_features(itch_features), .model_done, .model_fill,
      .model_markout, .record_valid, .record_timestamp, .record_features, .record_fill,
      .record_markout, .record_post, .record_action, .record_accept, .record_reason, .record_latency,
      .record_model,
      .record_count(itch_decisions), .busy(itch_busy), .book_fault(itch_fault),
      .book_clearing(itch_clearing), .killed(itch_killed), .parse_errors);

  // ITCH decision replies (A0) wait in an 8-entry FIFO: a replay can produce
  // decisions faster than one reply leaves on the wire. A decision that finds
  // the FIFO full is counted as dropped. The slot being sent stays reserved
  // (``in_flight``) until the bridge has read its last byte: the bridge reads
  // it through tx_index for as long as the transmit side keeps it waiting, and
  // reusing it earlier let a burst of decisions overwrite a reply mid-send.
  localparam int ITCH_REPLY = 41;
  localparam int QUEUE = 8;
  logic [7:0] itch_reply [0:QUEUE-1][0:ITCH_REPLY-1];
  logic [2:0] write_slot, read_slot, sending_slot;
  logic [3:0] queued;
  logic owner_itch, in_flight;
  logic [31:0] itch_dropped;
  always_ff @(posedge clk) begin
    itch_tx_start <= 1'b0;
    if (rst) begin
      write_slot <= '0;
      read_slot <= '0;
      queued <= '0;
      itch_dropped <= '0;
      owner_itch <= 1'b0;
      in_flight <= 1'b0;
    end else begin
      logic push, pop;
      push = record_valid && queued + 4'(in_flight) != 4'(QUEUE);
      pop = queued != 0 && !tx_busy && !wants_tx && !itch_tx_start && !engine_tx_start;
      if (record_valid && !push) itch_dropped <= itch_dropped + 32'd1;
      if (push) begin
        itch_reply[write_slot][0] <= 8'hA0;
        itch_reply[write_slot][1] <= {itch_buy, itch_offset, 4'd0, itch_model};
        for (int i = 0; i < 6; i++)
          itch_reply[write_slot][2 + i] <= record_timestamp[i*8 +: 8];
        for (int i = 0; i < FEATURES; i++)
          itch_reply[write_slot][8 + i] <= record_features[i*8 +: 8];
        itch_reply[write_slot][28] <= record_fill;
        itch_reply[write_slot][29] <= record_markout;
        itch_reply[write_slot][30] <= {6'd0, record_action};
        itch_reply[write_slot][31] <= {7'd0, record_accept};
        itch_reply[write_slot][32] <= record_reason;
        for (int i = 0; i < 4; i++) itch_reply[write_slot][33 + i] <= record_latency[i*8 +: 8];
        for (int i = 0; i < 4; i++) itch_reply[write_slot][37 + i] <= itch_decisions[i*8 +: 8];
        write_slot <= write_slot + 3'd1;
      end
      if (in_flight && !tx_busy && !itch_tx_start) in_flight <= 1'b0;
      if (pop) begin
        in_flight <= 1'b1;
        itch_tx_start <= 1'b1;
        owner_itch <= 1'b1;
        sending_slot <= read_slot;
        read_slot <= read_slot + 3'd1;
      end else if (engine_tx_start) owner_itch <= 1'b0;
      queued <= queued + 4'(push) - 4'(pop);
    end
  end
  assign tx_start = engine_tx_start || itch_tx_start;
  assign tx_length = itch_tx_start ? 7'(ITCH_REPLY) : engine_tx_length;
  assign tx_byte = owner_itch ? (int'(tx_index) < ITCH_REPLY
                                 ? itch_reply[sending_slot][6'(tx_index)] : 8'h00)
                              : engine_tx_byte;
endmodule

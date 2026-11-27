// Raw ITCH bytes to a posting decision, entirely on chip.
//
//   itch_parser -> itch_book -> shift quantizer -> selected model core
//     -> integer posting rule -> risk_gate -> decision record
//
// The quantizer is ``src.research.contract_itch.quantize_features``:
// q = sat_int8(round_ties_away(x / 2**shift)).
//
// The action is decided combinationally in the same cycle the model's heads
// become valid (no separate decide state):
// * posting mode: POST when ``fill_q * (rebate_q - markout_q) > threshold``
//   (``itch_models.integer_score``), else SKIP;
// * protection mode (head 0 = imminent-toxic score of a resting order):
//   CANCEL when it exceeds ``cancel_threshold``, MOVE (cancel and repost one
//   tick further from the touch) when it exceeds ``move_threshold``, else
//   KEEP. Cancels only reduce exposure and skip the risk gate; posts and
//   moves are checked by it.
// Latency counts cycles from the cycle the parser emitted the triggering
// event (one cycle after its last byte) to the cycle the verdict is final;
// ``LAST_BYTE_OFFSET`` adds the parser's fixed delay so the reported number
// runs from the last input byte.
module itch_decision_engine #(
    parameter int FEATURES = 20,
    parameter int LAST_BYTE_OFFSET = 2
) (
    input  logic clk,
    input  logic rst,
    input  logic book_reset,
    // configuration
    input  logic [15:0] locate,
    input  logic [31:0] ladder_base,
    input  logic candidate_buy,
    input  logic candidate_offset,
    input  logic [1:0] model_select,
    input  logic [47:0] spacing_ns,
    input  logic [47:0] open_exclusion_ns,
    input  logic [47:0] last_decision_ns,
    input  logic [7:0] maximum_spread_ticks,
    input  logic [6*FEATURES-1:0] shifts,
    input  logic signed [31:0] threshold,
    input  logic signed [7:0] rebate_q,
    input  logic protect_mode,
    input  logic signed [7:0] cancel_threshold,
    input  logic signed [7:0] move_threshold,
    input  logic [31:0] order_shares,
    input  logic [31:0] max_order_shares,
    input  logic [38:0] max_position,
    input  logic [63:0] max_notional,
    input  logic [31:0] reference_price,
    input  logic [31:0] price_band,
    input  logic kill,
    input  logic arm,
    // ITCH bytes (UDP payload after the command byte)
    input  logic in_valid,
    input  logic [7:0] in_data,
    input  logic in_first,
    input  logic in_last,
    // shared model channels
    output logic [2:0] model_start,
    output logic [FEATURES*8-1:0] model_features,
    input  logic [2:0] model_done,
    input  logic signed [7:0] model_fill [0:2],
    input  logic signed [7:0] model_markout [0:2],
    // decision record
    output logic record_valid,
    output logic [47:0] record_timestamp,
    output logic [FEATURES*8-1:0] record_features,
    output logic signed [7:0] record_fill,
    output logic signed [7:0] record_markout,
    output logic record_post,
    output logic [1:0] record_action,     // 0 skip/keep, 1 post, 2 cancel, 3 move
    output logic record_accept,
    output logic [7:0] record_reason,
    output logic [31:0] record_latency,
    output logic [1:0] record_model,      // model that ran: 0 serial, 1 pipelined, 2 tree
    output logic [31:0] record_count,
    output logic busy,
    output logic book_fault,               // book fault, or an event lost waiting for the book
    output logic book_clearing,            // the book's reset sweep is running
    output logic killed,
    output logic [31:0] parse_errors
);
  logic parsed_valid, parsed_buy, parsed_error, parsed_last;
  logic [7:0] parsed_kind, parsed_aux;
  logic [47:0] parsed_ts;
  logic [63:0] parsed_ref, parsed_new_ref;
  logic [31:0] parsed_shares, parsed_price, messages;
  logic book_rst;
  assign book_rst = rst || book_reset;

  itch_parser parser (
      .clk, .rst(book_rst), .locate, .in_valid, .in_data, .in_first, .in_last,
      .out_valid(parsed_valid), .out_kind(parsed_kind), .out_timestamp(parsed_ts),
      .out_ref(parsed_ref), .out_new_ref(parsed_new_ref), .out_buy(parsed_buy),
      .out_shares(parsed_shares), .out_price(parsed_price), .out_aux(parsed_aux),
      .out_last_in_datagram(parsed_last), .out_error(parsed_error), .messages,
      .errors(parse_errors));

  // One event of buffering: the book accepts an event within a few cycles and
  // ITCH messages are at least 19 bytes apart on the wire. An event that
  // arrives while the previous one still waits (for example during the book's
  // reset sweep) would be lost, so it latches ``lost_event`` into the fault,
  // and no decision is taken after it (the book no longer matches the feed).
  logic pending, lost_event, book_internal_fault;
  assign book_fault = book_internal_fault || lost_event;
  logic [7:0] pending_kind, pending_aux;
  logic [47:0] pending_ts;
  logic [63:0] pending_ref, pending_new_ref;
  logic pending_buy;
  logic [31:0] pending_shares, pending_price;
  logic [31:0] cycle, event_cycle, pending_cycle;
  logic book_ready, event_done, decision;
  logic [47:0] decision_timestamp;
  wire signed [63:0] raw [0:19];   // a net: Icarus 12.0 needs one (see itch_book)
  logic [31:0] best_bid, best_ask, unknown_references;
  logic book_valid;

  always_ff @(posedge clk) begin
    if (book_rst) begin
      pending <= 1'b0;
      lost_event <= 1'b0;
      cycle <= '0;
    end else begin
      cycle <= cycle + 32'd1;
      if (parsed_valid && pending && !book_ready) lost_event <= 1'b1;
      if (parsed_valid) begin
        pending <= 1'b1;
        pending_kind <= parsed_kind;
        pending_ts <= parsed_ts;
        pending_ref <= parsed_ref;
        pending_new_ref <= parsed_new_ref;
        pending_buy <= parsed_buy;
        pending_shares <= parsed_shares;
        pending_price <= parsed_price;
        pending_aux <= parsed_aux;
        pending_cycle <= cycle;
      end else if (pending && book_ready) begin
        pending <= 1'b0;
        event_cycle <= pending_cycle;
      end
    end
  end

  itch_book book (
      .clk, .rst(book_rst), .ladder_base, .candidate_buy, .candidate_offset, .spacing_ns,
      .open_exclusion_ns, .last_decision_ns, .maximum_spread_ticks,
      .in_valid(pending), .in_ready(book_ready), .in_kind(pending_kind),
      .in_timestamp(pending_ts), .in_ref(pending_ref), .in_new_ref(pending_new_ref),
      .in_buy(pending_buy), .in_shares(pending_shares), .in_price(pending_price),
      .in_aux(pending_aux), .event_done, .decision, .decision_timestamp, .features(raw),
      .best_bid, .best_ask, .book_valid, .fault(book_internal_fault),
      .clearing(book_clearing), .unknown_references);

  function automatic logic signed [7:0] quantize(input logic signed [63:0] x,
                                                 input logic [5:0] shift);
    logic [63:0] magnitude, rounded;
    magnitude = x[63] ? 64'(-x) : 64'(x);
    rounded = shift == 0 ? magnitude : (magnitude + (64'd1 << (shift - 1))) >> shift;
    if (x[63]) return rounded > 64'd128 ? -8'sd128 : 8'(-rounded);
    return rounded > 64'd127 ? 8'sd127 : 8'(rounded);
  endfunction

  // risk gate for streamed decisions
  logic risk_req, risk_out_valid, risk_accept;
  logic [7:0] risk_reason;
  logic [31:0] decision_price;
  logic signed [39:0] position;
  logic [39:0] open_buy, open_sell;
  // Hypothetical orders on the replay path are never filled or cancelled by
  // a venue, so open exposure only grows: max_position / order_shares posts
  // are accepted per replay day. The gate resets with the book (0x31 setup).
  risk_gate #(.RATE_BURST(16), .RATE_PERIOD(5000)) gate (
      .clk, .rst(book_rst), .max_order_shares, .max_position, .max_notional, .reference_price,
      .price_band, .kill_in(kill), .arm, .req_valid(risk_req), .req_buy(candidate_buy),
      .req_shares(order_shares), .req_price(decision_price), .fill_valid(1'b0),
      .fill_buy(1'b0), .fill_shares('0), .cancel_valid(1'b0), .cancel_buy(1'b0),
      .cancel_shares('0), .out_valid(risk_out_valid), .out_accept(risk_accept),
      .out_reason(risk_reason), .killed, .position, .open_buy, .open_sell);

  localparam logic [2:0] IDLE = 3'd0, RUN = 3'd1, RISK = 3'd3, DONE = 3'd4;
  localparam logic [1:0] ACT_NONE = 2'd0, ACT_POST = 2'd1, ACT_CANCEL = 2'd2, ACT_MOVE = 2'd3;
  logic [2:0] state;
  logic [1:0] model;
  logic signed [7:0] fill, markout, head_fill, head_markout;
  logic signed [17:0] score;
  logic [1:0] action;
  logic [31:0] decision_cycle;
  // Same-cycle action: computed from the model outputs as they become valid.
  always_comb begin
    head_fill = model_fill[model];
    head_markout = model_markout[model];
    score = 18'(head_fill) * (18'(rebate_q) - 18'(head_markout));
    if (!protect_mode) action = score > 18'(threshold) ? ACT_POST : ACT_NONE;
    else if (head_fill > cancel_threshold) action = ACT_CANCEL;
    else if (head_fill > move_threshold) action = ACT_MOVE;
    else action = ACT_NONE;
  end
  assign busy = state != IDLE;

  always_ff @(posedge clk) begin
    model_start <= '0;
    risk_req <= 1'b0;
    record_valid <= 1'b0;
    if (book_rst) begin
      state <= IDLE;
      record_count <= '0;
    end else begin
      case (state)
        // A lost event leaves the book behind the feed, so stop deciding (fail
        // closed) exactly as an internal book fault does, until the next reset.
        IDLE: if (decision && !lost_event) begin
          for (int i = 0; i < FEATURES; i++)
            model_features[i*8 +: 8] <= quantize(raw[i], shifts[i*6 +: 6]);
          record_timestamp <= decision_timestamp;
          decision_cycle <= event_cycle;
          decision_price <= candidate_buy
              ? best_bid - (candidate_offset ? 32'd100 : 32'd0)
              : best_ask + (candidate_offset ? 32'd100 : 32'd0);
          model <= model_select == 2'd3 ? 2'd2 : model_select;
          model_start[model_select == 2'd3 ? 2'd2 : model_select] <= 1'b1;
          state <= RUN;
        end
        RUN: if (model_done[model]) begin
          fill <= head_fill;
          markout <= head_markout;
          record_action <= action;
          record_post <= action == ACT_POST || action == ACT_MOVE;
          if (action == ACT_POST || action == ACT_MOVE) begin
            risk_req <= 1'b1;
            if (action == ACT_MOVE)
              decision_price <= candidate_buy ? decision_price - 32'd100
                                              : decision_price + 32'd100;
            state <= RISK;
          end else begin
            record_accept <= action == ACT_CANCEL;   // a cancel is always allowed
            record_reason <= 8'd0;
            state <= DONE;
          end
        end
        RISK: if (risk_out_valid) begin
          record_accept <= risk_accept;
          record_reason <= risk_reason;
          state <= DONE;
        end
        DONE: begin
          record_valid <= 1'b1;
          record_features <= model_features;
          record_fill <= fill;
          record_markout <= markout;
          record_latency <= cycle - decision_cycle + 32'(LAST_BYTE_OFFSET);
          record_model <= model;
          record_count <= record_count + 32'd1;
          state <= IDLE;
        end
        default: state <= IDLE;
      endcase
    end
  end

`ifdef FORMAL
  // Local invariants of the decision state machine, checked (with the gate's
  // properties) by formal/itch_decision_props.sv: the risk request is issued
  // on entering RISK and answered the next cycle, and records leave in IDLE.
  logic f_past = 1'b0;
  always_ff @(posedge clk) f_past <= 1'b1;
  always_comb if (f_past && !book_rst) begin
    assert (state == IDLE || state == RUN || state == RISK || state == DONE);
    if (state != IDLE) assert (model != 2'd3);
    if (risk_req) assert (state == RISK && !risk_out_valid);
    if (risk_out_valid) assert (state == RISK);
    if (state == RISK) assert (risk_req || risk_out_valid);
    if (model_start != '0) assert (state == RUN);
    if (record_valid) assert (state == IDLE);
  end
`endif
endmodule

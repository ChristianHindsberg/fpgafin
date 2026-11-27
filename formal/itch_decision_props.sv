// Formal harness: decision-cycle bound of rtl/itch_decision_engine.sv.
//
// The engine and its risk gate are the committed RTL. The parser and book are
// replaced by the free-running stubs of formal/itch_stubs.sv, and the three
// model cores by the stub below: after a model_start pulse, model_done rises
// once, MODEL_DELAY cycles later (MODEL_DELAY = 0: after any delay from 1 to
// MAX_DELAY cycles, chosen freely). The stub raises every done bit; the engine
// reads only the bit of the channel it started, so that is the same stimulus
// for the engine as one done bit and keeps the induction short. Every other
// input (configuration, thresholds, kill/arm, model results) is free in every
// cycle; the only assumptions are the gate's (start in reset) and that
// max_position fits the 32-bit field eth_engine.sv writes it from.
//
// Proven, at the ports, for every decision the engine accepts (a model_start
// pulse; the tracker below follows it):
//   * no new decision starts while one is in flight, and busy is high exactly
//     from model_start to the cycle before record_valid;
//   * record_valid follows model_done by exactly 4 cycles when the action
//     goes through the risk gate (record_post: post or move) and exactly 2
//     when it does not (skip, keep, cancel). The verdict registers are final
//     in the DONE cycle, 3 cycles after model_done for a gated action (where
//     record_latency is sampled), and record_valid is raised one cycle later;
//   * hence every accepted decision produces exactly one record, at most
//     MODEL_DELAY + 4 (or MAX_DELAY + 4) cycles after model_start.
// A book reset (rst or book_reset, the 0x31 setup) aborts an in-flight
// decision without a record; the stub's pending result is dropped with it.
// Not covered: the real parser, book and cores (their latency is measured on
// the board), and model_done pulses caused by eth_engine's 0x10 requests on
// the shared model channels (not modelled here).
module itch_decision_props #(
    parameter int MODEL_DELAY = 3,
    parameter int MAX_DELAY = 2047,
    parameter int AGE_BITS = 12
) (
    input  logic clk,
    input  logic rst,
    input  logic book_reset,
    input  logic [15:0] locate,
    input  logic [31:0] ladder_base,
    input  logic candidate_buy,
    input  logic candidate_offset,
    input  logic [1:0] model_select,
    input  logic [47:0] spacing_ns,
    input  logic [47:0] open_exclusion_ns,
    input  logic [47:0] last_decision_ns,
    input  logic [7:0] maximum_spread_ticks,
    input  logic [119:0] shifts,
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
    input  logic in_valid,
    input  logic [7:0] in_data,
    input  logic in_first,
    input  logic in_last,
    input  logic [0:2][7:0] model_fill,
    input  logic [0:2][7:0] model_markout
);
  logic [2:0] model_start, model_done;
  logic [159:0] model_features, record_features;
  logic record_valid, record_post, record_accept, busy, book_fault, book_clearing, killed;
  logic [47:0] record_timestamp;
  logic signed [7:0] record_fill, record_markout;
  logic [1:0] record_action, record_model;
  logic [7:0] record_reason;
  logic [31:0] record_latency, record_count, parse_errors;

  itch_decision_engine #(.FEATURES(20)) dut (.*);

  always_comb assume (max_position[38:32] == '0);

  // Tracker and model stub. f_age: cycles since model_start; f_done_age:
  // cycles since model_done.
  localparam logic [AGE_BITS-1:0] AGE_MAX = '1;
  (* anyseq *) logic f_done_choice;
  logic f_busy, f_done_seen, f_done_now;
  logic [AGE_BITS-1:0] f_age, f_done_age;
  logic book_rst;
  assign book_rst = rst || book_reset;
  always_comb begin
    if (MODEL_DELAY == 0)
      f_done_now = f_busy && !f_done_seen
                && (f_done_choice || f_age == AGE_BITS'(MAX_DELAY));
    else f_done_now = f_busy && !f_done_seen && f_age == AGE_BITS'(MODEL_DELAY);
    model_done = f_done_now ? 3'b111 : 3'b000;
  end
  always_ff @(posedge clk) begin
    if (book_rst) begin
      f_busy <= 1'b0;
      f_done_seen <= 1'b0;
    end else if (model_start != '0) begin
      f_busy <= 1'b1;
      f_done_seen <= 1'b0;
      f_age <= AGE_BITS'(1);
    end else if (f_busy) begin
      if (record_valid) f_busy <= 1'b0;
      if (f_age != AGE_MAX) f_age <= f_age + 1'b1;
      if (f_done_now) begin
        f_done_seen <= 1'b1;
        f_done_age <= AGE_BITS'(1);
      end else if (f_done_seen && f_done_age != AGE_MAX) f_done_age <= f_done_age + 1'b1;
    end
  end

  logic f_past = 1'b0;
  always_ff @(posedge clk) f_past <= 1'b1;
  localparam int BOUND = (MODEL_DELAY == 0 ? MAX_DELAY : MODEL_DELAY) + 4;
  always_comb if (f_past && !book_rst) begin
    assert ($onehot0(model_start));
    if (model_start != '0) assert (!f_busy);
    assert (busy == (model_start != '0 || (f_busy && !record_valid)));
    // The model stub answers within its delay.
    if (f_busy && !f_done_seen) assert (int'(f_age) <= BOUND - 4);
    // model_done to record_valid: exactly 4 cycles through the gate, else 2.
    if (f_busy && f_done_seen) assert (int'(f_done_age) <= (record_post ? 4 : 2));
    if (record_valid) begin
      assert (f_busy && f_done_seen);
      assert (int'(f_done_age) == (record_post ? 4 : 2));
      assert (int'(f_age) <= BOUND);
      if (MODEL_DELAY != 0) assert (int'(f_age) == MODEL_DELAY + (record_post ? 4 : 2));
    end
  end

  // Not vacuous: gated and ungated records, and a gated record the gate
  // accepted, are all reachable.
  always_comb if (f_past && !book_rst) begin
    cover (record_valid && record_post);
    cover (record_valid && !record_post);
    cover (record_valid && record_post && record_accept);
  end
endmodule

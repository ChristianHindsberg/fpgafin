// Pre-trade risk gate for hypothetical or live order requests.
//
// Every request is answered one cycle later with accept or a reject reason.
// The gate keeps its own position and open-order accounting, so the limit it
// enforces is on worst-case exposure, not on a flag supplied by the host:
//
//   long  exposure = position + open_buy   <= MAX_POSITION
//   short exposure = open_sell - position  <= MAX_POSITION
//
// Fills move shares from open to position; cancels remove open shares. The
// kill switch latches on reset and on kill_in and is cleared only by an arm
// pulse while kill_in is low, so the gate fails safe. A token bucket bounds
// the order rate: at most RATE_BURST orders back to back, refilled by one
// token every RATE_PERIOD cycles. Formal properties live under `ifdef FORMAL
// and are checked by formal/run_formal.py (BMC and k-induction).

module risk_gate #(
    parameter int SHARE_BITS = 32,
    parameter int PRICE_BITS = 32,
    parameter int POSITION_BITS = 40,
    parameter int TOKEN_BITS = 8,
    parameter int RATE_BURST = 4,
    parameter int RATE_PERIOD = 100
) (
    input  logic clk,
    input  logic rst,
    // configuration, held stable while the gate is armed
    input  logic [SHARE_BITS-1:0] max_order_shares,
    input  logic [POSITION_BITS-2:0] max_position,
    input  logic [SHARE_BITS+PRICE_BITS-1:0] max_notional,
    input  logic [PRICE_BITS-1:0] reference_price,
    input  logic [PRICE_BITS-1:0] price_band,
    input  logic kill_in,
    input  logic arm,
    // order request
    input  logic req_valid,
    input  logic req_buy,
    input  logic [SHARE_BITS-1:0] req_shares,
    input  logic [PRICE_BITS-1:0] req_price,
    // execution reports for previously accepted orders
    input  logic fill_valid,
    input  logic fill_buy,
    input  logic [SHARE_BITS-1:0] fill_shares,
    input  logic cancel_valid,
    input  logic cancel_buy,
    input  logic [SHARE_BITS-1:0] cancel_shares,
    // decision, one cycle after the request
    output logic out_valid,
    output logic out_accept,
    output logic [7:0] out_reason,
    output logic killed,
    output logic signed [POSITION_BITS-1:0] position,
    output logic [POSITION_BITS-1:0] open_buy,
    output logic [POSITION_BITS-1:0] open_sell
);
  localparam logic [7:0] REASON_NONE = 8'd0;
  localparam logic [7:0] REASON_KILLED = 8'd1;
  localparam logic [7:0] REASON_SIZE = 8'd2;
  localparam logic [7:0] REASON_NOTIONAL = 8'd3;
  localparam logic [7:0] REASON_PRICE_BAND = 8'd4;
  localparam logic [7:0] REASON_POSITION = 8'd5;
  localparam logic [7:0] REASON_RATE = 8'd6;
  localparam int TIMER_BITS = $clog2(RATE_PERIOD + 1);

  logic [TOKEN_BITS-1:0] tokens;
  logic [TIMER_BITS-1:0] refill_timer;

  // Worst-case exposures are signed registers updated incrementally: a long
  // book has negative short exposure and vice versa. Checks extend by one bit
  // so adding a request cannot wrap.
  logic signed [POSITION_BITS-1:0] long_exposure, short_exposure;
  logic signed [POSITION_BITS:0] long_after, short_after, limit_wide;
  logic [SHARE_BITS+PRICE_BITS-1:0] notional;
  logic [PRICE_BITS:0] distance;
  logic size_ok, notional_ok, band_ok, position_ok, rate_ok, accept;
  logic [7:0] reason;

  always_comb begin
    limit_wide = $signed({2'b00, max_position});
    long_after = $signed({long_exposure[POSITION_BITS-1], long_exposure})
               + (req_buy ? $signed({1'b0, (POSITION_BITS)'(req_shares)}) : '0);
    short_after = $signed({short_exposure[POSITION_BITS-1], short_exposure})
                + (req_buy ? '0 : $signed({1'b0, (POSITION_BITS)'(req_shares)}));
    notional = (SHARE_BITS+PRICE_BITS)'(req_shares) * (SHARE_BITS+PRICE_BITS)'(req_price);
    distance = req_price >= reference_price ? {1'b0, req_price - reference_price}
                                            : {1'b0, reference_price - req_price};
    size_ok = req_shares != '0 && req_shares <= max_order_shares;
    notional_ok = notional <= max_notional;
    band_ok = distance <= {1'b0, price_band};
    position_ok = long_after <= limit_wide && short_after <= limit_wide;
    rate_ok = tokens != '0;
    if (killed) reason = REASON_KILLED;
    else if (!size_ok) reason = REASON_SIZE;
    else if (!notional_ok) reason = REASON_NOTIONAL;
    else if (!band_ok) reason = REASON_PRICE_BAND;
    else if (!position_ok) reason = REASON_POSITION;
    else if (!rate_ok) reason = REASON_RATE;
    else reason = REASON_NONE;
    accept = req_valid && reason == REASON_NONE;
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      killed <= 1'b1;
      position <= '0;
      long_exposure <= '0;
      short_exposure <= '0;
      open_buy <= '0;
      open_sell <= '0;
      tokens <= TOKEN_BITS'(RATE_BURST);
      refill_timer <= '0;
      out_valid <= 1'b0;
      out_accept <= 1'b0;
      out_reason <= REASON_KILLED;
    end else begin
      if (kill_in) killed <= 1'b1;
      else if (arm) killed <= 1'b0;

      // Accounting: request, fill, and cancel can all happen in one cycle.
      open_buy <= open_buy
                + ((accept && req_buy) ? POSITION_BITS'(req_shares) : '0)
                - ((fill_valid && fill_buy) ? POSITION_BITS'(fill_shares) : '0)
                - ((cancel_valid && cancel_buy) ? POSITION_BITS'(cancel_shares) : '0);
      open_sell <= open_sell
                 + ((accept && !req_buy) ? POSITION_BITS'(req_shares) : '0)
                 - ((fill_valid && !fill_buy) ? POSITION_BITS'(fill_shares) : '0)
                 - ((cancel_valid && !cancel_buy) ? POSITION_BITS'(cancel_shares) : '0);
      if (fill_valid)
        position <= fill_buy ? position + POSITION_BITS'(fill_shares)
                             : position - POSITION_BITS'(fill_shares);
      // long = position + open_buy; short = open_sell - position. A buy fill
      // moves shares from open_buy to position (long unchanged), so only
      // sell-side reports reduce long exposure and buy-side reports short.
      long_exposure <= long_exposure
                     + ((accept && req_buy) ? POSITION_BITS'(req_shares) : '0)
                     - ((fill_valid && !fill_buy) ? POSITION_BITS'(fill_shares) : '0)
                     - ((cancel_valid && cancel_buy) ? POSITION_BITS'(cancel_shares) : '0);
      short_exposure <= short_exposure
                      + ((accept && !req_buy) ? POSITION_BITS'(req_shares) : '0)
                      - ((fill_valid && fill_buy) ? POSITION_BITS'(fill_shares) : '0)
                      - ((cancel_valid && !cancel_buy) ? POSITION_BITS'(cancel_shares) : '0);

      // Token bucket.
      if (refill_timer == TIMER_BITS'(RATE_PERIOD - 1)) refill_timer <= '0;
      else refill_timer <= refill_timer + 1'b1;
      if (refill_timer == TIMER_BITS'(RATE_PERIOD - 1)) begin
        if (accept) tokens <= tokens;
        else if (tokens < TOKEN_BITS'(RATE_BURST)) tokens <= tokens + 1'b1;
      end else if (accept) tokens <= tokens - 1'b1;

      out_valid <= req_valid;
      out_accept <= accept;
      out_reason <= req_valid ? reason : REASON_NONE;
    end
  end

`ifdef FORMAL
  // ---------------------------------------------------------------------
  // Environment: start in reset; configuration constant; reports never
  // exceed what is open on that side (the venue cannot fill or cancel
  // shares we never sent).
  //
  // With RISK_GATE_COMPOSED defined (formal/run_formal.py jobs that embed the
  // gate in a design), nothing is assumed about the configuration or the
  // reports: the report bound becomes an assertion the enclosing design must
  // satisfy, the configuration may change every cycle, and the exposure
  // bounds are checked against the largest allowed limit, F_CAP, instead of
  // the current max_position (which an enclosing design can lower at any time).
  logic f_past = 1'b0;
  always_ff @(posedge clk) f_past <= 1'b1;
  always_comb if (!f_past) assume (rst);
  localparam logic [POSITION_BITS-2:0] F_CAP =
      ((POSITION_BITS-1)'(1) << (POSITION_BITS - 3)) - (POSITION_BITS-1)'(1);
  logic [POSITION_BITS-1:0] f_buy_out, f_sell_out;
  always_comb begin
    f_buy_out = ((fill_valid && fill_buy) ? POSITION_BITS'(fill_shares) : '0)
              + ((cancel_valid && cancel_buy) ? POSITION_BITS'(cancel_shares) : '0);
    f_sell_out = ((fill_valid && !fill_buy) ? POSITION_BITS'(fill_shares) : '0)
               + ((cancel_valid && !cancel_buy) ? POSITION_BITS'(cancel_shares) : '0);
  end
  logic [POSITION_BITS-2:0] f_limit;
`ifdef RISK_GATE_COMPOSED
  assign f_limit = F_CAP;
  always_comb if (f_past && !rst) begin
    assert (f_buy_out <= open_buy);
    assert (f_sell_out <= open_sell);
    assert (max_position <= F_CAP);
  end
`ifdef RISK_GATE_COVER_REPORTS
  // Not vacuous (designs that send reports): reports of nonzero size reach
  // the gate on both sides.
  always_comb if (f_past && !rst) begin
    cover (fill_valid && fill_buy && fill_shares != '0);
    cover (cancel_valid && !cancel_buy && cancel_shares != '0);
  end
`endif
`else
  assign f_limit = max_position;
  (* anyconst *) logic [SHARE_BITS-1:0] f_max_order_shares;
  (* anyconst *) logic [POSITION_BITS-2:0] f_max_position;
  (* anyconst *) logic [SHARE_BITS+PRICE_BITS-1:0] f_max_notional;
  (* anyconst *) logic [PRICE_BITS-1:0] f_reference_price;
  (* anyconst *) logic [PRICE_BITS-1:0] f_price_band;
  always_comb begin
    assume (max_order_shares == f_max_order_shares);
    assume (max_position == f_max_position);
    assume (max_notional == f_max_notional);
    assume (reference_price == f_reference_price);
    assume (price_band == f_price_band);
  end
  always_comb begin
    assume (f_buy_out <= open_buy);
    assume (f_sell_out <= open_sell);
    assume (max_position < (POSITION_BITS-1)'(1) << (POSITION_BITS - 3));
    assume (max_order_shares < (SHARE_BITS)'(1) << (SHARE_BITS - 2));
  end
`endif

  // The exposure registers equal their definitions (modular identities) and
  // stay within the limit in every reachable state (f_limit is max_position,
  // or F_CAP in composed mode).
  always_comb if (f_past && !rst) begin
    assert (long_exposure == POSITION_BITS'(position) + open_buy);
    assert (short_exposure == open_sell - POSITION_BITS'(position));
    assert (long_exposure <= $signed({1'b0, f_limit}));
    assert (short_exposure <= $signed({1'b0, f_limit}));
    assert (long_exposure >= -$signed({1'b0, f_limit}));
    assert (short_exposure >= -$signed({1'b0, f_limit}));
    assert (long_exposure + short_exposure == POSITION_BITS'(open_buy + open_sell));
    assert (open_buy <= POSITION_BITS'(f_limit) << 1);
    assert (open_sell <= POSITION_BITS'(f_limit) << 1);
    assert (tokens <= TOKEN_BITS'(RATE_BURST));
    assert (refill_timer < TIMER_BITS'(RATE_PERIOD));
  end
  // Position never leaves [-max_position, max_position]: position is at most
  // the long exposure and at least minus the short exposure.
  always_comb if (f_past && !rst) begin
    assert (position <= $signed({1'b0, f_limit}));
    assert (-position <= $signed({1'b0, f_limit}));
  end
  // Nothing is accepted while killed, and an accepted order obeyed every limit.
  always_ff @(posedge clk) if (f_past && !$past(rst) && out_accept) begin
    assert (!$past(killed));
    assert ($past(req_shares) <= $past(max_order_shares) && $past(req_shares) != 0);
    assert ($past(notional) <= $past(max_notional));
    assert ($past(distance) <= {1'b0, $past(price_band)});
    assert ($past(tokens) != 0);
    // The worst-case exposure after the order (position + open shares, by the
    // identities above) was within the max_position in force when it was
    // accepted; with a changing configuration this is the exposure guarantee.
    assert ($past(long_after) <= $past(limit_wide) && $past(short_after) <= $past(limit_wide));
  end
  // Reset fails safe: the cycle after reset the gate is killed and silent.
  always_ff @(posedge clk) if (f_past && $past(rst)) begin
    assert (killed);
    assert (!out_accept);
  end
  // The kill switch latches: it clears only through arm with kill_in low.
  always_ff @(posedge clk) if (f_past && !rst && $past(killed) && !$past(rst)) begin
    if (!killed) assert ($past(arm) && !$past(kill_in));
  end

  // Rate, counter form: no more than RATE_BURST + 1 accepts in any window of
  // RATE_PERIOD consecutive cycles after reset. The window start is a free
  // input (f_win_start), so every window is the counted one in some trace and
  // a proof for all traces is a proof for all windows. f_win_count is the
  // number of accepts in the f_win_age cycles counted so far (1..RATE_PERIOD)
  // and f_win_t0 the refill timer in the first of them. Exactly one refill
  // tick (timer == RATE_PERIOD - 1) falls in any RATE_PERIOD consecutive
  // cycles; it has been counted once f_win_t0 + f_win_age >= RATE_PERIOD.
  // The invariant  count + tokens <= RATE_BURST + ticks counted  is inductive
  // in one step whatever RATE_PERIOD is, and with tokens >= 0 gives the bound.
  // A reset ends the window, as it clears the sliding window below.
  (* anyseq *) logic f_win_start;
  logic f_win_active;
  logic [TIMER_BITS-1:0] f_win_t0;
  logic [TIMER_BITS:0] f_win_age;
  logic [TOKEN_BITS:0] f_win_count;
  always_ff @(posedge clk) begin
    if (rst) f_win_active <= 1'b0;
    else if (f_win_active && f_win_age != (TIMER_BITS+1)'(RATE_PERIOD)) begin
      f_win_age <= f_win_age + 1'b1;
      f_win_count <= f_win_count + (TOKEN_BITS+1)'(accept);
    end else if (f_win_start) begin
      f_win_active <= 1'b1;
      f_win_t0 <= refill_timer;
      f_win_age <= (TIMER_BITS+1)'(1);
      f_win_count <= (TOKEN_BITS+1)'(accept);
    end else f_win_active <= 1'b0;
  end
  int f_win_phase, f_win_now, f_win_ticks;
  always_comb begin
    f_win_phase = int'(f_win_t0) + int'(f_win_age);
    f_win_now = f_win_phase >= RATE_PERIOD ? f_win_phase - RATE_PERIOD : f_win_phase;
    f_win_ticks = f_win_phase >= RATE_PERIOD ? 1 : 0;
  end
  always_comb if (f_past && !rst && f_win_active) begin
    assert (f_win_age >= (TIMER_BITS+1)'(1));
    assert (f_win_age <= (TIMER_BITS+1)'(RATE_PERIOD));
    assert (f_win_t0 < TIMER_BITS'(RATE_PERIOD));
    assert (int'(refill_timer) == f_win_now);
    assert (int'(f_win_count) + int'(tokens) <= RATE_BURST + f_win_ticks);
    assert (int'(f_win_count) <= RATE_BURST + 1);
  end
  // Not vacuous (short windows only, so the cover fits the cover depth): a
  // full window can hold RATE_BURST + 1 accepts, so the bound is tight.
  generate
    if (RATE_PERIOD + RATE_BURST <= 8) begin : g_f_window_cover
      always_comb if (f_past && !rst)
        cover (f_win_active && f_win_age == (TIMER_BITS+1)'(RATE_PERIOD)
               && int'(f_win_count) == RATE_BURST + 1);
    end
  endgenerate

  // Rate, sliding-window form (the original property), kept where the
  // RATE_PERIOD-bit shift register is small enough for the yosys front end.
  generate
    if (RATE_PERIOD <= 64) begin : g_f_window
      logic [RATE_PERIOD-1:0] f_window;
      always_ff @(posedge clk) begin
        if (rst) f_window <= '0;
        else f_window <= {f_window[RATE_PERIOD-2:0], accept};
      end
      always_comb if (f_past && !rst) assert ($countones(f_window) <= RATE_BURST + 1);
    end
  endgenerate
`endif
endmodule

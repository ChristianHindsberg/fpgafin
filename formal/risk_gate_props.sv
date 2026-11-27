// Formal wrapper for rtl/risk_gate.sv: limit properties checked from the ports.
//
// The wrapper recomputes the notional and price-band checks in arithmetic that
// shares nothing with the RTL (wider, signed, written out), registers the
// request and configuration, and checks the verdict one cycle later:
//   * an accepted order had shares*price <= max_notional (exact, no wrap),
//   * an accepted order had |price - reference| <= price_band,
//   * the verdict is valid exactly one cycle after the request (fixed latency),
//   * completeness: a request that violates the notional or band limit (and
//     is not stopped by a higher-priority check) is rejected with that reason.
// The environment assumptions (constant configuration, start in reset, reports
// never exceed open orders) are those inside risk_gate.sv under `ifdef FORMAL.
module risk_gate_props #(
    parameter int SHARE_BITS = 32,
    parameter int PRICE_BITS = 32,
    parameter int POSITION_BITS = 40,
    parameter int TOKEN_BITS = 8,
    parameter int RATE_BURST = 4,
    parameter int RATE_PERIOD = 100
) (
    input  logic clk,
    input  logic rst,
    input  logic [SHARE_BITS-1:0] max_order_shares,
    input  logic [POSITION_BITS-2:0] max_position,
    input  logic [SHARE_BITS+PRICE_BITS-1:0] max_notional,
    input  logic [PRICE_BITS-1:0] reference_price,
    input  logic [PRICE_BITS-1:0] price_band,
    input  logic kill_in,
    input  logic arm,
    input  logic req_valid,
    input  logic req_buy,
    input  logic [SHARE_BITS-1:0] req_shares,
    input  logic [PRICE_BITS-1:0] req_price,
    input  logic fill_valid,
    input  logic fill_buy,
    input  logic [SHARE_BITS-1:0] fill_shares,
    input  logic cancel_valid,
    input  logic cancel_buy,
    input  logic [SHARE_BITS-1:0] cancel_shares
);
  logic out_valid, out_accept, killed;
  logic [7:0] out_reason;
  logic signed [POSITION_BITS-1:0] position;
  logic [POSITION_BITS-1:0] open_buy, open_sell;

  risk_gate #(
      .SHARE_BITS(SHARE_BITS), .PRICE_BITS(PRICE_BITS), .POSITION_BITS(POSITION_BITS),
      .TOKEN_BITS(TOKEN_BITS), .RATE_BURST(RATE_BURST), .RATE_PERIOD(RATE_PERIOD)
  ) dut (.*);

  localparam int WIDE = 2 * (SHARE_BITS + PRICE_BITS) + 2;

  // Previous-cycle request, configuration, and killed state.
  logic w_past = 1'b0;
  logic p_rst, p_valid, p_killed;
  logic [SHARE_BITS-1:0] p_shares, p_max_order;
  logic [PRICE_BITS-1:0] p_price, p_ref, p_band;
  logic [SHARE_BITS+PRICE_BITS-1:0] p_max_notional;
  always_ff @(posedge clk) begin
    w_past <= 1'b1;
    p_rst <= rst;
    p_valid <= req_valid;
    p_killed <= killed;
    p_shares <= req_shares;
    p_price <= req_price;
    p_max_order <= max_order_shares;
    p_max_notional <= max_notional;
    p_ref <= reference_price;
    p_band <= price_band;
  end

  logic [WIDE-1:0] w_product, w_limit;
  logic signed [PRICE_BITS+1:0] w_diff, w_abs;
  logic w_size_ok, w_notional_bad, w_band_bad;
  always_comb begin
    w_product = WIDE'(p_shares) * WIDE'(p_price);
    w_limit = WIDE'(p_max_notional);
    w_diff = $signed({2'b00, p_price}) - $signed({2'b00, p_ref});
    w_abs = w_diff < 0 ? -w_diff : w_diff;
    w_size_ok = p_shares != '0 && p_shares <= p_max_order;
    w_notional_bad = w_product > w_limit;
    w_band_bad = w_abs > $signed({2'b00, p_band});
  end

  always_comb if (w_past && !p_rst) begin
    // Fixed latency: the verdict valid flag is the request valid flag, one cycle later.
    assert (out_valid == p_valid);
    if (out_accept) begin
      assert (p_valid);
      assert (w_product <= w_limit);
      assert (w_abs <= $signed({2'b00, p_band}));
    end
    if (p_valid && !p_killed && w_size_ok && w_notional_bad) begin
      assert (!out_accept);
      assert (out_reason == 8'd3);
    end
    if (p_valid && !p_killed && w_size_ok && !w_notional_bad && w_band_bad) begin
      assert (!out_accept);
      assert (out_reason == 8'd4);
    end
  end

  // Not vacuous: the gate can accept, and can reject on each of the new reasons.
  always_comb if (w_past && !p_rst) begin
    cover (out_accept);
    cover (out_valid && out_reason == 8'd3);
    cover (out_valid && out_reason == 8'd4);
  end
endmodule

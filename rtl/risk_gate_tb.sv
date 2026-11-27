// Directed simulation of risk_gate: every reject reason, exposure accounting
// through fills and cancels, the token bucket, and the latched kill switch.
module risk_gate_tb;
  logic clk = 0, rst = 1;
  logic [31:0] max_order_shares = 500;
  logic [38:0] max_position = 1000;
  logic [63:0] max_notional = 64'd50_000_000;      // $5,000 in price(4) * shares
  logic [31:0] reference_price = 100_000, price_band = 1_000;
  logic kill_in = 0, arm = 0;
  logic req_valid = 0, req_buy = 0;
  logic [31:0] req_shares = 0, req_price = 0;
  logic fill_valid = 0, fill_buy = 0, cancel_valid = 0, cancel_buy = 0;
  logic [31:0] fill_shares = 0, cancel_shares = 0;
  logic out_valid, out_accept, killed;
  logic [7:0] out_reason;
  logic signed [39:0] position;
  logic [39:0] open_buy, open_sell;

  risk_gate #(.RATE_BURST(3), .RATE_PERIOD(200)) dut (.*);
  always #5 clk = ~clk;

  task automatic request(input logic buy, input int shares, input int price,
                         input logic expect_accept, input int expect_reason);
    @(negedge clk);
    req_valid = 1; req_buy = buy; req_shares = shares; req_price = price;
    @(negedge clk);
    req_valid = 0;
    if (!out_valid || out_accept !== expect_accept || out_reason !== expect_reason)
      $fatal(1, "request buy=%0d shares=%0d price=%0d: accept=%0d reason=%0d", buy, shares,
             price, out_accept, out_reason);
  endtask

  task automatic report(input logic is_fill, input logic buy, input int shares);
    @(negedge clk);
    if (is_fill) begin fill_valid = 1; fill_buy = buy; fill_shares = shares; end
    else begin cancel_valid = 1; cancel_buy = buy; cancel_shares = shares; end
    @(negedge clk);
    fill_valid = 0; cancel_valid = 0;
  endtask

  initial begin
    repeat (3) @(negedge clk);
    rst = 0;
    if (!killed) $fatal(1, "gate must start killed");
    request(1, 100, 100_000, 0, 1);                 // killed
    @(negedge clk); arm = 1; @(negedge clk); arm = 0;
    if (killed) $fatal(1, "arm did not clear kill");
    request(1, 0, 100_000, 0, 2);                   // zero size
    request(1, 600, 100_000, 0, 2);                 // above max size
    request(1, 500, 100_000, 1, 0);                 // 500 * $10 = $5,000: at the limit
    request(1, 500, 101_001, 0, 3);                 // notional above limit
    request(0, 100, 98_999, 0, 4);                  // outside the price band
    request(1, 400, 100_000, 1, 0);                 // long exposure 900
    request(1, 200, 100_000, 0, 5);                 // would make long exposure 1100
    if (open_buy != 900 || position != 0) $fatal(1, "open %0d position %0d", open_buy, position);
    report(1, 1, 500);                              // buy fill: position 500, open 400
    report(0, 1, 400);                              // cancel the rest of the buys
    if (position != 500 || open_buy != 0) $fatal(1, "after fill/cancel %0d %0d", position, open_buy);
    // Short exposure = open_sell - position = -500 + sells; 1,500 shares allowed.
    repeat (700) @(negedge clk);                     // refill the token bucket
    request(0, 500, 100_000, 1, 0);
    request(0, 500, 100_000, 1, 0);
    request(0, 500, 100_000, 1, 0);                 // short exposure 1000
    request(0, 100, 100_000, 0, 5);                 // 1100 > 1000 (checked before rate)
    report(1, 0, 500);                              // sell fill: position 0
    report(0, 0, 1000);
    if (position != 0 || open_sell != 0) $fatal(1, "flat failed %0d %0d", position, open_sell);
    // Rate: the bucket holds three tokens; a fourth back-to-back order waits.
    repeat (700) @(negedge clk);
    request(1, 10, 100_000, 1, 0);
    request(1, 10, 100_000, 1, 0);
    request(1, 10, 100_000, 1, 0);
    request(1, 10, 100_000, 0, 6);
    // Kill latches until arm with kill_in low.
    @(negedge clk); kill_in = 1; @(negedge clk); kill_in = 0;
    request(1, 10, 100_000, 0, 1);
    @(negedge clk); arm = 1; kill_in = 1; @(negedge clk); arm = 0; kill_in = 0;
    if (!killed) $fatal(1, "arm while kill_in is high must not clear the kill");
    @(negedge clk); arm = 1; @(negedge clk); arm = 0;
    if (killed) $fatal(1, "arm did not clear the kill");
    rst = 1; @(negedge clk); rst = 0;
    if (!killed || position != 0 || open_buy != 0) $fatal(1, "reset is not fail-safe");
    $display("PASS risk_gate_tb");
    $finish;
  end
endmodule

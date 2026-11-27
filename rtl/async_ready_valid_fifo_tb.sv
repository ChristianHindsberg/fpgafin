module async_ready_valid_fifo_tb;
  localparam int TOTAL = 173;
  logic in_clk = 0, out_clk = 0, arst_n = 0;
  logic in_valid = 0, in_ready;
  logic [15:0] in_data = 0;
  logic out_valid, out_ready = 0;
  logic [15:0] out_data;
  integer sent = 0, received = 0, out_cycles = 0;
  logic [15:0] held_data;
  logic held_valid = 0;
  logic run_stream = 0;
  logic saw_full = 0, saw_empty = 0, saw_stall = 0;

  // Unrelated periods deliberately make pointer crossings sweep in phase.
  always #3.5 in_clk = ~in_clk;
  always #5.5 out_clk = ~out_clk;

  async_ready_valid_fifo #(.WIDTH(16), .DEPTH(8)) dut (.*);

  // A continuous producer naturally exercises bursts and full backpressure;
  // sent changes only on an actual source-domain handshake, so the payload is
  // retained while ready is low.
  always_comb begin
    in_valid = run_stream && sent < TOTAL;
    in_data = 16'h4000 + sent;
  end

  always @(posedge in_clk or negedge arst_n) begin
    if (!arst_n) begin
      sent <= 0;
      saw_full <= 0;
    end else if (in_valid && in_ready) begin
        sent <= sent + 1;
    end else if (run_stream && !in_ready) begin
        saw_full <= 1;
    end
  end

  // Consumer creates stalls longer than either clock period and checks every
  // accepted word against the source acceptance order.
  always @(posedge out_clk or negedge arst_n) begin
    if (!arst_n) begin
      received = 0;
      held_valid = 0;
      saw_empty = 0;
      saw_stall = 0;
    end else begin
      if (held_valid && out_data !== held_data)
        $fatal(1, "output payload changed while stalled");
      if (run_stream && out_valid && out_ready) begin
        if (out_data !== 16'h4000 + received)
          $fatal(1, "FIFO order mismatch index=%0d got=%h", received, out_data);
        received = received + 1;
      end
      held_valid = out_valid && !out_ready;
      held_data = out_data;
      if (run_stream && !out_valid) saw_empty = 1;
      if (out_valid && !out_ready) saw_stall = 1;
    end
  end

  always @(negedge out_clk) begin
    if (!arst_n) begin
      out_ready = 0;
      out_cycles = 0;
    end else begin
      out_cycles = out_cycles + 1;
      out_ready = (out_cycles % 11) < 6;
    end
  end

  initial begin
    // Assertion is asynchronous; neither interface may advertise availability.
    #2;
    if (in_ready || out_valid) $fatal(1, "interface active during reset");
    #15 arst_n = 1; run_stream = 1;

    wait (received == TOTAL);
    run_stream = 0;
    repeat (5) @(posedge out_clk);
    if (sent != TOTAL || out_valid || !saw_full || !saw_empty || !saw_stall)
      $fatal(1, "drain mismatch sent=%0d received=%0d", sent, received);

    // Put an unread word in the FIFO, then reset after pointer wrap and with
    // unrelated clock phases.  Reset must flush it before fresh traffic.
    force out_ready = 1'b0;
    force in_valid = 1'b1;
    force in_data = 16'hdead;
    wait (in_ready);
    @(posedge in_clk); #1;
    release in_valid;
    release in_data;
    wait (out_valid);

    @(negedge in_clk); arst_n = 0;
    #1;
    if (in_ready || out_valid) $fatal(1, "asynchronous reset did not quiesce ports");
    #9 arst_n = 1; release out_ready;
    repeat (5) @(posedge in_clk);
    repeat (5) @(posedge out_clk);
    force in_valid = 1'b1;
    force in_data = 16'hbeef;
    wait (in_ready);
    @(posedge in_clk); #1;
    release in_valid;
    release in_data;
    force out_ready = 1'b1;
    wait (out_valid);
    if (out_data !== 16'hbeef) $fatal(1, "post-reset payload mismatch");
    @(posedge out_clk); #1;
    release out_ready;

    $display("ASYNC_READY_VALID_FIFO_PASS");
    $finish;
  end

  initial begin
    #100000 $fatal(1, "timeout sent=%0d received=%0d", sent, received);
  end
endmodule

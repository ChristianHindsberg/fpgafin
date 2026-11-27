// Clock-domain bridge between the Ethernet side (50 MHz RMII reference) and
// itch_system_core on its own clock (a separate 50 MHz MMCM output on the
// board; 25 MHz until 2026-10-09).
//
// Reset: both FIFOs share one asynchronous reset, driven from a network-domain
// flop (never from logic) and asserted by the network reset or by the core
// reset after a two-flop synchronizer into the network domain. Each FIFO
// synchronizes the release into its own two domains.
//
// Receive: every UDP payload byte, with its first/last flags, crosses in an
// async FIFO. The network side cannot stall, so a byte that finds the FIFO
// full is dropped and latches ``rx_overflow``; the rest of that frame is then
// dropped too, so the core sees a truncated payload without its last byte and
// never one with a hole in it. Both the request parser and the ITCH parser
// restart on the next ``payload_first``. The core drains one byte per core
// cycle and bytes arrive at most one per four network cycles, so the FIFO
// never holds more than a few bytes and overflow is a fault indicator only.
//
// Transmit: the core exposes a reply as tx_start/tx_length and random access
// through tx_index -> tx_byte. On the core side the bridge walks the reply
// into a second async FIFO (holding tx_busy until done). On the network side
// it collects one reply into a 128-byte buffer, then starts udp_tx, which
// reads the buffer through its own payload index, and waits for it to finish
// before accepting the next reply. udp_tx addresses the reply to the sender
// of the most recent accepted frame, so the design serves one host at a time:
// a frame from a second host that arrives before a reply is sent redirects it.
module eth_core_bridge (
    input  logic net_clk,
    input  logic net_rst,
    input  logic core_clk,
    input  logic core_rst,
    // network side: from udp_rx
    input  logic rx_valid,
    input  logic [7:0] rx_data,
    input  logic rx_first,
    input  logic rx_last,
    output logic rx_overflow,
    // network side: to udp_tx
    output logic net_tx_start,
    output logic [6:0] net_tx_length,
    input  logic [6:0] net_tx_index,
    output logic [7:0] net_tx_byte,
    input  logic net_tx_busy,
    // core side: to itch_system_core
    output logic core_payload_valid,
    output logic [7:0] core_payload_data,
    output logic core_payload_first,
    output logic core_payload_last,
    input  logic core_tx_start,
    input  logic [6:0] core_tx_length,
    output logic [6:0] core_tx_index,
    input  logic [7:0] core_tx_byte,
    output logic core_tx_busy
);
  // -------------------------------------------------------------------- reset
  (* ASYNC_REG = "TRUE" *) logic [1:0] core_rst_sync;   // core reset in the network domain
  always_ff @(posedge net_clk) core_rst_sync <= {core_rst_sync[0], core_rst};
  logic fifo_arst_n;
  always_ff @(posedge net_clk) fifo_arst_n <= !(net_rst || core_rst_sync[1]);

  // ------------------------------------------------------------------ receive
  logic rx_ready, rx_dropping;
  logic rx_push;
  assign rx_push = rx_valid && (rx_first || !rx_dropping);
  async_ready_valid_fifo #(.WIDTH(10), .DEPTH(16)) rx_fifo (
      .in_clk(net_clk), .out_clk(core_clk), .arst_n(fifo_arst_n),
      .in_valid(rx_push), .in_ready(rx_ready), .in_data({rx_first, rx_last, rx_data}),
      .out_valid(core_payload_valid), .out_ready(1'b1),
      .out_data({core_payload_first, core_payload_last, core_payload_data}));

  always_ff @(posedge net_clk) begin
    if (net_rst) begin
      rx_overflow <= 1'b0;
      rx_dropping <= 1'b0;
    end else if (rx_valid) begin
      if (rx_push && !rx_ready) begin
        rx_overflow <= 1'b1;
        rx_dropping <= !rx_last;
      end else if (rx_push || rx_last) begin
        rx_dropping <= 1'b0;
      end
    end
  end

  // ------------------------------------------------- transmit, core side
  logic walking;
  logic [6:0] walk_length;
  logic reply_ready;
  assign core_tx_busy = walking;
  always_ff @(posedge core_clk) begin
    if (core_rst) begin
      walking <= 1'b0;
      core_tx_index <= '0;
    end else if (!walking) begin
      if (core_tx_start) begin
        walking <= 1'b1;
        walk_length <= core_tx_length;
        core_tx_index <= '0;
      end
    end else if (reply_ready) begin
      if (core_tx_index + 7'd1 == walk_length) walking <= 1'b0;
      core_tx_index <= core_tx_index + 7'd1;
    end
  end

  logic reply_valid, reply_last;
  logic [7:0] reply_byte;
  logic reply_take;
  async_ready_valid_fifo #(.WIDTH(9), .DEPTH(16)) tx_fifo (
      .in_clk(core_clk), .out_clk(net_clk), .arst_n(fifo_arst_n),
      .in_valid(walking), .in_ready(reply_ready),
      .in_data({core_tx_index + 7'd1 == walk_length, core_tx_byte}),
      .out_valid(reply_valid), .out_ready(reply_take), .out_data({reply_last, reply_byte}));

  // ---------------------------------------------- transmit, network side
  typedef enum logic [1:0] {COLLECT, SEND, HOLD, DRAIN} send_state_t;
  send_state_t send_state;
  logic [7:0] buffer [0:127];
  logic [6:0] collected;
  assign reply_take = send_state == COLLECT;
  assign net_tx_byte = buffer[net_tx_index];
  // The buffer write has its own block, with no reset, so it infers LUTRAM.
  always_ff @(posedge net_clk) begin
    if (reply_take && reply_valid) buffer[collected] <= reply_byte;
  end
  always_ff @(posedge net_clk) begin
    net_tx_start <= 1'b0;
    if (net_rst || core_rst_sync[1]) begin   // whenever the FIFOs are flushed
      send_state <= COLLECT;
      collected <= '0;
    end else case (send_state)
      COLLECT: if (reply_valid) begin
        collected <= collected + 7'd1;
        if (reply_last) begin
          net_tx_length <= collected + 7'd1;
          send_state <= SEND;
        end
      end
      SEND: if (!net_tx_busy) begin
        net_tx_start <= 1'b1;
        send_state <= HOLD;
      end
      HOLD: send_state <= DRAIN;           // udp_tx raises busy the cycle after start
      DRAIN: if (!net_tx_busy) begin
        collected <= '0;
        send_state <= COLLECT;
      end
      default: send_state <= COLLECT;
    endcase
  end
endmodule

// Framed payload link over the USB-UART, for testing the itch-v1 system
// without Ethernet. Frame (both directions, little-endian length):
//
//   A5 5A | length u16 | payload (1..1500 bytes) | CRC-16/CCITT-FALSE u16
//
// The CRC (init FFFF, poly 1021, no final XOR) covers the length and payload.
// Received payload bytes stream out cut-through with first/last flags, as
// on the Ethernet path; a CRC mismatch is reported after the frame and
// counted. The receiver resynchronizes on the next A5 5A after any error.
module uart_payload_link (
    input  logic clk,
    input  logic rst,
    // from nexys_uart_rx
    input  logic rx_valid,
    input  logic [7:0] rx_data,
    // to the system core
    output logic payload_valid,
    output logic [7:0] payload_data,
    output logic payload_first,
    output logic payload_last,
    output logic frame_done,
    output logic frame_ok,
    output logic [15:0] crc_errors,
    // replies from the system core
    input  logic tx_start,
    input  logic [6:0] tx_length,
    output logic [6:0] tx_index,
    input  logic [7:0] tx_byte,
    output logic tx_busy,
    // to nexys_uart_tx
    output logic uart_valid,
    output logic [7:0] uart_data,
    input  logic uart_ready
);
  function automatic logic [15:0] crc_step(input logic [15:0] crc, input logic [7:0] data);
    logic [15:0] c;
    c = crc ^ {data, 8'h00};
    for (int i = 0; i < 8; i++) c = c[15] ? (c << 1) ^ 16'h1021 : (c << 1);
    return c;
  endfunction

  // ------------------------------------------------------------------ receive
  localparam logic [2:0] R_SYNC0 = 3'd0, R_SYNC1 = 3'd1, R_LEN0 = 3'd2, R_LEN1 = 3'd3,
                         R_BODY = 3'd4, R_CRC0 = 3'd5, R_CRC1 = 3'd6;
  logic [2:0] rstate;
  logic [15:0] rlength, rcount, rcrc;
  logic [7:0] crc_low;

  always_ff @(posedge clk) begin
    payload_valid <= 1'b0;
    payload_first <= 1'b0;
    payload_last <= 1'b0;
    frame_done <= 1'b0;
    if (rst) begin
      rstate <= R_SYNC0;
      crc_errors <= '0;
      frame_ok <= 1'b0;
    end else if (rx_valid) begin
      case (rstate)
        R_SYNC0: if (rx_data == 8'hA5) rstate <= R_SYNC1;
        R_SYNC1: rstate <= rx_data == 8'h5A ? R_LEN0 : (rx_data == 8'hA5 ? R_SYNC1 : R_SYNC0);
        R_LEN0: begin
          rlength[7:0] <= rx_data;
          rcrc <= crc_step(16'hFFFF, rx_data);
          rstate <= R_LEN1;
        end
        R_LEN1: begin
          logic [15:0] length;
          length = {rx_data, rlength[7:0]};
          rlength <= length;
          rcrc <= crc_step(rcrc, rx_data);
          rcount <= '0;
          rstate <= (length == 0 || length > 16'd1500) ? R_SYNC0 : R_BODY;
        end
        R_BODY: begin
          payload_valid <= 1'b1;
          payload_data <= rx_data;
          payload_first <= rcount == 0;
          payload_last <= rcount + 16'd1 == rlength;
          rcrc <= crc_step(rcrc, rx_data);
          rcount <= rcount + 16'd1;
          if (rcount + 16'd1 == rlength) rstate <= R_CRC0;
        end
        R_CRC0: begin
          crc_low <= rx_data;
          rstate <= R_CRC1;
        end
        R_CRC1: begin
          frame_done <= 1'b1;
          frame_ok <= {rx_data, crc_low} == rcrc;
          if ({rx_data, crc_low} != rcrc) crc_errors <= crc_errors + 16'd1;
          rstate <= R_SYNC0;
        end
        default: rstate <= R_SYNC0;
      endcase
    end
  end

  // ----------------------------------------------------------------- transmit
  // Byte sequence: A5, 5A, len lo, len hi, payload..., crc lo, crc hi.
  logic active;
  logic [7:0] position;      // 0..3 header, 4..4+len-1 payload, then 2 CRC bytes
  logic [6:0] length;
  logic [15:0] tcrc;
  logic [7:0] next_byte;
  assign tx_busy = active;
  assign tx_index = position >= 8'd4 ? 7'(position - 8'd4) : 7'd0;

  always_comb begin
    case (position)
      8'd0: next_byte = 8'hA5;
      8'd1: next_byte = 8'h5A;
      8'd2: next_byte = {1'b0, length};
      8'd3: next_byte = 8'h00;
      default:
        if (position < 8'd4 + {1'b0, length}) next_byte = tx_byte;
        else if (position == 8'd4 + {1'b0, length}) next_byte = tcrc[7:0];
        else next_byte = tcrc[15:8];
    endcase
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      active <= 1'b0;
      uart_valid <= 1'b0;
    end else if (!active) begin
      uart_valid <= 1'b0;
      if (tx_start) begin
        active <= 1'b1;
        length <= tx_length;
        position <= '0;
        tcrc <= 16'hFFFF;
      end
    end else if (!uart_valid || uart_ready) begin
      if (position == 8'd6 + {1'b0, length}) begin
        active <= 1'b0;
        uart_valid <= 1'b0;
      end else begin
        uart_valid <= 1'b1;
        uart_data <= next_byte;
        if (position >= 8'd2 && position < 8'd4 + {1'b0, length})
          tcrc <= crc_step(tcrc, next_byte);
        position <= position + 8'd1;
      end
    end
  end
endmodule

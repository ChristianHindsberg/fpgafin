// RMII 100 Mb/s transmitter: preamble, SFD, frame bytes, zero padding to the
// 60-byte minimum, FCS, and a 12-byte inter-frame gap.
//
// The caller presents the frame (destination MAC through payload, no FCS) as
// a byte stream: ``in_ready`` pulses for one cycle when ``in_data`` is taken,
// and ``in_last`` marks the final byte. ``start`` begins a frame and is
// ignored while ``busy``. One dibit leaves per 50 MHz cycle, LSB first.
module rmii_tx (
    input  logic clk,
    input  logic rst,
    input  logic start,
    input  logic [7:0] in_data,
    input  logic in_last,
    output logic in_ready,
    output logic busy,
    output logic tx_en,
    output logic [1:0] txd
);
  typedef enum logic [2:0] {IDLE, PREAMBLE, DATA, PAD, FCS, GAP} phase_t;
  phase_t phase;
  logic [7:0] current;
  logic [1:0] dibit;
  logic [3:0] small_count;     // preamble, FCS, and gap byte counters
  logic [6:0] byte_count;      // frame bytes so far, saturating at 127
  logic [31:0] crc, fcs;
  logic last_seen;

  function automatic logic [31:0] crc_byte(input logic [31:0] value, input logic [7:0] data);
    logic [31:0] c;
    c = value ^ {24'd0, data};
    for (int bit_index = 0; bit_index < 8; bit_index++)
      c = c[0] ? (c >> 1) ^ 32'hEDB88320 : (c >> 1);
    return c;
  endfunction

  assign busy = phase != IDLE;

  always_ff @(posedge clk) begin
    in_ready <= 1'b0;
    if (rst) begin
      phase <= IDLE;
      tx_en <= 1'b0;
      txd <= 2'b00;
    end else if (phase == IDLE) begin
      tx_en <= 1'b0;
      txd <= 2'b00;
      if (start) begin
        phase <= PREAMBLE;
        current <= 8'h55;
        dibit <= 2'd0;
        small_count <= 4'd0;
        crc <= 32'hFFFF_FFFF;
      end
    end else begin
      tx_en <= phase != GAP;
      txd <= phase == GAP ? 2'b00 : current[dibit*2 +: 2];
      dibit <= dibit + 2'd1;
      if (dibit == 2'd3) begin
        case (phase)
          PREAMBLE: begin
            small_count <= small_count + 4'd1;
            if (small_count == 4'd6) current <= 8'hD5;
            else if (small_count == 4'd7) begin
              phase <= DATA;
              current <= in_data;
              crc <= crc_byte(crc, in_data);
              last_seen <= in_last;
              in_ready <= 1'b1;
              byte_count <= 7'd1;
            end else current <= 8'h55;
          end
          DATA, PAD: begin
            if (phase == DATA && !last_seen) begin
              current <= in_data;
              crc <= crc_byte(crc, in_data);
              last_seen <= in_last;
              in_ready <= 1'b1;
              byte_count <= byte_count == 7'd127 ? byte_count : byte_count + 7'd1;
            end else if (byte_count < 7'd60) begin
              phase <= PAD;
              current <= 8'h00;
              crc <= crc_byte(crc, 8'h00);
              byte_count <= byte_count + 7'd1;
            end else begin
              phase <= FCS;
              fcs <= ~crc;
              current <= ~crc[7:0];
              small_count <= 4'd1;
            end
          end
          FCS: begin
            if (small_count < 4'd4) begin
              current <= fcs[small_count[1:0]*8 +: 8];
              small_count <= small_count + 4'd1;
            end else begin
              phase <= GAP;
              small_count <= 4'd1;
            end
          end
          GAP: begin
            small_count <= small_count + 4'd1;
            if (small_count == 4'd12) phase <= IDLE;
          end
          default: phase <= IDLE;
        endcase
      end
    end
  end
endmodule

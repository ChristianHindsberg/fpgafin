// RMII 100 Mb/s receiver for the Nexys A7 LAN8720A PHY.
//
// Runs on the 50 MHz reference clock that the FPGA drives to the PHY, one
// dibit per cycle, least-significant dibit first. After the preamble and the
// SFD (dibit 2'b11), every four dibits form one byte. CRS_DV toggles at the
// nibble rate after carrier loss while data is still being delivered, so the
// frame ends only when CRS_DV is low for two consecutive cycles; a trailing
// partial byte is discarded. The Ethernet CRC32 is checked over every byte
// including the FCS (residue 32'hDEBB20E3).
module rmii_rx (
    input  logic clk,
    input  logic rst,
    input  logic crs_dv,
    input  logic [1:0] rxd,
    output logic byte_valid,
    output logic [7:0] byte_data,
    output logic frame_start,     // with the first byte after the SFD
    output logic frame_end,       // one cycle, after the last byte
    output logic frame_good       // valid with frame_end: CRC ok and whole bytes
);
  typedef enum logic [1:0] {IDLE, PREAMBLE, DATA} state_t;
  state_t state;
  logic [1:0] dibit_count;
  logic [7:0] shift;
  logic crs_previous;
  logic first_byte;
  logic [31:0] crc;
  logic [31:0] next_crc;

  function automatic logic [31:0] crc_byte(input logic [31:0] value, input logic [7:0] data);
    logic [31:0] c;
    c = value ^ {24'd0, data};
    for (int bit_index = 0; bit_index < 8; bit_index++)
      c = c[0] ? (c >> 1) ^ 32'hEDB88320 : (c >> 1);
    return c;
  endfunction

  assign next_crc = crc_byte(crc, {rxd, shift[7:2]});

  always_ff @(posedge clk) begin
    byte_valid <= 1'b0;
    frame_start <= 1'b0;
    frame_end <= 1'b0;
    if (rst) begin
      state <= IDLE;
      crs_previous <= 1'b0;
      frame_good <= 1'b0;
    end else begin
      crs_previous <= crs_dv;
      case (state)
        IDLE: if (crs_dv && rxd == 2'b01) state <= PREAMBLE;
        PREAMBLE: begin
          if (!crs_dv) state <= IDLE;
          else if (rxd == 2'b11) begin
            state <= DATA;
            dibit_count <= 2'd0;
            first_byte <= 1'b1;
            crc <= 32'hFFFF_FFFF;
          end else if (rxd != 2'b01) state <= IDLE;
        end
        DATA: begin
          if (!crs_dv && !crs_previous) begin
            state <= IDLE;
            frame_end <= 1'b1;
            frame_good <= crc == 32'hDEBB_20E3 && dibit_count == 2'd1;
          end else begin
            shift <= {rxd, shift[7:2]};
            dibit_count <= dibit_count + 2'd1;
            if (dibit_count == 2'd3) begin
              byte_valid <= 1'b1;
              byte_data <= {rxd, shift[7:2]};
              frame_start <= first_byte;
              first_byte <= 1'b0;
              crc <= next_crc;
            end
          end
        end
        default: state <= IDLE;
      endcase
    end
  end
endmodule

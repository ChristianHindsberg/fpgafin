// ITCH 5.0 byte-stream decoder (length-prefixed messages, big-endian fields).
//
// The input is the UDP payload after the command byte: a sequence of
// ``u16 length, message`` records exactly as in Nasdaq's sample files. Each
// datagram starts a new record (``in_first``), so a malformed datagram can
// never desynchronize the next one. Messages are decoded into the same
// integer fields as ``src.data.itch`` (Python) and emitted one cycle after
// their last byte. Kept: system events (S) and, for ``locate``, trading
// actions (H) and order messages (A F E C X D U). Other types are skipped.
// A length that disagrees with the ITCH 5.0 table raises ``out_error`` and
// drops the rest of the datagram.
module itch_parser (
    input  logic clk,
    input  logic rst,
    input  logic [15:0] locate,
    input  logic in_valid,
    input  logic [7:0] in_data,
    input  logic in_first,
    input  logic in_last,
    output logic out_valid,
    output logic [7:0] out_kind,
    output logic [47:0] out_timestamp,
    output logic [63:0] out_ref,
    output logic [63:0] out_new_ref,
    output logic out_buy,
    output logic [31:0] out_shares,
    output logic [31:0] out_price,
    output logic [7:0] out_aux,
    output logic out_last_in_datagram,   // the decoded message ended the datagram
    output logic out_error,
    output logic [31:0] messages,
    output logic [31:0] errors
);
  localparam logic [1:0] LENGTH_HI = 2'd0, LENGTH_LO = 2'd1, BODY = 2'd2, DROP = 2'd3;
  logic [1:0] state;
  logic [15:0] length;
  logic [15:0] index;
  logic [7:0] body [0:63];

  function automatic logic [15:0] expected_length(input logic [7:0] kind);
    case (kind)
      "S": return 16'd12;  "R": return 16'd39;  "H": return 16'd25;  "Y": return 16'd20;
      "L": return 16'd26;  "V": return 16'd35;  "W": return 16'd12;  "K": return 16'd28;
      "J": return 16'd35;  "h": return 16'd21;  "A": return 16'd36;  "F": return 16'd40;
      "E": return 16'd31;  "C": return 16'd36;  "X": return 16'd23;  "D": return 16'd19;
      "U": return 16'd35;  "P": return 16'd44;  "Q": return 16'd40;  "B": return 16'd19;
      "I": return 16'd50;  "N": return 16'd20;  "O": return 16'd48;
      default: return 16'd0;
    endcase
  endfunction

  function automatic logic [63:0] be64(input int at);
    return {body[at], body[at + 1], body[at + 2], body[at + 3], body[at + 4], body[at + 5],
            body[at + 6], body[at + 7]};
  endfunction
  function automatic logic [31:0] be32(input int at);
    return {body[at], body[at + 1], body[at + 2], body[at + 3]};
  endfunction

  logic complete;
  logic complete_last;

  always_ff @(posedge clk) begin
    out_valid <= 1'b0;
    out_error <= 1'b0;
    complete <= 1'b0;
    if (rst) begin
      state <= LENGTH_HI;
      messages <= '0;
      errors <= '0;
    end else begin
      if (in_valid) begin
        logic [1:0] current;
        current = in_first ? LENGTH_HI : state;
        case (current)
          LENGTH_HI: begin
            length[15:8] <= in_data;
            state <= in_last ? LENGTH_HI : LENGTH_LO;
            if (in_last && !in_first) begin
              out_error <= 1'b1;
              errors <= errors + 1'b1;
            end
          end
          LENGTH_LO: begin
            length[7:0] <= in_data;
            index <= 16'd0;
            state <= in_last ? LENGTH_HI : BODY;
            if (in_last || {length[15:8], in_data} == 16'd0 || {length[15:8], in_data} > 16'd64)
            begin
              out_error <= 1'b1;
              errors <= errors + 1'b1;
              state <= in_last ? LENGTH_HI : DROP;
            end
          end
          BODY: begin
            body[index[5:0]] <= in_data;
            index <= index + 16'd1;
            if (index + 16'd1 == length) begin
              complete <= 1'b1;
              complete_last <= in_last;
              state <= LENGTH_HI;
            end else if (in_last) begin
              out_error <= 1'b1;
              errors <= errors + 1'b1;
              state <= LENGTH_HI;
            end
          end
          DROP: if (in_last) state <= LENGTH_HI;
          default: state <= LENGTH_HI;
        endcase
      end
      if (complete) begin
        logic [7:0] kind;
        logic [15:0] message_locate;
        kind = body[0];
        message_locate = {body[1], body[2]};
        if (expected_length(kind) != length) begin
          out_error <= 1'b1;
          errors <= errors + 1'b1;
        end else begin
          messages <= messages + 1'b1;
          if (kind == "S" || (message_locate == locate
              && (kind == "H" || kind == "A" || kind == "F" || kind == "E" || kind == "C"
                  || kind == "X" || kind == "D" || kind == "U"))) begin
            out_valid <= 1'b1;
            out_kind <= kind;
            out_timestamp <= {body[5], body[6], body[7], body[8], body[9], body[10]};
            out_last_in_datagram <= complete_last;
            out_ref <= '0;
            out_new_ref <= '0;
            out_buy <= 1'b0;
            out_shares <= '0;
            out_price <= '0;
            out_aux <= '0;
            case (kind)
              "S": out_aux <= body[11];
              "H": out_aux <= body[19];
              "A", "F": begin
                out_ref <= be64(11);
                out_buy <= body[19] == "B";
                out_shares <= be32(20);
                out_price <= be32(32);
              end
              "E": begin
                out_ref <= be64(11);
                out_shares <= be32(19);
              end
              "C": begin
                out_ref <= be64(11);
                out_shares <= be32(19);
                out_aux <= body[31];
                out_price <= be32(32);
              end
              "X": begin
                out_ref <= be64(11);
                out_shares <= be32(19);
              end
              "D": out_ref <= be64(11);
              "U": begin
                out_ref <= be64(11);
                out_new_ref <= be64(19);
                out_shares <= be32(27);
                out_price <= be32(31);
              end
              default: ;
            endcase
          end
        end
      end
    end
  end
endmodule

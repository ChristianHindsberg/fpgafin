// Free-running stand-ins for the ITCH parser and book, for the decision-cycle
// harness (formal/itch_decision_props.sv). Same ports as rtl/itch_parser.sv and
// rtl/itch_book.sv (the book's feature output packed, as the engine is read
// with its ``raw`` array packed). Every output is free in every cycle, so the
// engine sees any sequence of parsed events, ready flags, decision pulses,
// prices, faults and clear flags; the stubs keep no state.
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
    output logic out_last_in_datagram,
    output logic out_error,
    output logic [31:0] messages,
    output logic [31:0] errors
);
  (* anyseq *) logic [323:0] f_free;
  assign {out_valid, out_kind, out_timestamp, out_ref, out_new_ref, out_buy, out_shares,
          out_price, out_aux, out_last_in_datagram, out_error, messages, errors} = f_free;
endmodule

module itch_book #(
    parameter int LADDER_BITS = 11,
    parameter int SETS_BITS = 12,
    parameter int TICK = 100,
    parameter int HALF_LIFE_LOG2 = 23
) (
    input  logic clk,
    input  logic rst,
    input  logic [31:0] ladder_base,
    input  logic candidate_buy,
    input  logic candidate_offset,
    input  logic [47:0] spacing_ns,
    input  logic [47:0] open_exclusion_ns,
    input  logic [47:0] last_decision_ns,
    input  logic [7:0] maximum_spread_ticks,
    input  logic in_valid,
    output logic in_ready,
    input  logic [7:0] in_kind,
    input  logic [47:0] in_timestamp,
    input  logic [63:0] in_ref,
    input  logic [63:0] in_new_ref,
    input  logic in_buy,
    input  logic [31:0] in_shares,
    input  logic [31:0] in_price,
    input  logic [7:0] in_aux,
    output logic event_done,
    output logic decision,
    output logic [47:0] decision_timestamp,
    output logic [0:19][63:0] features,
    output logic [31:0] best_bid,
    output logic [31:0] best_ask,
    output logic book_valid,
    output logic fault,
    output logic clearing,
    output logic [31:0] unknown_references
);
  (* anyseq *) logic [1429:0] f_free;
  assign {in_ready, event_done, decision, decision_timestamp, features, best_bid, best_ask,
          book_valid, fault, clearing, unknown_references} = f_free;
endmodule

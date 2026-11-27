"""Drive the RTL order book (`rtl/itch_book.sv`) under iverilog and replay it in Python.

``run_book`` simulates the book over an event stream and returns its decisions;
``python_decisions`` is the reference replay (`src/data/l3_book.py`); ``book_events`` keeps
the event kinds the book consumes. Used by ``tests/test_itch_book_rtl.py`` and
``src/commands/itch_book_day.py``.
"""

from pathlib import Path

import numpy as np

from src.data.l3_book import BookConfig, replay_book
from src.hardware.iverilog import sim_directory, simulate

ROOT = Path(__file__).resolve().parents[2]
KINDS = [ord(kind) for kind in "SHAFECXDU"]


def book_events(events):
    keep = np.isin(events["kind"], KINDS)
    return {name: np.asarray(values)[keep] for name, values in events.items()}


def run_book(test, events, *, base, candidate_buy, offset, spacing, open_exclusion,
             last_decision, max_spread=20):
    mask64 = (1 << 64) - 1
    lines = []
    for i in range(len(events["kind"])):
        lines.append(" ".join(f"{value:x}" for value in (
            int(events["kind"][i]), int(events["timestamp_ns"][i]),
            int(events["ref"][i]) & mask64, int(events["new_ref"][i]) & mask64,
            int(events["side"][i] == 1), int(events["shares"][i]) & 0xFFFFFFFF,
            int(events["price"][i]) & 0xFFFFFFFF, int(events["aux"][i]))))
    with sim_directory() as directory:
        root = Path(directory)
        (root / "events.txt").write_text("\n".join(lines) + "\n")
        (root / "tb.sv").write_text(f"""
module tb;
  logic clk = 0, rst = 1, in_valid = 0, in_ready, in_buy = 0;
  logic [7:0] in_kind = 0, in_aux = 0;
  logic [47:0] in_timestamp = 0, decision_timestamp;
  logic [63:0] in_ref = 0, in_new_ref = 0;
  logic [31:0] in_shares = 0, in_price = 0, best_bid, best_ask, unknown_references;
  logic event_done, decision, book_valid, fault;
  wire signed [63:0] features [0:19];  // a net, as in itch_decision_engine
  logic [63:0] kind, ts, ref_value, new_ref, buy, shares, price, aux;
  integer handle, out, code, count = 0;
  itch_book dut (.clk, .rst, .ladder_base(32'd{base}), .candidate_buy(1'b{int(candidate_buy)}),
                 .candidate_offset(1'b{offset}), .spacing_ns(48'd{spacing}),
                 .open_exclusion_ns(48'd{open_exclusion}),
                 .last_decision_ns(48'd{last_decision}),
                 .maximum_spread_ticks(8'd{max_spread}), .in_valid, .in_ready, .in_kind,
                 .in_timestamp, .in_ref, .in_new_ref, .in_buy, .in_shares, .in_price, .in_aux,
                 .event_done, .decision, .decision_timestamp, .features, .best_bid, .best_ask,
                 .book_valid, .fault, .unknown_references);
  always #5 clk = ~clk;
  always @(posedge clk) if (decision) begin
    $fwrite(out, "%0d", decision_timestamp);
    for (int k = 0; k < 20; k++) $fwrite(out, " %0d", features[k]);
    $fwrite(out, "\\n");
  end
  initial begin
    handle = $fopen("events.txt", "r");
    out = $fopen("decisions.txt", "w");
    repeat (3) @(negedge clk);
    rst = 0;
    while (!$feof(handle)) begin
      code = $fscanf(handle, "%h %h %h %h %h %h %h %h\\n", kind, ts, ref_value, new_ref, buy,
                     shares, price, aux);
      if (code == 8) begin
        in_kind = kind; in_timestamp = ts; in_ref = ref_value; in_new_ref = new_ref;
        in_buy = buy; in_shares = shares; in_price = price; in_aux = aux;
        // Wait for ready before raising valid: the book is not ready during
        // its 4,096-cycle reset clear, and valid must be held across the
        // rising edge that accepts it.
        while (!in_ready) @(negedge clk);
        in_valid = 1;
        @(negedge clk);
        in_valid = 0;
        while (!event_done) @(negedge clk);
        count = count + 1;
      end
    end
    @(negedge clk);
    $fwrite(out, "END %0d %0d %0d\\n", count, fault, unknown_references);
    $fclose(out);
    $finish;
  end
endmodule
""")
        simulate(root, [ROOT / "rtl" / "itch_book.sv", "tb.sv"], check=True)
        rows = (root / "decisions.txt").read_text().splitlines()
        end = rows.pop().split()
        decisions = [tuple(int(value) for value in row.split()) for row in rows]
        return decisions, {"events": int(end[1]), "fault": int(end[2]),
                           "unknown": int(end[3])}


def python_decisions(events, *, candidate, spacing, open_exclusion, last_decision,
                     max_spread=20):
    config = BookConfig(tick=100, decision_spacing_ns=spacing, open_exclusion_ns=open_exclusion,
                        close_exclusion_ns=0, maximum_spread_ticks=max_spread)
    replay = replay_book(events, config)
    out = []
    for row, index in enumerate(replay.decision_index):
        t = int(replay.timestamp_ns[index])
        if t <= last_decision:
            out.append((t,) + tuple(int(v) for v in replay.decision_features[row, candidate]))
    return out, replay

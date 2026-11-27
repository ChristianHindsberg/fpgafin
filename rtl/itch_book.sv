// Single-symbol ITCH order book, decision sampling, and raw itch-v1 features.
//
// Mirrors src/data/l3_book.py (``replay_book``) for one configured candidate
// (side, offset). Each decoded ITCH event (from itch_parser) is applied in a
// fixed sequence of states; after it, the block decides exactly as the
// Python replay does whether this is a decision point, and if so emits the 20
// raw integer features in contract order.
//
// Storage:
// * orders: two-choice hash table, two banks of 2**SETS_BITS sets x 4 ways.
//   An order goes to the emptier of its two candidate sets (bank A on ties);
//   lookups search all eight ways. Entries hold the full 31-bit ref, side,
//   ladder index (or an outside-window class), and remaining shares (24 bits).
//   Refs must be below 2**31 (true for the sample days). The same policy is
//   modelled in src/hardware/itch_book_model.py to measure overflow per
//   symbol-day.
// * price ladder: per side 2**LADDER_BITS ticks from ``ladder_base``. Each
//   side is one dual-port block RAM of {order count, shares} words: port A
//   does the read-modify-write of adds and removals, port B serves the touch
//   and feature reads. A two-level occupancy bitmap in registers finds the
//   best and second-best levels in fixed time.
//
// Reset starts a sweep that zeroes every order-table set and ladder level, one
// address per cycle (2**SETS_BITS cycles), so a new session never sees the
// previous one's orders; ``clearing`` is high and ``in_ready`` low meanwhile.
//
// Fail-closed conditions latch ``fault`` (cleared only by reset): both
// candidate sets full, an off-grid price inside the ladder window, a ref
// >= 2**31, an order above 2**24 - 1 shares, or, while trading, the removal of
// an outside-window order that could be the touch (whose flow the ladder
// cannot price). Orders outside
// the ladder window are tracked; while any bid above the window or ask below
// it rests, or a ladder side is empty but outside orders exist on that side,
// the book is not tradable (``book_valid`` low) and no decision is taken.
module itch_book #(
    parameter int LADDER_BITS = 11,
    parameter int SETS_BITS = 12,
    parameter int TICK = 100,
    parameter int HALF_LIFE_LOG2 = 23
) (
    input  logic clk,
    input  logic rst,
    // configuration (hold stable while running)
    input  logic [31:0] ladder_base,          // price(4) of ladder index 0
    input  logic candidate_buy,
    input  logic candidate_offset,
    input  logic [47:0] spacing_ns,
    input  logic [47:0] open_exclusion_ns,
    input  logic [47:0] last_decision_ns,     // closing exclusion: no decisions after this
    input  logic [7:0] maximum_spread_ticks,
    // decoded events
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
    // outputs
    output logic event_done,                  // one pulse per applied event
    output logic decision,                    // with event_done: a decision point
    output logic [47:0] decision_timestamp,
    output wire signed [63:0] features [0:19],   // nets: see feature_q below
    output logic [31:0] best_bid,
    output logic [31:0] best_ask,
    output logic book_valid,
    output logic fault,
    output logic clearing,
    output logic [31:0] unknown_references
);
  localparam int LEVELS = 1 << LADDER_BITS;
  localparam int GROUPS = LEVELS / 64;
  localparam int GROUP_BITS = $clog2(GROUPS > 1 ? GROUPS : 2);
  localparam int SETS = 1 << SETS_BITS;
  localparam int TAG_BITS = 31;
  localparam int SHARE_BITS = 24;
  localparam logic [LADDER_BITS-1:0] NONE = '1;
  // The clear sweep walks the order-table sets and reuses the address for the ladders.
  if (LADDER_BITS > SETS_BITS) begin : g_clear_width_check
    $error("itch_book: the clear sweep needs SETS_BITS >= LADDER_BITS");
  end
  // The ladder index is offset / TICK computed as (offset * 0x51EB851F) >> 37,
  // exact for every 32-bit offset when TICK is 100 (checked exhaustively).
  if (TICK != 100) begin : g_tick_check
    $error("itch_book: the reciprocal divide assumes TICK = 100");
  end

  // ---------------------------------------------------------------- storage
  // entry: valid, ref, buy, outside, harmful, index, shares
  localparam int ENTRY_BITS = 1 + TAG_BITS + 1 + 1 + 1 + LADDER_BITS + SHARE_BITS;
  // Eight independent single-port memories (ways 0-3 bank A, 4-7 bank B) with
  // registered reads and a registered write port, so each maps to block RAM.
  logic [ENTRY_BITS-1:0] read_data [0:7];
  logic mem_write;
  logic [2:0] mem_way;
  logic [SETS_BITS-1:0] mem_set;
  logic [ENTRY_BITS-1:0] mem_value;
  // Ladder RAMs, index 0 bid and 1 ask: word = {count[15:0], shares[31:0]}.
  logic [LADDER_BITS-1:0] la_addr [0:1];
  logic [LADDER_BITS-1:0] lb_addr [0:1];
  logic la_we [0:1];
  logic [47:0] la_wdata [0:1];
  logic [47:0] la_rdata [0:1];
  logic [47:0] lb_rdata [0:1];
  logic [63:0] bid_map [0:GROUPS-1];
  logic [63:0] ask_map [0:GROUPS-1];
  logic [GROUPS-1:0] bid_groups, ask_groups;

  function automatic logic [ENTRY_BITS-1:0] pack(input logic [TAG_BITS-1:0] tag,
      input logic buy, input logic outside, input logic harmful,
      input logic [LADDER_BITS-1:0] index, input logic [SHARE_BITS-1:0] shares);
    return {1'b1, tag, buy, outside, harmful, index, shares};
  endfunction
  `define E_VALID(e) e[ENTRY_BITS-1]
  `define E_TAG(e) e[ENTRY_BITS-2 -: TAG_BITS]
  `define E_BUY(e) e[LADDER_BITS + SHARE_BITS + 2]
  `define E_OUTSIDE(e) e[LADDER_BITS + SHARE_BITS + 1]
  `define E_HARMFUL(e) e[LADDER_BITS + SHARE_BITS]
  `define E_INDEX(e) e[LADDER_BITS + SHARE_BITS - 1 -: LADDER_BITS]
  `define E_SHARES(e) 32'(e[SHARE_BITS-1:0])

  // The two set hashes (also in src/hardware/itch_book_model.py).
  function automatic logic [SETS_BITS-1:0] hash_a(input logic [30:0] x);
    return SETS_BITS'(x ^ (x >> SETS_BITS) ^ (x >> (2 * SETS_BITS)));
  endfunction
  function automatic logic [SETS_BITS-1:0] hash_b(input logic [30:0] x);
    logic [31:0] product;
    product = 32'({1'b0, x}) * 32'd2654435761;
    return product[31 -: SETS_BITS];
  endfunction

  function automatic logic [5:0] highest64(input logic [63:0] w);
    for (int i = 63; i >= 0; i--) if (w[i]) return 6'(i);
    return 6'd0;
  endfunction
  function automatic logic [5:0] lowest64(input logic [63:0] w);
    for (int i = 0; i < 64; i++) if (w[i]) return 6'(i);
    return 6'd0;
  endfunction
  function automatic logic [GROUP_BITS-1:0] highest_group(input logic [GROUPS-1:0] g);
    for (int i = GROUPS - 1; i >= 0; i--) if (g[i]) return GROUP_BITS'(i);
    return '0;
  endfunction
  function automatic logic [GROUP_BITS-1:0] lowest_group(input logic [GROUPS-1:0] g);
    for (int i = 0; i < GROUPS; i++) if (g[i]) return GROUP_BITS'(i);
    return '0;
  endfunction
  function automatic logic [5:0] bit_length48(input logic [47:0] v);
    for (int i = 47; i >= 0; i--) if (v[i]) return 6'(i + 1);
    return 6'd0;
  endfunction

  // Best level strictly below ``limit`` (bids) or strictly above it (asks);
  // NONE when there is none. ``limit`` = NONE means "anywhere". Split in two so
  // the 50 MHz path is short: search_word / search_groups pick the limit's word
  // and mask both bitmaps (thermometer compares, no subtract carry chains), and
  // search_finish does the priority encodes. search() composes them.
  function automatic logic [63:0] search_word(input logic buy,
      input logic [LADDER_BITS-1:0] limit);
    logic [63:0] word, m;
    int g, b;
    if (limit == NONE) return 64'd0;
    g = int'(32'(limit) >> 6);
    b = int'(32'(limit) & 32'd63);
    word = buy ? bid_map[g] : ask_map[g];
    for (int i = 0; i < 64; i++) m[i] = buy ? (i < b) : (i > b);
    return word & m;
  endfunction
  function automatic logic [GROUPS-1:0] search_groups(input logic buy,
      input logic [LADDER_BITS-1:0] limit);
    logic [GROUPS-1:0] groups, m;
    int g;
    groups = buy ? bid_groups : ask_groups;
    if (limit == NONE) return groups;
    g = int'(32'(limit) >> 6);
    for (int i = 0; i < GROUPS; i++) m[i] = buy ? (i < g) : (i > g);
    return groups & m;
  endfunction
  function automatic logic [LADDER_BITS-1:0] search_finish(input logic buy,
      input logic [LADDER_BITS-1:0] limit, input logic [63:0] masked_word,
      input logic [GROUPS-1:0] masked_groups);
    logic [63:0] word;
    int g;
    if (limit != NONE && masked_word != 0) begin
      g = int'(32'(limit) >> 6);
      return LADDER_BITS'(g * 64 + (buy ? int'(highest64(masked_word))
                                        : int'(lowest64(masked_word))));
    end
    if (masked_groups == 0) return NONE;
    g = buy ? int'(highest_group(masked_groups)) : int'(lowest_group(masked_groups));
    word = buy ? bid_map[g] : ask_map[g];
    return LADDER_BITS'(g * 64 + (buy ? int'(highest64(word)) : int'(lowest64(word))));
  endfunction
  function automatic logic [LADDER_BITS-1:0] search(input logic buy,
      input logic [LADDER_BITS-1:0] limit);
    return search_finish(buy, limit, search_word(buy, limit), search_groups(buy, limit));
  endfunction

  // ------------------------------------------------------------- book state
  logic [LADDER_BITS-1:0] bid_best, ask_best;     // NONE when the ladder side is empty
  logic [31:0] bid_outside_harmful, ask_outside_harmful;   // bids above / asks below
  logic [31:0] bid_outside_other, ask_outside_other;
  logic market_open, trading;
  logic [47:0] open_ts;
  logic open_seen;
  logic signed [63:0] flows [0:1][0:2];    // [bid, ask][add, cancel, execute]
  logic [47:0] last_bucket;
  logic [47:0] last_exec_ts;
  logic last_exec_seen, last_exec_buy;
  logic [47:0] touch_ts [0:1];
  logic touch_seen [0:1];
  logic [47:0] last_decision;
  logic decided_before;
  logic [31:0] bid_touch_shares, ask_touch_shares;
  logic [15:0] bid_touch_count, ask_touch_count;

  typedef enum logic [4:0] {
    CLEAR, IDLE, READ, LOOKUP, LREAD, REMOVE, INSERT, SETTLE, PLACE, LREAD2, APPLY, POST,
    TWAIT, TOUCH, DECIDE, F1, F2, F3, FEATURES, EMIT
  } state_t;
  state_t state;
  logic [SETS_BITS-1:0] clear_address;
  assign clearing = state == CLEAR;

  // event latches
  logic [7:0] kind;
  logic [47:0] t;
  logic [63:0] ref_value, new_ref_value;
  logic add_buy;
  logic [31:0] add_shares, add_price, change_shares;
  logic [7:0] aux;
  logic [LADDER_BITS-1:0] before_bid, before_ask;
  logic [31:0] before_bid_shares, before_ask_shares;
  logic replace_pending;
  logic [2:0] hit_way;
  logic [ENTRY_BITS-1:0] hit_entry;
  logic [LADDER_BITS-1:0] place_index, second_bid, second_ask;
  // An add's ladder placement, computed over IDLE, INSERT and SETTLE so PLACE
  // needs no divider: price offset, its reciprocal product, then the index and
  // the outside / off-grid / harmful classes.
  logic signed [33:0] place_offset;
  logic [63:0] place_product;
  logic [31:0] place_quot;
  logic place_outside, place_off_grid, place_harmful;
  // Second-best levels, searched in TOUCH (the bitmap and the bests are final
  // after POST) so DECIDE only registers them.
  logic [LADDER_BITS-1:0] next_bid_pre, next_ask_pre;
  // First stage of that search, registered in TWAIT (the bests are final then).
  logic [63:0] bid_word_m, ask_word_m;
  logic [GROUPS-1:0] bid_groups_m, ask_groups_m;
  logic [31:0] second_bid_shares, second_ask_shares;
  // The features are held in registers and reach the port through continuous
  // assigns. Icarus Verilog 12.0 does not propagate an unpacked-array output
  // port unless both the port and the parent's array are nets (otherwise the
  // parent reads X), so the port is a net driven element by element and every
  // parent declares `wire`. Same registers, same cycle.
  logic signed [63:0] feature_q [0:19];
  for (genvar g = 0; g < 20; g++) begin : feature_out
    assign features[g] = feature_q[g];
  end

  wire [SETS_BITS-1:0] set_a = hash_a(ref_value[30:0]);
  wire [SETS_BITS-1:0] set_b = hash_b(ref_value[30:0]);
  wire [TAG_BITS-1:0] lookup_tag = ref_value[30:0];

  assign in_ready = state == IDLE;
  assign best_bid = bid_best == NONE ? 32'd0 : ladder_base + 32'(bid_best) * TICK;
  assign best_ask = ask_best == NONE ? 32'd0 : ladder_base + 32'(ask_best) * TICK;

  logic valid_book_now;
  always_comb valid_book_now = !fault && bid_best != NONE && ask_best != NONE
      && bid_best < ask_best && bid_outside_harmful == 0 && ask_outside_harmful == 0;

  generate
    for (genvar w = 0; w < 8; w++) begin : ways
      // One write port (the clear sweep is muxed in) so this stays block RAM.
      logic [ENTRY_BITS-1:0] memory [0:SETS-1];
      wire write_enable = clearing || (mem_write && mem_way == 3'(w));
      wire [SETS_BITS-1:0] write_set = clearing ? clear_address : mem_set;
      wire [ENTRY_BITS-1:0] write_value = clearing ? '0 : mem_value;
      initial for (int i = 0; i < SETS; i++) memory[i] = '0;
      always_ff @(posedge clk) begin
        if (write_enable) memory[write_set] <= write_value;
        read_data[w] <= memory[w >= 4 ? set_b : set_a];
      end
    end
  endgenerate

  generate
    for (genvar side = 0; side < 2; side++) begin : ladders
      // Port A: one address for read and write, with the clear sweep muxed in.
      logic [47:0] ladder [0:LEVELS-1];
      wire a_enable = clearing || la_we[side];
      wire [LADDER_BITS-1:0] a_address = clearing ? clear_address[LADDER_BITS-1:0]
                                                  : la_addr[side];
      wire [47:0] a_value = clearing ? 48'd0 : la_wdata[side];
      initial for (int i = 0; i < LEVELS; i++) ladder[i] = '0;
      always_ff @(posedge clk) begin
        if (a_enable) ladder[a_address] <= a_value;
        la_rdata[side] <= ladder[a_address];
        lb_rdata[side] <= ladder[lb_addr[side]];
      end
    end
  endgenerate

  // The write lands one cycle after this call; reads see it one cycle later.
  task automatic write_way(input logic [2:0] way, input logic [ENTRY_BITS-1:0] value);
    mem_write <= 1'b1;
    mem_way <= way;
    mem_set <= way[2] ? set_b : set_a;
    mem_value <= value;
  endtask

  // Ladder add/remove with occupancy maintenance. Port A of the side's RAM
  // already holds the level at ``index`` in la_rdata (read in the previous
  // state); the updated word is written back and lands one cycle later, and
  // the bitmap word and group bit are visible from the next state on.
  task automatic ladder_change(input logic buy, input logic [LADDER_BITS-1:0] index,
                               input logic signed [32:0] delta, input logic signed [1:0] orders);
    logic [31:0] shares_after;
    logic [15:0] count_after;
    logic [63:0] word_after;
    logic [GROUP_BITS-1:0] group;
    logic [5:0] position;
    logic [47:0] level;
    group = GROUP_BITS'(index >> 6);
    position = 6'(index);
    level = la_rdata[buy ? 0 : 1];
    shares_after = 32'($signed({1'b0, level[31:0]}) + delta);
    count_after = 16'($signed({1'b0, level[47:32]}) + 17'(orders));
    la_we[buy ? 0 : 1] <= 1'b1;
    la_wdata[buy ? 0 : 1] <= {count_after, shares_after};
    if (buy) begin
      word_after = bid_map[group];
      word_after[position] = count_after != 0;
      bid_map[group] <= word_after;
      bid_groups[group] <= word_after != 0;
    end else begin
      word_after = ask_map[group];
      word_after[position] = count_after != 0;
      ask_map[group] <= word_after;
      ask_groups[group] <= word_after != 0;
    end
  endtask


  always_ff @(posedge clk) begin
    event_done <= 1'b0;
    decision <= 1'b0;
    mem_write <= 1'b0;
    la_we[0] <= 1'b0;
    la_we[1] <= 1'b0;
    if (rst) begin
      state <= CLEAR;
      clear_address <= '0;
      bid_best <= NONE;
      ask_best <= NONE;
      bid_outside_harmful <= '0; ask_outside_harmful <= '0;
      bid_outside_other <= '0; ask_outside_other <= '0;
      for (int g = 0; g < GROUPS; g++) begin bid_map[g] <= '0; ask_map[g] <= '0; end
      bid_groups <= '0; ask_groups <= '0;
      market_open <= 1'b0; trading <= 1'b0; open_seen <= 1'b0;
      for (int s = 0; s < 2; s++) for (int m = 0; m < 3; m++) flows[s][m] <= '0;
      last_bucket <= '0;
      last_exec_seen <= 1'b0;
      touch_seen[0] <= 1'b0; touch_seen[1] <= 1'b0;
      decided_before <= 1'b0;
      fault <= 1'b0;
      unknown_references <= '0;
      book_valid <= 1'b0;
      bid_touch_shares <= '0; ask_touch_shares <= '0;
      bid_touch_count <= '0; ask_touch_count <= '0;
    end else begin
      case (state)
        CLEAR: begin
          clear_address <= clear_address + 1'b1;
          if (clear_address == SETS_BITS'(SETS - 1)) state <= IDLE;
        end
        IDLE: if (in_valid) begin
          logic [47:0] bucket;
          logic [5:0] steps;
          kind <= in_kind;
          t <= in_timestamp;
          ref_value <= in_ref;
          new_ref_value <= in_new_ref;
          add_buy <= in_buy;
          add_shares <= in_shares;
          add_price <= in_price;
          place_offset <= $signed({2'b00, in_price}) - $signed({2'b00, ladder_base});
          change_shares <= in_shares;
          aux <= in_aux;
          before_bid <= bid_best;
          before_ask <= ask_best;
          before_bid_shares <= bid_touch_shares;
          before_ask_shares <= ask_touch_shares;
          replace_pending <= 1'b0;
          // Lazy power-of-two decay of the six flows (src/data/l3_book.py).
          bucket = in_timestamp >> HALF_LIFE_LOG2;
          if (bucket > last_bucket) begin
            steps = (bucket - last_bucket) > 48'd63 ? 6'd63 : 6'(bucket - last_bucket);
            for (int s = 0; s < 2; s++) for (int m = 0; m < 3; m++)
              flows[s][m] <= flows[s][m] >>> steps;
            last_bucket <= bucket;
          end
          case (in_kind)
            "S": state <= POST;
            "H": state <= POST;
            "A", "F": state <= INSERT;
            "E", "C", "X", "D", "U": state <= READ;
            default: state <= POST;
          endcase
          if (in_kind != "S" && in_kind != "H" && (in_ref >= 64'h8000_0000
              || (in_kind == "U" && in_new_ref >= 64'h8000_0000))) begin
            fault <= 1'b1;
            state <= POST;
          end
        end
        READ: state <= LOOKUP;           // read_data captures both candidate sets
        LOOKUP: begin
          // Match the full ref against all eight candidate ways.
          logic found;
          found = 1'b0;
          for (int w = 7; w >= 0; w--) begin
            logic [ENTRY_BITS-1:0] e;
            e = read_data[w];
            if (`E_VALID(e) && `E_TAG(e) == lookup_tag) begin
              found = 1'b1;
              hit_way <= 3'(w);
              hit_entry <= e;
              la_addr[`E_BUY(e) ? 0 : 1] <= `E_INDEX(e);
            end
          end
          if (found) state <= LREAD;
          else begin
            unknown_references <= unknown_references + 1'b1;
            state <= POST;
          end
        end
        LREAD: state <= REMOVE;          // port A reads the order's level
        REMOVE: begin
          logic [31:0] remaining, amount;
          logic execute, removed;
          logic [LADDER_BITS-1:0] touch;
          remaining = `E_SHARES(hit_entry);
          amount = (kind == "D" || kind == "U") ? remaining
                 : (change_shares > remaining ? remaining : change_shares);
          execute = kind == "E" || kind == "C";
          removed = amount == remaining;
          if (removed) write_way(hit_way, '0);
          else write_way(hit_way, {hit_entry[ENTRY_BITS-1:SHARE_BITS],
                                   SHARE_BITS'(remaining - amount)});
          // An order outside the window may be the touch (it is better than every
          // inside level, or its side has nothing inside). Python then adds its
          // removal to the touch flows, but the RTL cannot price it, so fail
          // closed; src/hardware/itch_book_model.py counts these removals.
          if (`E_OUTSIDE(hit_entry) && trading && market_open && kind != "U" && amount != 0
              && (`E_HARMFUL(hit_entry)
                  || (`E_BUY(hit_entry) ? before_bid : before_ask) == NONE))
            fault <= 1'b1;
          if (!`E_OUTSIDE(hit_entry)) begin
            ladder_change(`E_BUY(hit_entry), `E_INDEX(hit_entry), -$signed({1'b0, amount}),
                          removed ? -2'sd1 : 2'sd0);
            touch = `E_BUY(hit_entry) ? before_bid : before_ask;
            // A replace's removal half is not a cancel flow (as in Python).
            if (trading && market_open && kind != "U" && `E_INDEX(hit_entry) == touch)
              flows[`E_BUY(hit_entry) ? 0 : 1][execute ? 2 : 1] <=
                  flows[`E_BUY(hit_entry) ? 0 : 1][execute ? 2 : 1] + 64'(amount);
          end else if (removed) begin
            if (`E_BUY(hit_entry)) begin
              if (`E_HARMFUL(hit_entry)) bid_outside_harmful <= bid_outside_harmful - 1'b1;
              else bid_outside_other <= bid_outside_other - 1'b1;
            end else begin
              if (`E_HARMFUL(hit_entry)) ask_outside_harmful <= ask_outside_harmful - 1'b1;
              else ask_outside_other <= ask_outside_other - 1'b1;
            end
          end
          if (execute) begin
            last_exec_seen <= 1'b1;
            last_exec_ts <= t;
            last_exec_buy <= `E_BUY(hit_entry);
          end
          if (kind == "U") begin
            add_buy <= `E_BUY(hit_entry);
            ref_value <= new_ref_value;
            state <= INSERT;
          end else state <= POST;
        end
        INSERT: begin                     // a replace's removal write lands now
          place_product <= 64'(place_offset[31:0]) * 64'd1374389535;
          state <= SETTLE;
        end
        SETTLE: begin                     // read_data now reflects that write
          logic [31:0] quot;
          logic outside;
          quot = 32'(place_product >> 37);
          outside = place_offset < 0 || quot >= LEVELS || quot == LEVELS - 1;
          place_quot <= quot;
          place_outside <= outside;
          // Inside the window the offset is non-negative, so the price is on the
          // ladder grid exactly when the offset is a multiple of TICK.
          place_off_grid <= !outside && place_offset[31:0] != quot * TICK;
          place_harmful <= add_buy ? (place_offset >= 0) : (place_offset < 0);
          state <= PLACE;
        end
        PLACE: begin
          logic duplicate, placed;
          logic [2:0] free_way;
          logic [2:0] used_a, used_b;
          logic [31:0] index_wide;
          logic outside, harmful, off_grid;
          duplicate = 1'b0;
          used_a = '0;
          used_b = '0;
          for (int w = 0; w < 8; w++) begin
            if (`E_VALID(read_data[w]) && `E_TAG(read_data[w]) == lookup_tag)
              duplicate = 1'b1;
            if (`E_VALID(read_data[w])) begin
              if (w < 4) used_a = used_a + 3'd1;
              else used_b = used_b + 3'd1;
            end
          end
          // Bank A when it has room and is no fuller than B (or B is full).
          placed = 1'b0;
          free_way = '0;
          if (used_a < 3'd4 && (used_a <= used_b || used_b == 3'd4)) begin
            for (int w = 3; w >= 0; w--)
              if (!`E_VALID(read_data[w])) begin free_way = 3'(w); placed = 1'b1; end
          end else if (used_b < 3'd4) begin
            for (int w = 7; w >= 4; w--)
              if (!`E_VALID(read_data[w])) begin free_way = 3'(w); placed = 1'b1; end
          end
          index_wide = place_quot;
          outside = place_outside;
          off_grid = place_off_grid;
          harmful = place_harmful;
          if (add_shares == 0 || add_price == 0 || duplicate) begin
            // Python counts these as anomalies and ignores the add.
          end else if (!placed || off_grid || add_shares >= (32'd1 << SHARE_BITS)) begin
            fault <= 1'b1;
          end else begin
            write_way(free_way, pack(lookup_tag, add_buy, outside, outside && harmful,
                                     outside ? '0 : LADDER_BITS'(index_wide),
                                     SHARE_BITS'(add_shares)));
            if (!outside) begin
              place_index <= LADDER_BITS'(index_wide);
              la_addr[add_buy ? 0 : 1] <= LADDER_BITS'(index_wide);
              state <= LREAD2;
            end else if (add_buy) begin
              if (harmful) bid_outside_harmful <= bid_outside_harmful + 1'b1;
              else bid_outside_other <= bid_outside_other + 1'b1;
            end else begin
              if (harmful) ask_outside_harmful <= ask_outside_harmful + 1'b1;
              else ask_outside_other <= ask_outside_other + 1'b1;
            end
          end
          if (!(add_shares != 0 && add_price != 0 && !duplicate && placed && !off_grid
                && add_shares < (32'd1 << SHARE_BITS) && !outside))
            state <= POST;
        end
        LREAD2: state <= APPLY;          // port A reads the new order's level
        APPLY: begin
          logic [LADDER_BITS-1:0] touch;
          ladder_change(add_buy, place_index, $signed({1'b0, add_shares}), 2'sd1);
          touch = add_buy ? before_bid : before_ask;
          if (trading && market_open && (touch == NONE
              || (add_buy ? place_index >= touch : place_index <= touch)))
            flows[add_buy ? 0 : 1][0] <= flows[add_buy ? 0 : 1][0] + 64'(add_shares);
          state <= POST;
        end
        POST: begin
          // Session state, then the best levels (fixed-time bitmap search).
          if (kind == "S") begin
            if (aux == "Q") begin
              market_open <= 1'b1;
              open_ts <= t;
              open_seen <= 1'b1;
            end else if (aux == "M") market_open <= 1'b0;
          end
          if (kind == "H") trading <= aux == "T";
          begin
            logic [LADDER_BITS-1:0] new_bid, new_ask;
            new_bid = search(1'b1, NONE);
            new_ask = search(1'b0, NONE);
            bid_best <= new_bid;
            ask_best <= new_ask;
            lb_addr[0] <= new_bid == NONE ? '0 : new_bid;
            lb_addr[1] <= new_ask == NONE ? '0 : new_ask;
          end
          state <= TWAIT;
        end
        TWAIT: begin                     // port B reads both touch levels
          bid_word_m <= search_word(1'b1, bid_best);
          ask_word_m <= search_word(1'b0, ask_best);
          bid_groups_m <= search_groups(1'b1, bid_best);
          ask_groups_m <= search_groups(1'b0, ask_best);
          state <= TOUCH;
        end
        TOUCH: begin
          // Touch sizes, touch-change times, and validity after the event.
          next_bid_pre <= search_finish(1'b1, bid_best, bid_word_m, bid_groups_m);
          next_ask_pre <= search_finish(1'b0, ask_best, ask_word_m, ask_groups_m);
          bid_touch_shares <= bid_best == NONE ? 32'd0 : lb_rdata[0][31:0];
          ask_touch_shares <= ask_best == NONE ? 32'd0 : lb_rdata[1][31:0];
          bid_touch_count <= bid_best == NONE ? 16'd0 : lb_rdata[0][47:32];
          ask_touch_count <= ask_best == NONE ? 16'd0 : lb_rdata[1][47:32];
          if (bid_best != before_bid) begin touch_ts[0] <= t; touch_seen[0] <= 1'b1; end
          if (ask_best != before_ask) begin touch_ts[1] <= t; touch_seen[1] <= 1'b1; end
          book_valid <= valid_book_now && market_open && trading;
          state <= DECIDE;
        end
        DECIDE: begin
          logic changed, spread_ok, take;
          logic [LADDER_BITS:0] spread;
          changed = bid_best != before_bid || ask_best != before_ask
                 || bid_touch_shares != before_bid_shares
                 || ask_touch_shares != before_ask_shares;
          spread = {1'b0, ask_best} - {1'b0, bid_best};
          spread_ok = spread >= 1 && spread <= (LADDER_BITS+1)'(maximum_spread_ticks);
          take = book_valid && open_seen && t >= open_ts + open_exclusion_ns
              && (!decided_before || t - last_decision >= spacing_ns)
              && changed && spread_ok && t <= last_decision_ns;
          if (take) begin
            logic [LADDER_BITS-1:0] next_bid, next_ask;
            last_decision <= t;
            decided_before <= 1'b1;
            next_bid = next_bid_pre;
            next_ask = next_ask_pre;
            second_bid <= next_bid;
            second_ask <= next_ask;
            lb_addr[0] <= next_bid == NONE ? '0 : next_bid;
            lb_addr[1] <= next_ask == NONE ? '0 : next_ask;
            state <= F1;
          end else begin
            event_done <= 1'b1;
            state <= IDLE;
          end
        end
        F1: state <= F2;                 // port B reads both second levels
        F2: begin
          second_bid_shares <= second_bid == NONE ? 32'd0 : lb_rdata[0][31:0];
          second_ask_shares <= second_ask == NONE ? 32'd0 : lb_rdata[1][31:0];
          // The level one tick behind the candidate's touch (offset-one queue).
          if (candidate_buy) lb_addr[0] <= bid_best == 0 ? '0 : bid_best - 1'b1;
          else lb_addr[1] <= int'(ask_best) >= LEVELS - 2 ? '0 : ask_best + 1'b1;
          state <= F3;
        end
        F3: state <= FEATURES;           // port B reads that level
        FEATURES: begin
          logic signed [63:0] f [0:19];
          logic [LADDER_BITS-1:0] near_best;
          logic near_buy;
          logic [31:0] near_touch, far_touch;
          logic [15:0] near_count, far_count;
          near_buy = candidate_buy;
          near_best = near_buy ? bid_best : ask_best;
          near_touch = near_buy ? bid_touch_shares : ask_touch_shares;
          far_touch = near_buy ? ask_touch_shares : bid_touch_shares;
          near_count = near_buy ? bid_touch_count : ask_touch_count;
          far_count = near_buy ? ask_touch_count : bid_touch_count;
          f[0] = 64'(ask_best - bid_best);
          f[1] = 64'(near_touch);
          f[2] = 64'(far_touch);
          f[3] = 64'(near_count);
          f[4] = 64'(far_count);
          f[5] = 64'(near_buy ? second_bid_shares : second_ask_shares);
          f[6] = 64'(near_buy ? second_ask_shares : second_bid_shares);
          f[7] = f[1] - f[2];
          if (!candidate_offset) f[8] = f[1];
          else if (near_buy ? (near_best == 0) : (int'(near_best) >= LEVELS - 2)) f[8] = 0;
          else f[8] = 64'(near_buy ? lb_rdata[0][31:0] : lb_rdata[1][31:0]);
          f[9] = 64'(candidate_offset);
          f[10] = flows[near_buy ? 0 : 1][0];
          f[11] = flows[near_buy ? 0 : 1][1];
          f[12] = flows[near_buy ? 0 : 1][2];
          f[13] = flows[near_buy ? 1 : 0][0];
          f[14] = flows[near_buy ? 1 : 0][1];
          f[15] = flows[near_buy ? 1 : 0][2];
          f[16] = !last_exec_seen ? 64'sd0 : (last_exec_buy == near_buy ? 64'sd1 : -64'sd1);
          f[17] = !last_exec_seen ? 64'd48 : 64'(bit_length48(t - last_exec_ts));
          f[18] = !touch_seen[near_buy ? 0 : 1] ? 64'd48
                : 64'(bit_length48(t - touch_ts[near_buy ? 0 : 1]));
          f[19] = !touch_seen[near_buy ? 1 : 0] ? 64'd48
                : 64'(bit_length48(t - touch_ts[near_buy ? 1 : 0]));
          for (int i = 0; i < 20; i++) feature_q[i] <= f[i];
          decision_timestamp <= t;
          state <= EMIT;
        end
        EMIT: begin
          event_done <= 1'b1;
          decision <= 1'b1;
          state <= IDLE;
        end
        default: state <= IDLE;
      endcase
    end
  end
endmodule

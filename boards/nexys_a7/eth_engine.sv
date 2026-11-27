// Command engine for the Nexys Ethernet design (UDP payload in, UDP payload out).
//
// Little-endian payload commands (see boards/nexys_a7/README.md):
//   01 echo      : any bytes                         -> 81 + same bytes
//   10 infer     : model|side, seq u16, ts u64, 20 x int8 features, price u32
//                  -> 90 model|side, seq, ts, fill, markout, post, accept,
//                     reason, latency u32 (cycles), model cycles u32
//   30 configure : threshold i32, rebate_q i8, order shares u32, max order
//                  shares u32, max position u32, max notional u64,
//                  reference price u32, price band u32, flags (bit0 arm,
//                  bit1 kill)                         -> B0
//   40 report    : flags (bit0 fill else cancel, bit1 buy), shares u32
//                  -> C0, position i32, open buy u32, open sell u32 (C1 and no
//                  change when shares exceed the open quantity on that side)
//   31 itch setup: locate u16, ladder base u32, flags (bit0 buy, bit1 offset
//                  one, bits 3:2 model, bit4 protection mode), spacing u48,
//                  open exclusion u48, last decision u48, max spread u8,
//                  20 shifts u8, cancel threshold i8, move threshold i8 -> B1;
//                  also resets the on-chip book (start of a replay day)
//   20 itch      : length-prefixed ITCH messages (handled by the core, not
//                  here); each decision returns A0 (see eth_model_core.sv)
// The localparams below are the byte offsets of the request fields listed above
// (CMD_BYTE, INF_*, CFG_*, ITCH_SETUP_*, RPT_*) and of the reply fields (RSP_*).
// Latency counts 50 MHz cycles from the cycle the last request byte leaves the
// UDP receiver to the cycle the posting decision and risk verdict are final.
// It excludes wire time and the response transmission.
module eth_engine #(
    parameter int FEATURES = 20
) (
    input  logic clk,
    input  logic rst,
    input  logic kill_button,
    input  logic arm_button,
    // UDP payload in
    input  logic payload_valid,
    input  logic [7:0] payload_data,
    input  logic payload_first,
    input  logic payload_last,
    // three model channels sharing one feature vector
    output logic [2:0] model_start,
    output logic [63:0] model_timestamp,
    output logic [FEATURES*8-1:0] model_features,
    input  logic [2:0] model_done,
    input  logic signed [7:0] model_fill [0:2],
    input  logic signed [7:0] model_markout [0:2],
    // response
    output logic tx_start,
    output logic [6:0] tx_length,
    input  logic [6:0] tx_index,
    output logic [7:0] tx_byte,
    input  logic tx_busy,
    output logic killed,
    output logic [31:0] decisions,
    output logic wants_tx,
    // configuration shared with the on-chip ITCH path
    output logic itch_reset,
    input  logic itch_clearing,           // the ITCH book's reset sweep is running
    output logic [15:0] itch_locate,
    output logic [31:0] itch_ladder_base,
    output logic itch_buy,
    output logic itch_offset,
    output logic [1:0] itch_model,
    output logic [47:0] itch_spacing_ns,
    output logic [47:0] itch_open_exclusion_ns,
    output logic [47:0] itch_last_decision_ns,
    output logic [7:0] itch_max_spread,
    output logic [6*FEATURES-1:0] itch_shifts,
    output logic itch_protect,
    output logic signed [7:0] itch_cancel_threshold,
    output logic signed [7:0] itch_move_threshold,
    output logic signed [31:0] cfg_threshold,
    output logic signed [7:0] cfg_rebate_q,
    output logic [31:0] cfg_order_shares,
    output logic [31:0] cfg_max_order_shares,
    output logic [38:0] cfg_max_position,
    output logic [63:0] cfg_max_notional,
    output logic [31:0] cfg_reference_price,
    output logic [31:0] cfg_price_band,
    output logic cfg_arm,
    output logic cfg_kill
);
  localparam int REQUEST_BYTES = 64;
  logic [7:0] request [0:REQUEST_BYTES-1];
  logic [7:0] response [0:REQUEST_BYTES-1];
  logic [5:0] count;

  // Request byte offsets (byte 0 is the command), matching the header above.
  localparam int CMD_BYTE = 0;
  localparam int RSP_CODE = 0;         // reply byte 0 is the reply code
  // 10 infer
  localparam int INF_MODEL_SIDE = 1;   // [1:0] model code, [7] buy
  localparam int INF_TIMESTAMP = 4;    // u64, bytes 4..11
  localparam int INF_FEATURES = 12;    // FEATURES x int8
  localparam int INF_PRICE = 32;       // u32
  // 30 configure
  localparam int CFG_THRESHOLD = 1;
  localparam int CFG_REBATE_Q = 5;
  localparam int CFG_ORDER_SHARES = 6;
  localparam int CFG_MAX_ORDER_SHARES = 10;
  localparam int CFG_MAX_POSITION = 14;
  localparam int CFG_MAX_NOTIONAL_LO = 18;  // u64 as two u32 halves
  localparam int CFG_MAX_NOTIONAL_HI = 22;
  localparam int CFG_REFERENCE_PRICE = 26;
  localparam int CFG_PRICE_BAND = 30;
  localparam int CFG_FLAGS = 34;       // [0] arm, [1] kill
  // 31 itch setup
  localparam int ITCH_SETUP_LOCATE = 1;       // u16
  localparam int ITCH_SETUP_LADDER_BASE = 3;  // u32
  localparam int ITCH_SETUP_FLAGS = 7;        // [0] buy, [1] offset, [3:2] model, [4] protect
  localparam int ITCH_SETUP_SPACING = 8;      // u48
  localparam int ITCH_SETUP_OPEN_EXCLUSION = 14;
  localparam int ITCH_SETUP_LAST_DECISION = 20;
  localparam int ITCH_SETUP_MAX_SPREAD = 26;
  localparam int ITCH_SETUP_SHIFTS = 27;      // FEATURES x u8
  localparam int ITCH_SETUP_CANCEL_THRESHOLD = 47;
  localparam int ITCH_SETUP_MOVE_THRESHOLD = 48;
  // 10 infer reply (after the echoed model|side, seq and ts in bytes 1..11)
  localparam int INF_RSP_FILL = 12;
  localparam int INF_RSP_MARKOUT = 13;
  localparam int INF_RSP_POST = 14;
  localparam int INF_RSP_ACCEPT = 15;
  localparam int INF_RSP_REASON = 16;
  localparam int INF_RSP_LATENCY = 17;       // u32 cycles
  localparam int INF_RSP_MODEL_CYCLES = 21;  // u32 cycles
  // 40 report
  localparam int RPT_FLAGS = 1;        // [0] fill else cancel, [1] buy
  localparam int RPT_SHARES = 2;       // u32
  // 40 report reply
  localparam int RPT_RSP_POSITION = 1;   // i32
  localparam int RPT_RSP_OPEN_BUY = 5;   // u32
  localparam int RPT_RSP_OPEN_SELL = 9;  // u32
  logic [31:0] cycle, t_in, t_model;
  logic [7:0] command;

  // configuration
  logic signed [31:0] threshold;
  logic signed [7:0] rebate_q;
  logic [31:0] order_shares;
  logic [31:0] max_order_shares;
  logic [38:0] max_position;
  logic [63:0] max_notional;
  logic [31:0] reference_price, price_band;
  logic arm_pulse, kill_pulse;

  // risk gate
  logic risk_req, risk_buy, risk_out_valid, risk_accept;
  logic [31:0] risk_price;
  logic [7:0] risk_reason;
  logic report_fill, report_cancel, report_buy;
  logic [31:0] report_shares;
  logic signed [39:0] position;
  logic [39:0] open_buy, open_sell;

  risk_gate #(.RATE_BURST(16), .RATE_PERIOD(5000)) gate (
      .clk, .rst, .max_order_shares, .max_position, .max_notional, .reference_price,
      .price_band, .kill_in(kill_button || kill_pulse), .arm(arm_button || arm_pulse),
      .req_valid(risk_req), .req_buy(risk_buy), .req_shares(order_shares),
      .req_price(risk_price), .fill_valid(report_fill), .fill_buy(report_buy),
      .fill_shares(report_shares), .cancel_valid(report_cancel), .cancel_buy(report_buy),
      .cancel_shares(report_shares), .out_valid(risk_out_valid), .out_accept(risk_accept),
      .out_reason(risk_reason), .killed, .position, .open_buy, .open_sell);

  typedef enum logic [2:0] {
    IDLE, START, WAIT_MODEL, DECIDE, WAIT_RISK, RESPOND, WAIT_CLEAR
  } state_t;
  state_t state;
  logic [1:0] model;
  logic signed [7:0] fill, markout;
  logic post, accepted;
  logic [7:0] reason;
  logic [31:0] model_cycles;
  logic signed [17:0] score;

  function automatic logic [31:0] le32(input int at);
    return {request[at + 3], request[at + 2], request[at + 1], request[at]};
  endfunction
  function automatic logic [47:0] le48(input int at);
    return {request[at + 5], request[at + 4], request[at + 3], request[at + 2],
            request[at + 1], request[at]};
  endfunction
  // Model code 3 aliases the tree model (2).
  logic [1:0] model_sel;
  assign model_sel = request[INF_MODEL_SIDE][1:0] == 2'd3 ? 2'd2 : request[INF_MODEL_SIDE][1:0];
  assign wants_tx = state == RESPOND;
  assign cfg_threshold = threshold;
  assign cfg_rebate_q = rebate_q;
  assign cfg_order_shares = order_shares;
  assign cfg_max_order_shares = max_order_shares;
  assign cfg_max_position = max_position;
  assign cfg_max_notional = max_notional;
  assign cfg_reference_price = reference_price;
  assign cfg_price_band = price_band;
  assign cfg_arm = arm_button || arm_pulse;
  assign cfg_kill = kill_button || kill_pulse;

  always_comb begin
    for (int i = 0; i < FEATURES; i++) model_features[i*8 +: 8] = request[INF_FEATURES + i];
    model_timestamp = {request[INF_TIMESTAMP + 7], request[INF_TIMESTAMP + 6],
                       request[INF_TIMESTAMP + 5], request[INF_TIMESTAMP + 4],
                       request[INF_TIMESTAMP + 3], request[INF_TIMESTAMP + 2],
                       request[INF_TIMESTAMP + 1], request[INF_TIMESTAMP]};
    tx_byte = response[6'(tx_index)];
    // fill_q * (rebate_q - markout_q): the integer posting rule shared with
    // src.research.itch_models.integer_score.
    score = 18'(fill) * (18'(rebate_q) - 18'(markout));
  end

  always_ff @(posedge clk) begin
    model_start <= '0;
    tx_start <= 1'b0;
    risk_req <= 1'b0;
    report_fill <= 1'b0;
    report_cancel <= 1'b0;
    arm_pulse <= 1'b0;
    kill_pulse <= 1'b0;
    itch_reset <= 1'b0;
    if (rst) begin
      itch_locate <= '0;
      itch_ladder_base <= '0;
      itch_buy <= 1'b1;
      itch_offset <= 1'b0;
      itch_model <= 2'd2;
      itch_spacing_ns <= 48'd1_000_000_000;
      itch_open_exclusion_ns <= 48'd300_000_000_000;
      itch_last_decision_ns <= '0;
      itch_max_spread <= 8'd20;
      itch_shifts <= '0;
      itch_protect <= 1'b0;
      itch_cancel_threshold <= 8'sd127;
      itch_move_threshold <= 8'sd127;
      cycle <= '0;
      count <= '0;
      state <= IDLE;
      threshold <= 32'sh7FFF_FFFF;     // post nothing until configured
      rebate_q <= '0;
      order_shares <= 32'd100;
      max_order_shares <= '0;
      max_position <= '0;
      max_notional <= '0;
      reference_price <= '0;
      price_band <= '0;
      decisions <= '0;
    end else begin
      cycle <= cycle + 32'd1;
      case (state)
        IDLE: if (payload_valid) begin
          logic [5:0] at;
          logic [7:0] first;
          at = payload_first ? 6'd0 : count;
          first = payload_first ? payload_data : request[CMD_BYTE];
          request[at] <= payload_data;
          count <= at == 6'd63 ? at : at + 6'd1;
          if (payload_last) begin
            t_in <= cycle;
            command <= first;
            if (first == 8'h10) state <= START;
            else state <= RESPOND;
          end
        end
        START: begin
          model <= model_sel;
          model_start[model_sel] <= 1'b1;
          state <= WAIT_MODEL;
        end
        WAIT_MODEL: if (model_done[model]) begin
          fill <= model_fill[model];
          markout <= model_markout[model];
          model_cycles <= cycle - t_in;
          state <= DECIDE;
        end
        DECIDE: begin
          post <= score > 18'(threshold);
          if (score > 18'(threshold)) begin
            risk_req <= 1'b1;
            risk_buy <= request[INF_MODEL_SIDE][7];
            risk_price <= le32(INF_PRICE);
            state <= WAIT_RISK;
          end else begin
            accepted <= 1'b0;
            reason <= 8'd0;
            state <= RESPOND;
          end
        end
        WAIT_RISK: if (risk_out_valid) begin
          accepted <= risk_accept;
          reason <= risk_reason;
          state <= RESPOND;
        end
        RESPOND: if (!tx_busy) begin
          logic [31:0] latency;
          latency = cycle - t_in;
          case (command)
            8'h01: begin
              response[RSP_CODE] <= 8'h81;
              for (int i = 1; i < REQUEST_BYTES; i++) response[i] <= request[i];
              tx_length <= 7'(count);
            end
            8'h10: begin
              response[RSP_CODE] <= 8'h90;
              for (int i = 1; i < 12; i++) response[i] <= request[i];
              response[INF_RSP_FILL] <= fill;
              response[INF_RSP_MARKOUT] <= markout;
              response[INF_RSP_POST] <= {7'd0, post};
              response[INF_RSP_ACCEPT] <= {7'd0, accepted};
              response[INF_RSP_REASON] <= reason;
              {response[INF_RSP_LATENCY + 3], response[INF_RSP_LATENCY + 2],
                response[INF_RSP_LATENCY + 1], response[INF_RSP_LATENCY]} <= latency;
              {response[INF_RSP_MODEL_CYCLES + 3], response[INF_RSP_MODEL_CYCLES + 2],
                response[INF_RSP_MODEL_CYCLES + 1], response[INF_RSP_MODEL_CYCLES]} <= model_cycles;
              tx_length <= 7'd25;
              decisions <= decisions + 32'd1;
            end
            8'h30: begin
              threshold <= $signed(le32(CFG_THRESHOLD));
              rebate_q <= $signed(request[CFG_REBATE_Q]);
              order_shares <= le32(CFG_ORDER_SHARES);
              max_order_shares <= le32(CFG_MAX_ORDER_SHARES);
              max_position <= 39'(le32(CFG_MAX_POSITION));
              max_notional <= {le32(CFG_MAX_NOTIONAL_HI), le32(CFG_MAX_NOTIONAL_LO)};
              reference_price <= le32(CFG_REFERENCE_PRICE);
              price_band <= le32(CFG_PRICE_BAND);
              arm_pulse <= request[CFG_FLAGS][0];
              kill_pulse <= request[CFG_FLAGS][1];
              response[RSP_CODE] <= 8'hB0;
              tx_length <= 7'd1;
            end
            8'h31: begin
              itch_locate <= {request[ITCH_SETUP_LOCATE + 1], request[ITCH_SETUP_LOCATE]};
              itch_ladder_base <= le32(ITCH_SETUP_LADDER_BASE);
              itch_buy <= request[ITCH_SETUP_FLAGS][0];
              itch_offset <= request[ITCH_SETUP_FLAGS][1];
              itch_model <= request[ITCH_SETUP_FLAGS][3:2];
              itch_spacing_ns <= le48(ITCH_SETUP_SPACING);
              itch_open_exclusion_ns <= le48(ITCH_SETUP_OPEN_EXCLUSION);
              itch_last_decision_ns <= le48(ITCH_SETUP_LAST_DECISION);
              itch_max_spread <= request[ITCH_SETUP_MAX_SPREAD];
              for (int i = 0; i < FEATURES; i++) begin
                itch_shifts[i*6 +: 6] <= request[ITCH_SETUP_SHIFTS + i][5:0];
              end
              itch_protect <= request[ITCH_SETUP_FLAGS][4];
              itch_cancel_threshold <= $signed(request[ITCH_SETUP_CANCEL_THRESHOLD]);
              itch_move_threshold <= $signed(request[ITCH_SETUP_MOVE_THRESHOLD]);
              itch_reset <= 1'b1;
              response[RSP_CODE] <= 8'hB1;
              tx_length <= 7'd1;
            end
            8'h40: begin
              // The risk gate's exposure invariant assumes reports never exceed
              // what is open on that side; refuse any report that would.
              logic report_ok;
              report_ok = 40'(le32(RPT_SHARES)) <= (request[RPT_FLAGS][1] ? open_buy : open_sell);
              report_fill <= request[RPT_FLAGS][0] && report_ok;
              report_cancel <= !request[RPT_FLAGS][0] && report_ok;
              report_buy <= request[RPT_FLAGS][1];
              report_shares <= le32(RPT_SHARES);
              response[RSP_CODE] <= report_ok ? 8'hC0 : 8'hC1;
              {response[RPT_RSP_POSITION + 3], response[RPT_RSP_POSITION + 2],
                response[RPT_RSP_POSITION + 1], response[RPT_RSP_POSITION]} <= position[31:0];
              {response[RPT_RSP_OPEN_BUY + 3], response[RPT_RSP_OPEN_BUY + 2],
                response[RPT_RSP_OPEN_BUY + 1], response[RPT_RSP_OPEN_BUY]} <= open_buy[31:0];
              {response[RPT_RSP_OPEN_SELL + 3], response[RPT_RSP_OPEN_SELL + 2],
                response[RPT_RSP_OPEN_SELL + 1], response[RPT_RSP_OPEN_SELL]} <= open_sell[31:0];
              tx_length <= 7'd13;
            end
            default: begin
              response[RSP_CODE] <= 8'hE0;
              response[1] <= command;
              tx_length <= 7'd2;
            end
          endcase
          // The ITCH setup reply waits for the book's clear sweep, so a host
          // that waits for B1 never streams into a book that is not ready.
          if (command == 8'h31) state <= WAIT_CLEAR;
          else begin
            tx_start <= 1'b1;
            state <= IDLE;
          end
        end
        // itch_reset is high for this state's first cycle; the sweep starts after it.
        WAIT_CLEAR: if (!itch_reset && !itch_clearing && !tx_busy) begin
          tx_start <= 1'b1;
          state <= IDLE;
        end
        default: state <= IDLE;
      endcase
    end
  end
endmodule

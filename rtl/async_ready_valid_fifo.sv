// Shell-neutral ready/valid clock-domain crossing FIFO.
//
// A shared asynchronous active-low reset is asserted into both domains and is
// released through an independent two-cycle synchronizer in each domain.  The
// binary pointers never cross the boundary: only Gray-coded pointers pass
// through two-flop synchronizers.  DEPTH must be a power of two of at least 4.
module async_ready_valid_fifo #(
    parameter int WIDTH = 64,
    parameter int DEPTH = 16
) (
    input  logic             in_clk,
    input  logic             out_clk,
    input  logic             arst_n,

    input  logic             in_valid,
    output logic             in_ready,
    input  logic [WIDTH-1:0] in_data,

    output logic             out_valid,
    input  logic             out_ready,
    output logic [WIDTH-1:0] out_data
);
    localparam int ADDR_W = $clog2(DEPTH);
    localparam int PTR_W = ADDR_W + 1;

    logic [WIDTH-1:0] memory [0:DEPTH-1];

    (* ASYNC_REG = "TRUE" *) logic [1:0] in_reset_pipe_q;
    (* ASYNC_REG = "TRUE" *) logic [1:0] out_reset_pipe_q;
    logic in_reset, out_reset;

    logic [PTR_W-1:0] write_binary_q, write_gray_q;
    logic [PTR_W-1:0] read_binary_q, read_gray_q;
    (* ASYNC_REG = "TRUE" *) logic [PTR_W-1:0] read_gray_in_sync1_q;
    (* ASYNC_REG = "TRUE" *) logic [PTR_W-1:0] read_gray_in_sync2_q;
    (* ASYNC_REG = "TRUE" *) logic [PTR_W-1:0] write_gray_out_sync1_q;
    (* ASYNC_REG = "TRUE" *) logic [PTR_W-1:0] write_gray_out_sync2_q;

    logic full_q, empty_q;
    logic write_accept, read_accept;
    logic [PTR_W-1:0] write_binary_next, write_gray_next;
    logic [PTR_W-1:0] read_binary_next, read_gray_next;
    logic [PTR_W-1:0] full_compare_gray;

    initial begin
        if (WIDTH < 1 || DEPTH < 4 || (DEPTH & (DEPTH - 1)) != 0)
            $error("async_ready_valid_fifo requires WIDTH >= 1 and power-of-two DEPTH >= 4");
    end

    // Asynchronous assertion prevents either side from accepting traffic once
    // reset is requested.  Deassertion is synchronized independently because
    // the clocks may have unrelated phase and frequency.
    always_ff @(posedge in_clk or negedge arst_n) begin
        if (!arst_n)
            in_reset_pipe_q <= 2'b11;
        else
            in_reset_pipe_q <= {in_reset_pipe_q[0], 1'b0};
    end

    always_ff @(posedge out_clk or negedge arst_n) begin
        if (!arst_n)
            out_reset_pipe_q <= 2'b11;
        else
            out_reset_pipe_q <= {out_reset_pipe_q[0], 1'b0};
    end

    assign in_reset = in_reset_pipe_q[1];
    assign out_reset = out_reset_pipe_q[1];
    assign in_ready = !in_reset && !full_q;
    assign out_valid = !out_reset && !empty_q;
    assign out_data = memory[read_binary_q[ADDR_W-1:0]];
    assign write_accept = in_valid && in_ready;
    assign read_accept = out_valid && out_ready;

    assign write_binary_next = write_binary_q + write_accept;
    assign write_gray_next = (write_binary_next >> 1) ^ write_binary_next;
    assign read_binary_next = read_binary_q + read_accept;
    assign read_gray_next = (read_binary_next >> 1) ^ read_binary_next;

    // A full FIFO is the next write pointer equal to the synchronized read
    // pointer with its two phase bits inverted (standard reflected-Gray test).
    assign full_compare_gray = {
        ~read_gray_in_sync2_q[PTR_W-1:PTR_W-2],
        read_gray_in_sync2_q[PTR_W-3:0]
    };

    always_ff @(posedge in_clk or negedge arst_n) begin
        if (!arst_n) begin
            read_gray_in_sync1_q <= '0;
            read_gray_in_sync2_q <= '0;
        end else if (in_reset) begin
            read_gray_in_sync1_q <= '0;
            read_gray_in_sync2_q <= '0;
        end else begin
            read_gray_in_sync1_q <= read_gray_q;
            read_gray_in_sync2_q <= read_gray_in_sync1_q;
        end
    end

    always_ff @(posedge out_clk or negedge arst_n) begin
        if (!arst_n) begin
            write_gray_out_sync1_q <= '0;
            write_gray_out_sync2_q <= '0;
        end else if (out_reset) begin
            write_gray_out_sync1_q <= '0;
            write_gray_out_sync2_q <= '0;
        end else begin
            write_gray_out_sync1_q <= write_gray_q;
            write_gray_out_sync2_q <= write_gray_out_sync1_q;
        end
    end

    always_ff @(posedge in_clk or negedge arst_n) begin
        if (!arst_n) begin
            write_binary_q <= '0;
            write_gray_q <= '0;
            full_q <= 1'b0;
        end else if (in_reset) begin
            write_binary_q <= '0;
            write_gray_q <= '0;
            full_q <= 1'b0;
        end else begin
            if (write_accept)
                memory[write_binary_q[ADDR_W-1:0]] <= in_data;
            write_binary_q <= write_binary_next;
            write_gray_q <= write_gray_next;
            full_q <= write_gray_next == full_compare_gray;
        end
    end

    always_ff @(posedge out_clk or negedge arst_n) begin
        if (!arst_n) begin
            read_binary_q <= '0;
            read_gray_q <= '0;
            empty_q <= 1'b1;
        end else if (out_reset) begin
            read_binary_q <= '0;
            read_gray_q <= '0;
            empty_q <= 1'b1;
        end else begin
            read_binary_q <= read_binary_next;
            read_gray_q <= read_gray_next;
            empty_q <= read_gray_next == write_gray_out_sync2_q;
        end
    end
endmodule

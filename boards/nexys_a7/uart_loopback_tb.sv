`timescale 1ns/1ps
module uart_loopback_tb;
    reg clk = 0;
    reg resetn = 0;
    reg host_tx = 1;
    wire board_tx;
    wire [1:0] led;
    localparam integer CPB = 16;
    always #5 clk = ~clk;
    fpgafin_nexys_uart_loopback_top #(.CLOCKS_PER_BIT(CPB)) dut (
        .CLK100MHZ(clk), .CPU_RESETN(resetn),
        .UART_TXD_IN(host_tx), .UART_RXD_OUT(board_tx), .LED(led)
    );

    task send_byte(input [7:0] value);
        integer i;
        begin
            host_tx = 0;
            repeat (CPB) @(negedge clk);
            for (i = 0; i < 8; i = i + 1) begin
                host_tx = value[i];
                repeat (CPB) @(negedge clk);
            end
            host_tx = 1;
            repeat (CPB) @(negedge clk);
        end
    endtask

    task receive_byte(input [7:0] expected);
        integer i;
        reg [7:0] value;
        begin
            wait (board_tx == 0);
            repeat (CPB + CPB/2) @(negedge clk);
            for (i = 0; i < 8; i = i + 1) begin
                value[i] = board_tx;
                repeat (CPB) @(negedge clk);
            end
            if (board_tx !== 1) $fatal(1, "bad stop bit");
            if (value !== expected) $fatal(1, "expected %h, got %h", expected, value);
            @(negedge clk);
        end
    endtask

    initial begin
        repeat (5) @(negedge clk);
        resetn = 1;
        repeat (5) @(negedge clk);
        send_byte(8'h00);
        send_byte(8'hA5);
        send_byte(8'hFF);
        for (integer j = 0; j < 32; j = j + 1)
            send_byte((j * 37 + 19) & 8'hFF);
    end
    initial begin
        resetn = 0;
        repeat (10) @(negedge clk);
        receive_byte(8'h00);
        receive_byte(8'hA5);
        receive_byte(8'hFF);
        for (integer j = 0; j < 32; j = j + 1)
            receive_byte((j * 37 + 19) & 8'hFF);
        if (led[1] !== 0) $fatal(1, "unexpected overflow");
        $display("PASS uart_loopback_tb");
        $finish;
    end
    initial begin
        #1000000;
        $fatal(1, "loopback timeout");
    end
endmodule

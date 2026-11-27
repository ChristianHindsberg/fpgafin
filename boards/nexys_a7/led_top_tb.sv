`timescale 1ns/1ps
module led_top_tb;
    reg clk = 0;
    reg resetn = 0;
    wire [7:0] led;
    always #5 clk = ~clk;
    fpgafin_nexys_led_top #(.COUNTER_BIT(2)) dut (
        .CLK100MHZ(clk), .CPU_RESETN(resetn), .LED(led)
    );
    initial begin
        repeat (4) @(negedge clk);
        if (led !== 8'h00) $fatal(1, "LED not reset");
        resetn = 1;
        repeat (6) @(negedge clk);
        if (led !== 8'h01) $fatal(1, "counter did not start: %h", led);
        repeat (4) @(negedge clk);
        if (led !== 8'h02) $fatal(1, "counter rate wrong: %h", led);
        resetn = 0;
        repeat (2) @(negedge clk);
        if (led !== 8'h00) $fatal(1, "button reset failed: %h", led);
        $display("PASS led_top_tb");
        $finish;
    end
endmodule

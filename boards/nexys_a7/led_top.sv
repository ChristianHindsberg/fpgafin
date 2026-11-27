// First physical proof: 100 MHz clock, CPU_RESETN, and eight user LEDs.
module fpgafin_nexys_led_top #(
    parameter integer COUNTER_BIT = 25
) (
    input  wire       CLK100MHZ,
    input  wire       CPU_RESETN,
    output wire [7:0] LED
);
    // Asynchronous assertion, synchronous release of the pushbutton reset.
    (* ASYNC_REG = "TRUE" *) reg [1:0] reset_sync = 2'b00;
    always @(posedge CLK100MHZ or negedge CPU_RESETN) begin
        if (!CPU_RESETN) reset_sync <= 2'b00;
        else reset_sync <= {reset_sync[0], 1'b1};
    end

    reg [COUNTER_BIT+7:0] counter = '0;
    always @(posedge CLK100MHZ) begin
        if (!reset_sync[1]) counter <= '0;
        else counter <= counter + 1'b1;
    end
    assign LED = counter[COUNTER_BIT +: 8];
endmodule

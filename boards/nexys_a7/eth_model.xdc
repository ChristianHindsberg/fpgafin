## Nexys A7-100T Ethernet model design. Pins from Digilent's master XDC at
## commit 00a3404901f35aa9567b01ecb3f2c233b6efe9f4 (same source as led.xdc).
set_property -dict { PACKAGE_PIN E3    IOSTANDARD LVCMOS33 } [get_ports { CLK100MHZ }];
create_clock -add -name sys_clk_pin -period 10.00 -waveform {0 5} [get_ports { CLK100MHZ }];
set_property -dict { PACKAGE_PIN C12   IOSTANDARD LVCMOS33 } [get_ports { CPU_RESETN }];
set_property -dict { PACKAGE_PIN N17   IOSTANDARD LVCMOS33 } [get_ports { BTNC }];
set_property -dict { PACKAGE_PIN M18   IOSTANDARD LVCMOS33 } [get_ports { BTNU }];
set_property -dict { PACKAGE_PIN J15   IOSTANDARD LVCMOS33 } [get_ports { SW[0] }];
set_property -dict { PACKAGE_PIN L16   IOSTANDARD LVCMOS33 } [get_ports { SW[1] }];
set_property -dict { PACKAGE_PIN M13   IOSTANDARD LVCMOS33 } [get_ports { SW[2] }];

set_property -dict { PACKAGE_PIN C9    IOSTANDARD LVCMOS33 } [get_ports { ETH_MDC }];
set_property -dict { PACKAGE_PIN A9    IOSTANDARD LVCMOS33 } [get_ports { ETH_MDIO }];
set_property -dict { PACKAGE_PIN B3    IOSTANDARD LVCMOS33 } [get_ports { ETH_RSTN }];
set_property -dict { PACKAGE_PIN D9    IOSTANDARD LVCMOS33 } [get_ports { ETH_CRSDV }];
set_property -dict { PACKAGE_PIN C11   IOSTANDARD LVCMOS33 } [get_ports { ETH_RXD[0] }];
set_property -dict { PACKAGE_PIN D10   IOSTANDARD LVCMOS33 } [get_ports { ETH_RXD[1] }];
set_property -dict { PACKAGE_PIN B9    IOSTANDARD LVCMOS33 } [get_ports { ETH_TXEN }];
set_property -dict { PACKAGE_PIN A10   IOSTANDARD LVCMOS33 } [get_ports { ETH_TXD[0] }];
set_property -dict { PACKAGE_PIN A8    IOSTANDARD LVCMOS33 } [get_ports { ETH_TXD[1] }];
set_property -dict { PACKAGE_PIN D5    IOSTANDARD LVCMOS33 } [get_ports { ETH_REFCLK }];

set_property -dict { PACKAGE_PIN H17   IOSTANDARD LVCMOS33 } [get_ports { LED[0] }];
set_property -dict { PACKAGE_PIN K15   IOSTANDARD LVCMOS33 } [get_ports { LED[1] }];
set_property -dict { PACKAGE_PIN J13   IOSTANDARD LVCMOS33 } [get_ports { LED[2] }];
set_property -dict { PACKAGE_PIN N14   IOSTANDARD LVCMOS33 } [get_ports { LED[3] }];
set_property -dict { PACKAGE_PIN R18   IOSTANDARD LVCMOS33 } [get_ports { LED[4] }];

set_property -dict { PACKAGE_PIN A3    IOSTANDARD LVCMOS33 } [get_ports { VGA_R[0] }];
set_property -dict { PACKAGE_PIN B4    IOSTANDARD LVCMOS33 } [get_ports { VGA_R[1] }];
set_property -dict { PACKAGE_PIN C5    IOSTANDARD LVCMOS33 } [get_ports { VGA_R[2] }];
set_property -dict { PACKAGE_PIN A4    IOSTANDARD LVCMOS33 } [get_ports { VGA_R[3] }];
set_property -dict { PACKAGE_PIN C6    IOSTANDARD LVCMOS33 } [get_ports { VGA_G[0] }];
set_property -dict { PACKAGE_PIN A5    IOSTANDARD LVCMOS33 } [get_ports { VGA_G[1] }];
set_property -dict { PACKAGE_PIN B6    IOSTANDARD LVCMOS33 } [get_ports { VGA_G[2] }];
set_property -dict { PACKAGE_PIN A6    IOSTANDARD LVCMOS33 } [get_ports { VGA_G[3] }];
set_property -dict { PACKAGE_PIN B7    IOSTANDARD LVCMOS33 } [get_ports { VGA_B[0] }];
set_property -dict { PACKAGE_PIN C7    IOSTANDARD LVCMOS33 } [get_ports { VGA_B[1] }];
set_property -dict { PACKAGE_PIN D7    IOSTANDARD LVCMOS33 } [get_ports { VGA_B[2] }];
set_property -dict { PACKAGE_PIN D8    IOSTANDARD LVCMOS33 } [get_ports { VGA_B[3] }];
set_property -dict { PACKAGE_PIN B11   IOSTANDARD LVCMOS33 } [get_ports { VGA_HS }];
set_property -dict { PACKAGE_PIN B12   IOSTANDARD LVCMOS33 } [get_ports { VGA_VS }];

## RMII timing against the forwarded 50 MHz reference (LAN8720A datasheet:
## outputs valid 2-14 ns after REFCLK; inputs need 4 ns setup and 1.5 ns hold).
create_generated_clock -name eth_refclk -source [get_pins mmcm/CLKOUT1] -multiply_by 1 \
    [get_ports ETH_REFCLK]
set_input_delay -clock eth_refclk -max 14.0 [get_ports {ETH_CRSDV ETH_RXD[*]}]
set_input_delay -clock eth_refclk -min 2.0 [get_ports {ETH_CRSDV ETH_RXD[*]}]
## RX data launched by a REFCLK edge at the PHY pin is sampled on the next
## internal 50 MHz edge, one period after the edge Vivado pairs by default
## (2.5 ns after launch, which no 2-14 ns output could meet). Hold stays
## checked against that default edge.
set_multicycle_path -setup 2 -from [get_clocks eth_refclk] \
    -to [get_clocks -of_objects [get_pins mmcm/CLKOUT0]]
set_output_delay -clock eth_refclk -max 4.0 [get_ports {ETH_TXEN ETH_TXD[*]}]
set_output_delay -clock eth_refclk -min -1.5 [get_ports {ETH_TXEN ETH_TXD[*]}]
## The 50 MHz core clock (CLKOUT2) meets the 50 MHz network clock (CLKOUT0)
## only through eth_core_bridge's Gray-pointer async FIFOs and two-flop reset
## synchronizers. Rather than cutting the crossings with set_clock_groups,
## bound every path between the clocks to one network period (FIFO memory to
## the read side, pointers, resets), and bound the skew of each Gray pointer
## bus to half of it so a synchronizer never samples two changed bits. Check
## the Vivado log for "No cells matched": an empty filter drops a constraint.
set net_clk [get_clocks -of_objects [get_pins mmcm/CLKOUT0]]
set core_clk [get_clocks -of_objects [get_pins mmcm/CLKOUT2]]
set_max_delay -datapath_only -from $net_clk -to $core_clk 20.0
set_max_delay -datapath_only -from $core_clk -to $net_clk 20.0
set_bus_skew -from [get_cells -hierarchical -filter {NAME =~ */bridge/rx_fifo/write_gray_q_reg[*]}] \
    -to [get_cells -hierarchical -filter {NAME =~ */bridge/rx_fifo/write_gray_out_sync1_q_reg[*]}] 10.0
set_bus_skew -from [get_cells -hierarchical -filter {NAME =~ */bridge/rx_fifo/read_gray_q_reg[*]}] \
    -to [get_cells -hierarchical -filter {NAME =~ */bridge/rx_fifo/read_gray_in_sync1_q_reg[*]}] 10.0
set_bus_skew -from [get_cells -hierarchical -filter {NAME =~ */bridge/tx_fifo/write_gray_q_reg[*]}] \
    -to [get_cells -hierarchical -filter {NAME =~ */bridge/tx_fifo/write_gray_out_sync1_q_reg[*]}] 10.0
set_bus_skew -from [get_cells -hierarchical -filter {NAME =~ */bridge/tx_fifo/read_gray_q_reg[*]}] \
    -to [get_cells -hierarchical -filter {NAME =~ */bridge/tx_fifo/read_gray_in_sync1_q_reg[*]}] 10.0
set_false_path -from [get_ports {CPU_RESETN BTNC BTNU SW[*]}]
set_false_path -to [get_ports {LED[*] ETH_RSTN ETH_MDC ETH_MDIO VGA_*}]

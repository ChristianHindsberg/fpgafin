# Board-level simulation and lint for the Nexys A7 designs (no Vivado needed).
#
#   make -C boards/nexys_a7 sim     # LED and UART loopback testbenches
#   make -C boards/nexys_a7 lint    # verilator -Wall on all three board tops
#
# The model packet engine (all 105 smoke vectors through the UART ABI) is
# simulated by tests/test_nexys_model_packet.py because its stimulus is
# generated from the golden bundle.

IVERILOG ?= iverilog
VVP      ?= vvp
VERILATOR ?= verilator
BUILD_DIR ?= build
ROOT := ../..

UART  := uart_rx.sv uart_tx.sv
MODEL := $(UART) model_packet_engine.sv model_uart_top.sv \
         $(ROOT)/rtl/int8_affine_layer.sv $(ROOT)/rtl/int8_mlp_head_3layer.sv \
         $(ROOT)/rtl/int8_two_head_mlp_3layer.sv \
         $(ROOT)/rtl/generated/fpgafin_provisional_student.sv
# Register initial values are the intended FPGA power-on state, so PROCASSINIT
# is silenced. Verilator added that warning after 5.020 (Ubuntu 24.04's package),
# which rejects the unknown flag; pass it only when this Verilator accepts it.
PROCASSINIT := $(shell $(VERILATOR) -Wno-PROCASSINIT --version >/dev/null 2>&1 && echo -Wno-PROCASSINIT)
# Verilator 5.020 also reports WIDTHEXPAND inside sized casts such as
# 64'(ask_best - bid_best), whose context already widens the operands; newer
# releases do not. With such an old Verilator only, that warning is dropped;
# the full width lint runs on both supported Verilator versions.
LEGACY_LINT := $(if $(PROCASSINIT),,-Wno-WIDTHEXPAND)
LINT_FLAGS := --lint-only -Wall -Wno-DECLFILENAME $(PROCASSINIT) $(LEGACY_LINT)

ITCH_RTL := $(ROOT)/rtl/risk_gate.sv \
       $(ROOT)/rtl/itch_parser.sv $(ROOT)/rtl/itch_book.sv \
       $(ROOT)/rtl/itch_decision_engine.sv $(ROOT)/rtl/int8_affine_layer.sv \
       $(ROOT)/rtl/int8_mlp_head_3layer.sv $(ROOT)/rtl/int8_two_head_mlp_3layer.sv \
       $(ROOT)/rtl/generated/fpgafin_itch_serial.sv \
       $(ROOT)/rtl/generated/fpgafin_itch_pipelined.sv \
       $(ROOT)/rtl/generated/fpgafin_itch_tree.sv
ETH := rmii_rx.sv rmii_tx.sv udp_rx.sv udp_tx.sv eth_engine.sv itch_system_core.sv \
       eth_core_bridge.sv eth_model_core.sv eth_model_top.sv vga_dashboard.sv \
       $(ROOT)/rtl/async_ready_valid_fifo.sv $(ITCH_RTL)
UART_ITCH := uart_rx.sv uart_tx.sv uart_payload_link.sv eth_engine.sv itch_system_core.sv \
       vga_dashboard.sv uart_itch_top.sv $(ITCH_RTL)

.PHONY: sim lint lint-eth sim-led sim-uart clean

sim: sim-led sim-uart

sim-led:
	@mkdir -p $(BUILD_DIR)
	$(IVERILOG) -g2012 -s led_top_tb -o $(BUILD_DIR)/led.vvp led_top.sv led_top_tb.sv
	$(VVP) -n $(BUILD_DIR)/led.vvp

sim-uart:
	@mkdir -p $(BUILD_DIR)
	$(IVERILOG) -g2012 -s uart_loopback_tb -o $(BUILD_DIR)/uart.vvp \
	    $(UART) uart_loopback_top.sv uart_loopback_tb.sv
	$(VVP) -n $(BUILD_DIR)/uart.vvp

lint:
	$(VERILATOR) $(LINT_FLAGS) --top-module fpgafin_nexys_led_top led_top.sv
	$(VERILATOR) $(LINT_FLAGS) --top-module fpgafin_nexys_uart_loopback_top \
	    $(UART) uart_loopback_top.sv
	$(VERILATOR) $(LINT_FLAGS) --top-module fpgafin_nexys_model_uart_top $(MODEL)
	@if [ -f $(ROOT)/rtl/generated/fpgafin_itch_tree.sv ]; then $(MAKE) --no-print-directory lint-eth; \
	else echo "SKIP lint-eth: run src.commands.generate_itch_rtl first"; fi

# The Ethernet design needs the generated itch-v1 model cores.
lint-eth:
	$(VERILATOR) $(LINT_FLAGS) -Wno-UNUSEDSIGNAL -Wno-UNUSEDPARAM \
	    --top-module fpgafin_nexys_eth_top $(ETH)
	$(VERILATOR) $(LINT_FLAGS) -Wno-UNUSEDSIGNAL -Wno-UNUSEDPARAM \
	    --top-module fpgafin_nexys_uart_itch_top $(UART_ITCH)

clean:
	rm -rf $(BUILD_DIR)

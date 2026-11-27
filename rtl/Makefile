# RTL testbench regression harness.
#
# Every *_tb.sv in this directory has one dedicated target that compiles the
# testbench with its RTL dependencies via iverilog (SystemVerilog 2012) and
# runs the produced binary with vvp. Each testbench uses $fatal(1, ...) on
# failure, which makes vvp exit nonzero; a $finish after a $display("PASS")
# (or similar) exits zero.
#
# Usage:
#   make -C rtl sim-all                          # run every testbench
#   make -C rtl sim-int8-affine-layer            # run one testbench
#   make -C rtl clean                            # remove build artifacts
#
# Requirements:
#   iverilog and vvp on PATH (oss-cad-suite ships both).

IVERILOG ?= iverilog
VVP      ?= vvp
IVFLAGS  ?= -g2012 -Wall

BUILD_DIR := build

# Testbench stems: every <stem>_tb.sv in this directory. A testbench compiles
# <stem>.sv by default; list extra files in DEPS_<stem> only when the module
# under test instantiates other modules (none of the current ones do).
TB_STEMS := $(sort $(patsubst %_tb.sv,%,$(wildcard *_tb.sv)))
DEPS = $(if $(DEPS_$(1)),$(DEPS_$(1)),$(1).sv)

# Convert underscores to hyphens for target names, e.g.
# int8_affine_layer -> sim-int8-affine-layer.
sim_target = sim-$(subst _,-,$(1))

SIM_TARGETS := $(foreach s,$(TB_STEMS),$(call sim_target,$(s)))

.PHONY: sim-all clean $(SIM_TARGETS)

sim-all: $(SIM_TARGETS)
	@echo "OK: $(words $(SIM_TARGETS)) testbench(es) passed."

# Template that emits one .PHONY target per testbench. The recipe compiles
# the testbench with its dependency list, then runs vvp. make itself aborts
# on any nonzero recipe line.
define TB_RULE
$(call sim_target,$(1)): $$(BUILD_DIR)/$(1)_tb.vvp
	@echo "-- run $(1)_tb"
	@$$(VVP) -n $$<

$$(BUILD_DIR)/$(1)_tb.vvp: $(1)_tb.sv $(call DEPS,$(1)) | $$(BUILD_DIR)
	@echo "-- compile $(1)_tb"
	@$$(IVERILOG) $$(IVFLAGS) -o $$@ $(call DEPS,$(1)) $(1)_tb.sv
endef

$(foreach s,$(TB_STEMS),$(eval $(call TB_RULE,$(s))))

$(BUILD_DIR):
	@mkdir -p $@

clean:
	@rm -rf $(BUILD_DIR)

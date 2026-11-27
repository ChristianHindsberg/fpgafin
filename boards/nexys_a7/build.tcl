# Non-project Vivado build for every Nexys A7 design.
#
#   vivado -mode batch -source build.tcl -tclargs <design> <out_dir> [part] [generated_dir]
#
# Prefer boards/nexys_a7/build.sh, which locates Vivado, captures the log, and
# writes the provenance manifest. Designs: led, uart, model, eth, uart_itch. Part
# defaults to
# the 100T. For a Nexys A7-50T pass its part (Digilent's board file lists
# xc7a50ticsg324-1L; confirm against the board marking). Pins are identical.
# generated_dir (eth and uart_itch only; default rtl/generated, relative to the
# repository root or absolute) holds the three fpgafin_itch_*.sv model cores,
# for example a protection tree from generate_itch_rtl --tree-artifact; it is
# written to generated_dir.txt for the manifest.
# The script fails after writing reports if routed timing is not met.

if {[llength $argv] < 2 || [llength $argv] > 4} {
    error "usage: build.tcl <led|uart|model|eth|uart_itch> <out_dir> \[part\] \[generated_dir\]"
}
set design [lindex $argv 0]
set out_dir [file normalize [lindex $argv 1]]
set part [expr {[llength $argv] >= 3 ? [lindex $argv 2] : "xc7a100tcsg324-1"}]
set generated [expr {[llength $argv] == 4 ? [lindex $argv 3] : "rtl/generated"}]
set repo_root [file normalize [file join [file dirname [info script]] ../..]]
if {$generated ne "rtl/generated" && $design ni {eth uart_itch}} {
    error "generated_dir applies to eth and uart_itch only, not '$design'"
}

set board boards/nexys_a7
set uart [list $board/uart_rx.sv $board/uart_tx.sv]
switch -- $design {
    led {
        set top fpgafin_nexys_led_top
        set sources [list $board/led_top.sv]
        set xdc $board/led.xdc
    }
    uart {
        set top fpgafin_nexys_uart_loopback_top
        set sources [concat $uart [list $board/uart_loopback_top.sv]]
        set xdc $board/uart_loopback.xdc
    }
    model {
        set top fpgafin_nexys_model_uart_top
        set sources [concat $uart [list \
            $board/model_packet_engine.sv \
            $board/model_uart_top.sv \
            rtl/int8_affine_layer.sv \
            rtl/int8_mlp_head_3layer.sv \
            rtl/int8_two_head_mlp_3layer.sv \
            rtl/generated/fpgafin_provisional_student.sv]]
        set xdc $board/model_uart.xdc
    }
    eth {
        # Ethernet model design; the three model cores are generated from the
        # selected itch-v1 artifacts by python -m src.commands.generate_itch_rtl.
        set top fpgafin_nexys_eth_top
        set sources [list \
            $board/rmii_rx.sv $board/rmii_tx.sv $board/udp_rx.sv $board/udp_tx.sv \
            $board/eth_engine.sv $board/itch_system_core.sv $board/eth_core_bridge.sv \
            $board/eth_model_core.sv $board/eth_model_top.sv $board/vga_dashboard.sv \
            rtl/async_ready_valid_fifo.sv rtl/risk_gate.sv rtl/itch_parser.sv rtl/itch_book.sv \
            rtl/itch_decision_engine.sv rtl/int8_affine_layer.sv \
            rtl/int8_mlp_head_3layer.sv rtl/int8_two_head_mlp_3layer.sv \
            $generated/fpgafin_itch_serial.sv $generated/fpgafin_itch_pipelined.sv \
            $generated/fpgafin_itch_tree.sv]
        set xdc $board/eth_model.xdc
    }
    uart_itch {
        # The itch-v1 system over the USB-UART (1 Mbaud), same core as eth.
        set top fpgafin_nexys_uart_itch_top
        set sources [list \
            $board/uart_rx.sv $board/uart_tx.sv $board/uart_payload_link.sv \
            $board/eth_engine.sv $board/itch_system_core.sv $board/vga_dashboard.sv \
            $board/uart_itch_top.sv \
            rtl/risk_gate.sv rtl/itch_parser.sv rtl/itch_book.sv \
            rtl/itch_decision_engine.sv rtl/int8_affine_layer.sv \
            rtl/int8_mlp_head_3layer.sv rtl/int8_two_head_mlp_3layer.sv \
            $generated/fpgafin_itch_serial.sv $generated/fpgafin_itch_pipelined.sv \
            $generated/fpgafin_itch_tree.sv]
        set xdc $board/uart_itch.xdc
    }
    default { error "unknown design '$design' (expected led, uart, model, eth, or uart_itch)" }
}

file mkdir $out_dir
proc write_text {path text} {
    set handle [open $path w]
    puts $handle $text
    close $handle
}
# Inputs consumed by this build; manifest.py hashes exactly these files.
write_text [file join $out_dir sources.txt] [join [concat $sources [list $xdc]] "\n"]
write_text [file join $out_dir tool_version.txt] [version -short]
write_text [file join $out_dir part.txt] $part
if {$design in {eth uart_itch}} { write_text [file join $out_dir generated_dir.txt] $generated }

foreach source $sources { read_verilog -sv [file join $repo_root $source] }
read_xdc [file join $repo_root $xdc]

synth_design -top $top -part $part
report_utilization -file [file join $out_dir utilization_synth.rpt]
opt_design
place_design
phys_opt_design
route_design
report_utilization -file [file join $out_dir utilization_route.rpt]
report_timing_summary -max_paths 10 -file [file join $out_dir timing_route.rpt]
report_drc -file [file join $out_dir drc_route.rpt]
report_power -file [file join $out_dir power_route.rpt]
write_checkpoint -force [file join $out_dir ${design}_route.dcp]

# Worst slack of the given type, or "none" when no constrained path exists.
proc worst_slack {delay_type} {
    set path [get_timing_paths -delay_type $delay_type -max_paths 1]
    if {![llength $path]} { return none }
    set slack [get_property SLACK $path]
    return [expr {[string is double -strict $slack] ? $slack : "none"}]
}
set wns [worst_slack max]
set whs [worst_slack min]
write_text [file join $out_dir timing_summary.txt] "wns_ns $wns\nwhs_ns $whs"
if {$wns eq "none"} { error "no constrained setup path found; check the XDC clock" }
if {$wns < 0 || ($whs ne "none" && $whs < 0)} {
    error "routed timing not met: WNS=$wns ns WHS=$whs ns; no bitstream written"
}

write_bitstream -force [file join $out_dir fpgafin_nexys_${design}.bit]
puts "BUILD_OK $design $part WNS=$wns WHS=$whs"

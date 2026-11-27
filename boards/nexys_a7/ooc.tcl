# Out-of-context implementation of one block, for per-block resources, slack
# and power (no I/O constraints, vectorless power):
#
#   vivado -mode batch -source ooc.tcl -tclargs <core> <out_dir> [period_ns] [part] [generated_dir]
#
# Prefer boards/nexys_a7/build.sh ooc-<core> [out_dir] [period_ns], which
# locates Vivado, captures the log, and writes manifest.json. Cores: tree,
# pipelined, serial, book, parser, risk-gate, engine. The period defaults to
# 20 ns (50 MHz); the part to the 100T. The clock (port clk) constrains
# synthesis as well as implementation. Flow: synth -> opt -> place -> route.
# generated_dir (tree, pipelined and serial only; default rtl/generated,
# relative to the repository root or absolute) holds fpgafin_itch_<core>.sv,
# for example the T69 saving tree; it is written to
# generated_dir.txt for the manifest (build.sh: GENERATED_DIR).
#
# The routed period minus WNS is written as achievable_period_ns: the period
# this placement and routing would meet. It is not an Fmax; a different
# constraint gives a different placement, so build at the period of interest.
# Negative slack does not fail the run (the 10 ns builds are expected to miss).

if {[llength $argv] < 2 || [llength $argv] > 5} {
    error "usage: ooc.tcl <core> <out_dir> \[period_ns\] \[part\] \[generated_dir\]"
}
set core [lindex $argv 0]
set out_dir [file normalize [lindex $argv 1]]
set period [expr {[llength $argv] >= 3 ? [lindex $argv 2] : "20"}]
set part [expr {[llength $argv] >= 4 ? [lindex $argv 3] : "xc7a100tcsg324-1"}]
set generated [expr {[llength $argv] == 5 ? [lindex $argv 4] : "rtl/generated"}]
if {![string is double -strict $period] || $period <= 0} {
    error "period_ns must be a positive number of nanoseconds, got '$period'"
}
if {$generated ne "rtl/generated" && $core ni {tree pipelined serial}} {
    error "generated_dir applies to tree, pipelined and serial only, not '$core'"
}
set repo_root [file normalize [file join [file dirname [info script]] ../..]]

set serial_mlp [list rtl/int8_affine_layer.sv rtl/int8_mlp_head_3layer.sv \
    rtl/int8_two_head_mlp_3layer.sv]
switch -- $core {
    tree      { set top fpgafin_itch_tree;      set sources [list $generated/fpgafin_itch_tree.sv] }
    pipelined { set top fpgafin_itch_pipelined; set sources [list $generated/fpgafin_itch_pipelined.sv] }
    serial {
        set top fpgafin_itch_serial
        set sources [concat $serial_mlp [list $generated/fpgafin_itch_serial.sv]]
    }
    book      { set top itch_book;              set sources [list rtl/itch_book.sv] }
    parser    { set top itch_parser;            set sources [list rtl/itch_parser.sv] }
    risk-gate { set top risk_gate;              set sources [list rtl/risk_gate.sv] }
    engine {
        # Parser, book, quantizer, posting rule and risk gate, without the
        # model cores (their heads are inputs of the block).
        set top itch_decision_engine
        set sources [list rtl/itch_parser.sv rtl/itch_book.sv rtl/risk_gate.sv \
            rtl/itch_decision_engine.sv]
    }
    default {
        error "unknown core '$core' (expected tree, pipelined, serial, book, parser, risk-gate or engine)"
    }
}

file mkdir $out_dir
proc write_text {path text} {
    set handle [open $path w]
    puts $handle $text
    close $handle
}
# Inputs consumed by this build; manifest.py hashes exactly these files.
write_text [file join $out_dir sources.txt] [join $sources "\n"]
write_text [file join $out_dir tool_version.txt] [version -short]
write_text [file join $out_dir part.txt] $part
if {$core in {tree pipelined serial}} { write_text [file join $out_dir generated_dir.txt] $generated }
set xdc [file join $out_dir ooc_clock.xdc]
write_text $xdc "create_clock -name clk -period $period \[get_ports clk\]"

foreach source $sources { read_verilog -sv [file join $repo_root $source] }
read_xdc $xdc
synth_design -top $top -part $part -mode out_of_context -flatten_hierarchy rebuilt
report_utilization -file [file join $out_dir utilization_synth.rpt]
opt_design
place_design
route_design
report_utilization -file [file join $out_dir utilization_route.rpt]
report_timing_summary -max_paths 10 -file [file join $out_dir timing_route.rpt]
report_drc -file [file join $out_dir drc_route.rpt]
report_power -file [file join $out_dir power_route.rpt]

# Worst slack of the given type, or "none" when no constrained path exists.
proc worst_slack {delay_type} {
    set path [get_timing_paths -delay_type $delay_type -max_paths 1]
    if {![llength $path]} { return none }
    set slack [get_property SLACK $path]
    return [expr {[string is double -strict $slack] ? $slack : "none"}]
}
set wns [worst_slack max]
set whs [worst_slack min]
if {$wns eq "none"} { error "no constrained setup path found; is the clock port named clk?" }
set achievable [format %.3f [expr {$period - $wns}]]
write_text [file join $out_dir timing_summary.txt] [join [list \
    "core $core" "top $top" "period_ns $period" "wns_ns $wns" "whs_ns $whs" \
    "achievable_period_ns $achievable"] "\n"]
puts "OOC_DONE $core $top period=$period WNS=$wns WHS=$whs achievable_period_at_this_placement=$achievable"

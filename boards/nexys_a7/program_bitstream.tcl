# vivado -mode batch -source program_bitstream.tcl -tclargs <bitstream> [device_pattern]
# Prefer program.sh, which locates Vivado and keeps a programming log.
if {[llength $argv] < 1 || [llength $argv] > 2} {
    error "usage: program_bitstream.tcl <bitstream> \[device_pattern\]"
}
set bitstream [file normalize [lindex $argv 0]]
set pattern [expr {[llength $argv] == 2 ? [lindex $argv 1] : "xc7a100t*"}]
if {![file isfile $bitstream]} { error "bitstream not found: $bitstream" }
puts "Vivado [version -short]"
open_hw_manager
connect_hw_server
open_hw_target
set devices [get_hw_devices -filter "PART =~ $pattern"]
if {[llength $devices] != 1} {
    error "expected exactly one connected $pattern device; found [llength $devices]: [get_hw_devices]"
}
set device [lindex $devices 0]
current_hw_device $device
set_property PROGRAM.FILE $bitstream $device
program_hw_devices $device
puts "PROGRAMMED $device from $bitstream"
close_hw_target
disconnect_hw_server
close_hw_manager

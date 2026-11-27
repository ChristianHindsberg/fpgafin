#!/usr/bin/env bash
# Program a connected Nexys A7 over JTAG.
#
#   boards/nexys_a7/program.sh <bitstream.bit> [device_pattern]
#
# device_pattern defaults to xc7a100t*; use xc7a50t* for a Nexys A7-50T.
set -euo pipefail
board_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bitstream="$(realpath "${1:?usage: program.sh <bitstream.bit> [device_pattern]}")"
pattern="${2:-xc7a100t*}"
[[ -f "$bitstream" ]] || { echo "bitstream not found: $bitstream" >&2; exit 2; }
source "$board_dir/vivado_env.sh"
run_vivado "$board_dir/program_bitstream.tcl" "$bitstream" "$pattern" 2>&1 \
    | tee "$(dirname "$bitstream")/program.log"
grep -q '^PROGRAMMED ' "$(dirname "$bitstream")/program.log"

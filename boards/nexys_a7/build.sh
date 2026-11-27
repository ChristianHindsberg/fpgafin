#!/usr/bin/env bash
# Build one Nexys A7 design with Vivado and record its provenance manifest.
#
#   boards/nexys_a7/build.sh <led|uart|model|eth|uart_itch> [out_dir] [part]
#   boards/nexys_a7/build.sh ooc-<core> [out_dir] [period_ns] [part]
#
# Full designs go to results/nexys-a7-<design>/ by default. Out-of-context
# block builds (ooc.tcl; core: tree, pipelined, serial, book, parser,
# risk-gate, engine) take a clock period in ns (default 20) and go to
# results/nexys-a7-ooc-<core>-<period>ns/; pass "" as out_dir to keep that
# default with another period. results/ is ignored by Git.
#
# GENERATED_DIR=<dir> (eth and uart_itch) builds the three model cores from
# <dir>/fpgafin_itch_{serial,pipelined,tree}.sv instead of rtl/generated, for
# example a protection tree from generate_itch_rtl --tree-artifact:
#
#   GENERATED_DIR=results/itch-protection-rtl boards/nexys_a7/build.sh eth \
#       results/nexys-a7-eth-protection
#
# The manifest records the directory, its fpgafin_itch_models.json and tree_role.
#
# For ooc-tree, ooc-pipelined and ooc-serial, GENERATED_DIR=<dir> builds the
# core from <dir>/fpgafin_itch_<core>.sv instead of rtl/generated (for example
# the T69 saving tree). The default out_dir then gains the directory name, and
# the manifest records the directory and its fpgafin_itch_models.json:
#
#   GENERATED_DIR=results/t69-saving-tree-rtl boards/nexys_a7/build.sh ooc-tree
set -euo pipefail
board_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root_dir="$(cd "$board_dir/../.." && pwd)"
usage="usage: build.sh <led|uart|model|eth|uart_itch> [out_dir] [part]
       build.sh ooc-<tree|pipelined|serial|book|parser|risk-gate|engine> [out_dir] [period_ns] [part]"
design="${1:-}"
[[ -n "$design" ]] || { echo "$usage" >&2; exit 2; }
part_default=xc7a100tcsg324-1
case "$design" in
    led|uart|model|eth|uart_itch)
        out_dir="${2:-$root_dir/results/nexys-a7-$design}"
        part="${3:-$part_default}"
        tcl="$board_dir/build.tcl"
        tcl_args=("$design" OUT_DIR "$part")
        done_marker="^BUILD_OK $design "
        if [[ -n "${GENERATED_DIR:-}" ]]; then
            [[ "$design" == eth || "$design" == uart_itch ]] \
                || { echo "GENERATED_DIR applies to eth and uart_itch only" >&2; exit 2; }
            generated="$(cd "$GENERATED_DIR" && pwd)" \
                || { echo "GENERATED_DIR not found: $GENERATED_DIR" >&2; exit 2; }
            for core in serial pipelined tree; do
                [[ -f "$generated/fpgafin_itch_$core.sv" ]] \
                    || { echo "missing $generated/fpgafin_itch_$core.sv" >&2; exit 2; }
            done
            # Repository-relative when inside it, so sources.txt stays portable.
            [[ "$generated" == "$root_dir"/* ]] && generated="${generated#"$root_dir"/}"
            tcl_args+=("$generated")
        fi
        ;;
    ooc-tree|ooc-pipelined|ooc-serial|ooc-book|ooc-parser|ooc-risk-gate|ooc-engine)
        core="${design#ooc-}"
        period="${3:-20}"
        [[ "$period" =~ ^[0-9]+([.][0-9]+)?$ && ! "$period" =~ ^0+([.]0+)?$ ]] \
            || { echo "period_ns must be a positive number, got '$period'" >&2; exit 2; }
        label="$core"
        generated=""
        if [[ -n "${GENERATED_DIR:-}" ]]; then
            [[ "$core" == tree || "$core" == pipelined || "$core" == serial ]] \
                || { echo "GENERATED_DIR applies to ooc-tree, ooc-pipelined, ooc-serial" >&2
                     exit 2; }
            generated="$(cd "$GENERATED_DIR" && pwd)" \
                || { echo "GENERATED_DIR not found: $GENERATED_DIR" >&2; exit 2; }
            [[ -f "$generated/fpgafin_itch_$core.sv" ]] \
                || { echo "missing $generated/fpgafin_itch_$core.sv" >&2; exit 2; }
            label="$core-$(basename "$generated")"
            # Repository-relative when inside it, so sources.txt stays portable.
            [[ "$generated" == "$root_dir"/* ]] && generated="${generated#"$root_dir"/}"
        fi
        out_dir="${2:-$root_dir/results/nexys-a7-ooc-$label-${period}ns}"
        part="${4:-$part_default}"
        tcl="$board_dir/ooc.tcl"
        tcl_args=("$core" OUT_DIR "$period" "$part")
        [[ -z "$generated" ]] || tcl_args+=("$generated")
        done_marker="^OOC_DONE $core "
        ;;
    *) echo "unknown design: $design" >&2; echo "$usage" >&2; exit 2 ;;
esac
mkdir -p "$out_dir"
out_dir="$(cd "$out_dir" && pwd)"
tcl_args[1]="$out_dir"
source "$board_dir/vivado_env.sh"

(cd "$out_dir" && run_vivado "$tcl" "${tcl_args[@]}") 2>&1 | tee "$out_dir/vivado.log"
grep -q "$done_marker" "$out_dir/vivado.log" \
    || { echo "Vivado build failed; see $out_dir/vivado.log" >&2; exit 1; }
# Prefer the project venv; on Windows, python3 is often the Store stub.
python="${PYTHON:-}"
for candidate in "$root_dir/.venv/Scripts/python.exe" "$root_dir/.venv/bin/python" python3; do
    if [[ -z "$python" ]] && "$candidate" -c '' 2>/dev/null; then python="$candidate"; fi
done
"${python:-python3}" "$board_dir/manifest.py" "$out_dir" "$design"
if [[ "$design" == ooc-* ]]; then
    grep "^OOC_DONE" "$out_dir/vivado.log" >&2
    echo "Wrote $out_dir/manifest.json (out of context, ${period} ns)" >&2
else
    echo "Wrote $out_dir/fpgafin_nexys_$design.bit and manifest.json" >&2
fi

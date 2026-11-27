#!/usr/bin/env bash
# Run every check that needs only open-source tools (no Vivado, no board):
# Python reference tests, the C++ oracle, all RTL testbenches under rtl/, and
# the Nexys board simulations and lint, and the formal proofs. Exits nonzero on
# the first failure.
#
# Skips are never reported as passes: pytest lists failures, errors and skip reasons (-rfEs), the
# board lint and formal steps echo their SKIP lines, and the final line states
# how many skips there were. The C++, RTL and board steps do not skip: a
# missing cmake, iverilog or verilator fails the run.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
build="${FPGAFIN_CHECK_DIR:-$root/build/check}"
cd "$root"

logdir="$(mktemp -d)"
trap 'rm -rf "$logdir"' EXIT
skipped=0
skip_notes=()

echo "== Python reference tests"
uv run --locked pytest -q -rfEs 2>&1 | tee "$logdir/pytest.log"
# Summary line, e.g. "== 512 passed, 7 skipped in 30.1s ==" or "512 passed, 7 skipped in 30s".
py_skips="$(tail -n 5 "$logdir/pytest.log" | sed -n 's/.*[^0-9]\([0-9][0-9]*\) skipped.*/\1/p' | tail -n 1)"
py_skips="${py_skips:-0}"
if [ "$py_skips" -gt 0 ]; then
    skipped=$((skipped + py_skips))
    skip_notes+=("pytest: $py_skips skipped (reasons in the SKIPPED lines above)")
fi

echo "== C++ oracle (Release)"
rm -rf "$build/cpp"
cmake -S "$root" -B "$build/cpp" -DCMAKE_BUILD_TYPE=Release >/dev/null
cmake --build "$build/cpp" -j"$(nproc)" >/dev/null
ctest --test-dir "$build/cpp" --output-on-failure

echo "== RTL testbenches (rtl/)"
make -C rtl sim-all BUILD_DIR="$build/rtl"

echo "== Nexys A7 board simulation and lint"
make -C boards/nexys_a7 sim lint BUILD_DIR="$build/board" 2>&1 | tee "$logdir/board.log"
while IFS= read -r line; do
    skipped=$((skipped + 1))
    skip_notes+=("board: SKIPPED ${line#SKIP }")
done < <(grep '^SKIP' "$logdir/board.log" || true)

echo "== Formal proofs (yosys + yosys-smtbmc; skipped when the tools are missing)"
uv run --locked python formal/run_formal.py --skip-missing 2>&1 | tee "$logdir/formal.log"
if grep -q '^SKIP formal' "$logdir/formal.log"; then
    skipped=$((skipped + 1))
    reason="$(sed -n 's/^SKIP formal: //p' "$logdir/formal.log" | head -n 1)"
    skip_notes+=("formal: SKIPPED all proofs (missing tool: $reason)")
fi

if [ "$skipped" -gt 0 ]; then
    echo "== Skipped"
    for note in "${skip_notes[@]}"; do
        echo "  $note"
    done
    echo "ALL CHECKS PASSED ($skipped skipped: see above)"
else
    echo "ALL CHECKS PASSED (0 skipped)"
fi

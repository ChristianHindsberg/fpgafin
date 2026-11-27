# Sourced by build.sh and program.sh. Defines run_vivado <tcl> <tclargs...>,
# which runs Vivado in batch mode from the current directory.
#
# Vivado is taken from $VIVADO, then PATH, then (under WSL or Git Bash) the
# newest Windows install below C:\AMDDesignTools, C:\AMD, or C:\Xilinx. Any
# version is accepted; build.tcl records the actual version.
vivado="${VIVADO:-$(command -v vivado || true)}"
if grep -qi microsoft /proc/version 2>/dev/null; then
    windows_drive=/mnt/c
elif command -v cygpath >/dev/null; then
    windows_drive=/c
fi
if [[ -z "$vivado" && -n "${windows_drive:-}" ]]; then
    vivado="$(ls -d "$windows_drive"/AMDDesignTools/*/Vivado/bin/vivado.bat \
        "$windows_drive"/AMD/*/Vivado/bin/vivado.bat \
        "$windows_drive"/Xilinx/Vivado/*/bin/vivado.bat 2>/dev/null | sort -V | tail -n 1 || true)"
fi
[[ -n "$vivado" ]] || { echo 'Vivado not found; set VIVADO=/path/to/vivado' >&2; exit 2; }
echo "Using Vivado: $vivado" >&2

# Path arguments must be absolute; under Windows Vivado they are translated.
run_vivado() {
    local script="$1"; shift
    if [[ "${windows_drive:-}" == /c ]]; then
        # Git Bash: the working directory is already a Windows path.
        local args=() arg
        for arg in "$@"; do
            if [[ "$arg" == /* ]]; then args+=("$(cygpath -w "$arg")"); else args+=("$arg"); fi
        done
        MSYS2_ARG_CONV_EXCL='*' "$vivado" -mode batch -nojournal -nolog \
            -source "$(cygpath -w "$script")" -tclargs "${args[@]}"
    elif [[ "$vivado" == *.bat || "$vivado" == *.exe ]]; then
        # cmd.exe cannot use a \\wsl$ working directory, so Vivado's scratch
        # files go to a Windows temp directory instead.
        local win_tmp args=() arg
        win_tmp="$(wslpath "$(cmd.exe /c 'echo %TEMP%' 2>/dev/null | tr -d '\r')")/fpgafin-vivado"
        mkdir -p "$win_tmp"
        for arg in "$@"; do
            if [[ "$arg" == /* ]]; then args+=("$(wslpath -w "$arg")"); else args+=("$arg"); fi
        done
        (cd "$win_tmp" && cmd.exe /c "$(wslpath -w "$vivado")" -mode batch -nojournal -nolog \
            -source "$(wslpath -w "$script")" -tclargs "${args[@]}")
    else
        "$vivado" -mode batch -nojournal -nolog -source "$script" -tclargs "$@"
    fi
}

#!/usr/bin/env bash
# Reproduce the FPGAFIN results in stages. See docs/REPRODUCE.md.
#
#   scripts/reproduce.sh [--dry-run] <stage>...
#   scripts/reproduce.sh --list
#
# Stages, in dependency order:
#   setup         uv sync --locked
#   data          download the 5 + 3 ITCH day files (resumable), SHA-256 check against
#                 manifests/itch-<day>.json, scan, extract the fixed universe, build datasets;
#                 then data-extra
#   data-extra    only the approved days of manifests/itch-extra-days.json (DAYS_OLDER,
#                 DAYS_SEALED): download, md5/SHA-256 computed locally when the server's
#                 .md5sum/.done return 404, scan, universe, extract, date check, delete raw
#   data-venues   the 4 BX/PSX day files of manifests/itch-venues.json (T76): download
#                 (resumable) and SHA-256 check against the manifest; nothing else
#   data-iex      the 6 IEX DEEP+ (DPLS) pcaps of manifests/iex-dpls-v1.json (T77-T79): a
#                 fresh pre-signed link per day from the HIST API, download, size and SHA-256 check
#   train         train itch-v1 with the value teachers (itch_train --value-teachers) into
#                 results/itch-models, the models the research stages read; regenerate the
#                 model RTL into results/full-run/rtl-generated, compare with rtl/generated
#   curve         C++ oracle build, CPU latency benchmark, latency-to-value curve
#                 (results/itch-models/cpu-benchmark.json, results/itch-curve)
#   protection    in-sample quote protection (results/itch-protection) and the must-complete
#                 framing on the sealed test day, MUSTCOMPLETE_JOBS in parallel
#                 (results/itch-must-complete)
#   models        train itch-v1 (frozen split manifests/itch-split-v1.json) into
#                 results/itch-models-repro, regenerate the model RTL, compare with rtl/generated
#   models-verify no data needed: hash the committed generated RTL and smoke bundle
#   check         scripts/check.sh (Python, C++, RTL, board sims, lint, formal)
#   book          full-day RTL book equivalence on the 37 on-chip-exact symbol-days (iverilog)
#   book-heldout  capacity rule on the six held-out days: itch_capacity, then itch_book_day on
#                 every exact-called and 10 seeded faulty-called symbol-days, JOBS in parallel
#   research      race timing, protection, race replay and the minimum sufficient latency,
#                 determinism (needs data + train)
#   sealed        per extracted DAYS_SEALED day: Gate A of the frozen models and the frozen
#                 tree (itch_train --evaluate-only --days, itch_protection --evaluate-days)
#   board         Vivado build, JTAG program, Ethernet echo check, full-day replays (needs
#                 Vivado and the board; host network setup above stage_board)
#
# Idempotent: downloads resume, existing outputs that verify are skipped, and each stage
# prints the headline numbers to compare. Nothing is written outside data/, results/, build/.
# Several stages need 3+ GB of RAM each; run one heavy stage at a time. Heavy stages (data,
# train, protection, models, book, research) belong on a many-core machine with the
# disk listed in docs/REPRODUCE.md. Run from a Linux shell or Git Bash. --dry-run prints commands.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

DAYS_2025=(2025-12-08 2025-12-09 2025-12-10 2025-12-11 2025-12-12)
DAYS_2026=(2026-05-15 2026-05-18 2026-06-12)
ALL_DAYS=("${DAYS_2025[@]}" "${DAYS_2026[@]}")
UNIVERSE=(CETX WVE QBTS SOXL INTC WBD RGTI IREN TQQQ SOFI BMNR TWG FULC SMCI RKLB CIFR)
# The 37 symbol-days with no order resting outside the 2,048-tick ladder window
# (results/book-fullday-c742fd2/ex.txt). The other 43 are expected to fault.
BOOK_EXACT=(
  "2025-12-08:BMNR CIFR FULC QBTS SOXL WBD WVE"
  "2025-12-09:BMNR CIFR FULC IREN QBTS SOXL WBD WVE"
  "2025-12-10:BMNR CIFR FULC QBTS SOXL WBD WVE"
  "2025-12-11:BMNR CIFR FULC QBTS SOXL WBD WVE"
  "2025-12-12:BMNR CIFR FULC IREN QBTS SOXL WBD WVE")
# Held-out days for the capacity rule (per-day universes for 2019-2021).
HELDOUT_DAYS=(2026-05-15 2026-05-18 2026-06-12 2019-01-30 2020-01-30 2021-07-13)
# The held-out symbol-days `itch_book_heldout select` picks (seed 28: every exact-called one
# plus 10 faulty-called), equal to results/book-heldout/jobs.txt. The stage fails if the
# selection it computes differs from this list.
BOOK_HELDOUT=(  # seed 28, 61 exact + 10 faulty
  "2019-01-30:AMAT CMCSA CRON CSCO EBAY INTC MU PFE QCOM SOXL T TQQQ TVIX VALE VXXB VZ WVE"
  "2020-01-30:AMD CCL CMCSA CSCO FULC INTC JD LK MDLZ MRVL MU SMCI T TQQQ TVIX UVXY VIAC VXX WVE"
  "2021-07-13:AMC ATOS BAC FULC GM INTC NIO SMCI SOFI SOXL SPCE TLRY TQQQ UAL UVXY VXX WVE XLE"
  "2026-05-15:BMNR CIFR QBTS WBD"
  "2026-05-18:BMNR CIFR QBTS SOFI WBD WVE"
  "2026-06-12:BMNR CIFR FULC QBTS SMCI SOXL TWG"
)
SPLIT_V1=manifests/itch-split-v1.json
SPLIT_V2=manifests/itch-split-v2-oot.json
# Extra evaluation-only days: one manifest lists them with a status. DAYS_OLDER (role
# years) and DAYS_SEALED (role sealed) are its entries with status approved or later, loaded
# by load_extra_days when a stage needs them. Edit the manifest, not these lists.
EXTRA_DAYS="${EXTRA_DAYS:-manifests/itch-extra-days.json}"
DAYS_OLDER=()
DAYS_SEALED=()
declare -A EXTRA_FILE=() EXTRA_URL=() EXTRA_ROLE=() EXTRA_STATUS=()
EXTRA_LOADED=0
CLOSES="${CLOSES:-results/date-check/published_closes.csv}"   # date,symbol,close (dollars)
DRY=0

py() { uv run --locked python "$@"; }
say() { printf '\n== %s\n' "$*"; }
run() { echo "+ $*"; if [[ $DRY -eq 0 ]]; then "$@"; fi; }
expect() { printf 'EXPECTED: %s\n' "$*"; }
field() { py -c "import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])" \
              "manifests/itch-$1.json" "$2"; }
sha() { if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d' ' -f1; \
        else shasum -a 256 "$1" | cut -d' ' -f1; fi; }

stage_data() {
    say "data: 8 ITCH days (about 100 GB raw, hours of download and parsing)"
    run mkdir -p data/itch
    local day file url want target
    for day in "${ALL_DAYS[@]}"; do
        file="$(field "$day" source_file)"; url="$(field "$day" source_url)"
        want="$(field "$day" source_sha256)"; target="data/itch/$file"
        if [[ ! -f "$target" ]]; then
            run curl -fL --retry 5 --retry-delay 30 -C - -o "$target.part" "$url"
            run mv "$target.part" "$target"
        fi
        [[ $DRY -eq 1 ]] && continue
        echo "sha256 $file"
        if [[ "$(sha "$target")" != "$want" ]]; then
            echo "SHA-256 mismatch for $target (want $want); delete it and rerun" >&2
            return 1
        fi
    done
    for day in "${ALL_DAYS[@]}"; do
        local raw="data/itch/$(field "$day" source_file)" out="data/itch/derived/$day"
        run mkdir -p "$out"
        [[ -f "$out/activity.json" ]] || run py -m src.commands.itch_extract scan "$raw" \
            --output "$out/activity.json"
        run py -m src.commands.itch_extract extract "$raw" \
            --universe manifests/itch-universe-v1.json \
            --activity "$out/activity.json" --output-dir "$out"
    done
    for day in "${DAYS_2025[@]}"; do   # datasets: December week only
        run py -m src.commands.itch_dataset "data/itch/derived/$day" \
            --output-dir "data/itch/datasets/$day"
    done
    expect "all SHA-256 equal the manifests; per-day extracted event counts equal" \
           "manifests/itch-<day>.json (docs/DATA.md); 16 symbols per day"
    INCLUDE_PROCESSED=1 stage_data-extra
}

load_extra_days() {
    [[ $EXTRA_LOADED -eq 1 ]] && return 0
    py -m src.commands.itch_extra_days --manifest "$EXTRA_DAYS" check >/dev/null
    local day file url role status
    while IFS=$'\t' read -r day file url role status; do
        EXTRA_FILE[$day]=$file; EXTRA_URL[$day]=$url
        EXTRA_ROLE[$day]=$role; EXTRA_STATUS[$day]=$status
        if [[ $role == years ]]; then DAYS_OLDER+=("$day"); else DAYS_SEALED+=("$day"); fi
    done < <(py -m src.commands.itch_extra_days --manifest "$EXTRA_DAYS" list --active \
             | tr -d '\r')
    EXTRA_LOADED=1
    echo "extra days ($EXTRA_DAYS): older ${DAYS_OLDER[*]:-none}; sealed ${DAYS_SEALED[*]:-none}"
}

closes_arg() { if [[ -f "$CLOSES" ]]; then echo "--closes $CLOSES"; fi; }
symbols_of() { py -c "import json,sys; print(' '.join(json.load(open(sys.argv[1]))['symbols']))" \
                   "$1" | tr -d '\r'; }

stage_data-extra() {
    load_extra_days
    local day file url target out dl uni ext note md5_code done_code want
    for day in "${DAYS_OLDER[@]}" "${DAYS_SEALED[@]}"; do
        file="${EXTRA_FILE[$day]}"; url="${EXTRA_URL[$day]}"; target="data/itch/$file"
        out="data/itch/derived/$day"; dl="data/itch/$file.download.json"
        if [[ "${EXTRA_STATUS[$day]}" == processed && ${INCLUDE_PROCESSED:-0} -ne 1 ]]; then
            echo "$day: processed; skipped (the data stage, or INCLUDE_PROCESSED=1, redoes it)"
            continue
        fi
        if [[ -f "$out/manifest.json" && -f "manifests/itch-$day.json" ]]; then
            echo "$day: already extracted ($out, manifests/itch-$day.json)"; continue
        fi
        run mkdir -p "$out"
        if [[ ! -f "$target" ]]; then
            run curl -fL --retry 5 --retry-delay 30 -C - -o "$target.part" "$url"
            run mv "$target.part" "$target"
        fi
        if [[ -f "manifests/itch-$day.json" && $DRY -eq 0 ]]; then   # re-extraction
            want="$(field "$day" source_sha256)"
            if [[ "$(sha "$target")" != "$want" ]]; then
                echo "SHA-256 mismatch for $target (want $want); delete it and rerun" >&2
                return 1
            fi
        fi
        if [[ ! -f "$dl" ]]; then
            # The older files' .md5sum and .done markers are listed but return HTTP 404
            # (docs/DATA.md); md5 and SHA-256 are then computed locally and recorded.
            md5_code=000; done_code=000
            if [[ $DRY -eq 0 ]]; then
                md5_code="$(curl -sS -o "$target.md5sum" -w '%{http_code}' "$url.md5sum" \
                            || true)"
                if [[ "$file" == *.txt.gz ]]; then
                    done_code="$(curl -sS -o /dev/null -w '%{http_code}' "${url%.gz}.done" \
                                 || true)"
                fi
            fi
            run py -m src.commands.itch_extra_days record-download "$target" --url "$url" \
                --md5-file "$target.md5sum" --md5-status "$md5_code" \
                --done-status "$done_code" --output "$dl"
        fi
        [[ -f "$out/activity.json" ]] || run py -m src.commands.itch_extract scan "$target" \
            --output "$out/activity.json"
        if [[ "${EXTRA_ROLE[$day]}" == years ]]; then   # universe v2: the v1 rule on this day
            uni="manifests/itch-universe-$day.json"; ext="$out/extract-universe.json"
            note="$uni (universe v2, per-day, same rule as v1) plus any v1 symbols present"
            run py -m src.commands.itch_extra_days universe "$out/activity.json" \
                --day "$day" --output "$out/universe-v2.json" --extract-output "$ext"
            if [[ ! -f "$uni" ]]; then
                run cp "$out/universe-v2.json" "$uni"
            elif [[ $DRY -eq 0 && "$(symbols_of "$uni")" != "$(symbols_of "$out/universe-v2.json")" ]]
            then
                echo "universe of $day differs from $uni" >&2; return 1
            fi
        else
            uni=manifests/itch-universe-v1.json; ext="$uni"   # sealed day: the v1 universe
            note="$uni (unchanged v1 universe)"
        fi
        run py -m src.commands.itch_extract extract "$target" --universe "$ext" \
            --activity "$out/activity.json" --output-dir "$out"
        # Session structure from the raw file's first system event and the extracted system
        # events, plus the closing-price check when $CLOSES has this day.
        # shellcheck disable=SC2046
        run py -m src.commands.itch_extra_days date-check "$target" --day "$day" \
            --derived "$out" $(closes_arg) --output "results/date-check-extra/$day.json"
        [[ -f "manifests/itch-$day.json" ]] || run py -m src.commands.itch_extra_days \
            day-manifest --day "$day" --activity "$out/activity.json" --extract-dir "$out" \
            --download "$dl" --universe-note "$note" \
            --date-check-status "see results/date-check-extra/$day.json" \
            --output "manifests/itch-$day.json"
        if [[ ${KEEP_RAW:-0} -ne 1 ]]; then   # practice in docs/DATA.md: delete the raw file
            run rm -f "$target" "$target.md5sum"
        fi
    done
    expect "per extra day: data/itch/<file>.download.json, manifests/itch-<day>.json and" \
           "results/date-check-extra/<day>.json (status confirmed once \$CLOSES has the day," \
           "structure-only before); then set the day's status to extracted in $EXTRA_DAYS"
}

VENUES=manifests/itch-venues.json

stage_data-venues() {
    say "data-venues: 4 BX/PSX ITCH day files (about 2.8 GB raw), $VENUES"
    local venue day file url want target
    while IFS=$'\t' read -r venue day file url want; do
        run mkdir -p "data/venues/$venue"
        target="data/venues/$venue/$file"
        if [[ ! -f "$target" ]]; then
            run curl -fL --retry 5 --retry-delay 30 -C - -o "$target.part" "$url"
            run mv "$target.part" "$target"
        fi
        [[ $DRY -eq 1 ]] && continue
        echo "sha256 $venue/$file"
        if [[ "$(sha "$target")" != "$want" ]]; then
            echo "SHA-256 mismatch for $target (want $want); delete it and rerun" >&2
            return 1
        fi
    done < <(py -c "import json,sys
for e in json.load(open(sys.argv[1]))['entries']:
    print('\t'.join([e['venue'], e['day'], e['file'], e['url'], e['sha256']]))" "$VENUES" \
             | tr -d '\r')
    expect "all four SHA-256 equal $VENUES; the server's .md5sum files return 404 (docs/DATA.md)"
}

IEX=manifests/iex-dpls-v1.json

stage_data-iex() {
    say "data-iex: 6 IEX DEEP+ pcaps (about 66 GB), $IEX; links are pre-signed and expire"
    local day file want_bytes want listing link size target
    while IFS=$'\t' read -r day file want_bytes want; do
        run mkdir -p data/iex
        target="data/iex/$file"
        if [[ ! -f "$target" ]]; then
            if [[ $DRY -eq 1 ]]; then
                echo "+ curl -fsS https://iextrading.com/api/1.0/hist?date=${day//-/} (pick $file)"
                echo "+ curl -fL --retry 5 --retry-delay 30 -o $target.part <link>"
                continue
            fi
            listing="$(curl -fsS --retry 5 --retry-delay 30 "https://iextrading.com/api/1.0/hist?date=${day//-/}")"
            read -r link size < <(printf '%s' "$listing" | py -c "import json,sys
for e in json.load(sys.stdin):
    if e['link'].split('?')[0].endswith(sys.argv[1]):
        print(e['link'], e.get('size', ''))
        break" "$file" | tr -d '\r')
            [[ -n "${link:-}" ]] || { echo "no HIST entry for $file on $day" >&2; return 1; }
            echo "+ curl -fL --retry 5 --retry-delay 30 -o $target.part <pre-signed link, size $size>"
            curl -fL --retry 5 --retry-delay 30 -o "$target.part" "$link"
            run mv "$target.part" "$target"
        fi
        [[ $DRY -eq 1 ]] && continue
        if [[ -n "$want_bytes" && "$(wc -c < "$target" | tr -d ' ')" != "$want_bytes" ]]; then
            echo "size mismatch for $target (want $want_bytes bytes); delete it and rerun" >&2
            return 1
        fi
        echo "sha256 iex/$file"
        if [[ "$(sha "$target")" != "$want" ]]; then
            echo "SHA-256 mismatch for $target (want $want); delete it and rerun" >&2
            return 1
        fi
    done < <(py -c "import json,sys
for e in json.load(open(sys.argv[1]))['entries']:
    print('\t'.join([e['day'], e['file'], str(e.get('bytes', '')), e['sha256']]))" "$IEX" \
             | tr -d '\r')
    expect "all six SHA-256 equal $IEX; extraction (src.commands.iex_extract) is a separate step"
}

stage_setup() {
    say "setup: the locked Python environment"
    run uv sync --locked
}

# Regenerate the model RTL of the models in $1 into $2 (never rtl/generated) and compare.
regen_rtl() {
    local models=$1 gen=$2
    run rm -rf "$gen"
    run py -m src.commands.generate_itch_rtl "$models/mlp-int8.json" "$models/tree-int8.json" \
        --output-dir "$gen"
    [[ $DRY -eq 1 ]] && return 0
    local f differ=0
    # Compare with the committed blob, not the working-tree copy: a Windows checkout
    # may hold CRLF copies that git normalizes, while the generator always writes LF.
    for f in "$gen"/*; do
        cmp -s "$f" <(git show "HEAD:rtl/generated/$(basename "$f")") \
            || { echo "differs: $(basename "$f")"; differ=1; }
    done
    if [[ $differ -eq 0 ]]; then
        echo "regenerated RTL is byte-identical to rtl/generated"
    else
        echo "WARNING: regenerated RTL differs from the committed rtl/generated" \
             "(different dependency versions or tree); see docs/REPRODUCE.md." \
             "The RTL and board checks still use the committed rtl/generated; compare with" \
             "diff -r $gen rtl/generated"
    fi
}

stage_train() {
    say "train: itch-v1 teacher, INT8 students, policy and value teachers (results/itch-models)"
    run py -m src.commands.itch_train data/itch/datasets --split manifests/itch-split-v1.json \
        --output-dir results/itch-models --value-teachers
    regen_rtl results/itch-models results/full-run/rtl-generated
    expect "regenerated RTL identical to rtl/generated; Gate A and the value teachers in" \
           "results/itch-models/report.json as in docs/RESULTS_ITCH.md"
}

stage_curve() {
    say "curve: C++ CPU latency benchmark and the latency-to-value curve"
    local build="build/full-run/cpp"
    echo "+ cmake -S . -B $build -DCMAKE_BUILD_TYPE=Release >/dev/null"
    [[ $DRY -eq 1 ]] || cmake -S . -B "$build" -DCMAKE_BUILD_TYPE=Release >/dev/null
    echo "+ cmake --build $build -j$(nproc) --target model_benchmark >/dev/null"
    [[ $DRY -eq 1 ]] || cmake --build "$build" -j"$(nproc)" --target model_benchmark >/dev/null
    local exe="$build/model_benchmark"
    [[ -x "$exe" || $DRY -eq 1 ]] || exe="$build/model_benchmark.exe"
    echo "+ $exe results/itch-models/bundle-mlp results/itch-models/bundle-tree 500000" \
         "> results/itch-models/cpu-benchmark.json"
    if [[ $DRY -eq 0 ]]; then
        "$exe" results/itch-models/bundle-mlp results/itch-models/bundle-tree 500000 \
            > results/itch-models/cpu-benchmark.json
        head -c 400 results/itch-models/cpu-benchmark.json; echo
    fi
    run py -m src.commands.itch_curve results/itch-models/report.json \
        --models rtl/generated/fpgafin_itch_models.json \
        --cpu results/itch-models/cpu-benchmark.json --output-dir results/itch-curve
    expect "results/itch-curve as in docs/RESULTS_ITCH.md 'Latency-to-value curve'; the CPU" \
           "latencies are machine-dependent"
}

stage_protection() {
    say "protection: in-sample protection, must-complete framing"
    # The research stage runs the same itch_protection command.
    run py -m src.commands.itch_protection data/itch/derived --split manifests/itch-split-v1.json \
        --policy results/itch-models/policy.json --output-dir results/itch-protection
    # Must-complete: one process per symbol-day of the sealed test day (3+ GB each), up to
    # MUSTCOMPLETE_JOBS at a time (default 1), then the light report that pools them.
    local out=results/itch-must-complete split=manifests/itch-split-v1.json symbols
    symbols="$(py -c "import json,sys; print(' '.join(json.load(open(sys.argv[1]))['universe']))" \
        "$split" | tr -d '\r')"
    run mkdir -p "$out/logs"
    echo "+ itch_must_complete day data/itch/derived --split $split --models results/itch-models" \
         "--symbol <SYM> --output-dir $out, per symbol (xargs -P ${MUSTCOMPLETE_JOBS:-1})," \
         "logs in $out/logs"
    if [[ $DRY -eq 0 ]]; then
        # shellcheck disable=SC2086
        printf '%s\n' $symbols | xargs -P "${MUSTCOMPLETE_JOBS:-1}" -I{} sh -c \
            'uv run --locked python -m src.commands.itch_must_complete day data/itch/derived \
                --split "$1" --models results/itch-models --symbol "$2" --output-dir "$0" \
                > "$0/logs/$2.log" 2>&1 || { echo "failed: $2 (see $0/logs/$2.log)"; exit 255; }' \
            "$out" "$split" {}
    fi
    run py -m src.commands.itch_must_complete report --split "$split" \
        --models results/itch-models --output-dir "$out"
    expect "results/itch-protection and results/itch-must-complete as in" \
           "docs/RESULTS_PROTECTION.md and docs/RESULTS_ITCH.md 'Must-complete framing'"
}

stage_models() {
    say "models: train itch-v1 on the frozen split (deterministic for this tree) and compare"
    local out=results/itch-models-repro
    run py -m src.commands.itch_train data/itch/datasets --split "$SPLIT_V1" --output-dir "$out"
    regen_rtl "$out" results/repro/rtl-generated
    [[ $DRY -eq 1 ]] && return 0
    expect "regenerated RTL identical to rtl/generated; Gate A: tree and MLP Brier skill > 0 on" \
           "test_seen and test_held_out (results/itch-models-repro/report.json, docs/RESULTS_ITCH.md)"
}

stage_models-verify() {
    say "models-verify: SHA-256 of the committed generated RTL and smoke bundle"
    local f
    for f in rtl/generated/* artifacts/fpgafin-smoke-bundle/*; do
        if [[ -f "$f" ]]; then echo "$(sha "$f")  $f"; fi
    done
    echo "Compare with artifacts/fpgafin-smoke-bundle/model_manifest.json and the build" \
         "provenance in boards/nexys_a7/README.md."
}

stage_check() {
    say "check: scripts/check.sh (about 30 min on 24 cores)"
    run scripts/check.sh ${CHECK_ARGS:-}
    expect "ALL CHECKS PASSED. A missing tool (iverilog, verilator, yosys) makes suites SKIP," \
           "which is not a pass: read the log"
}

stage_book() {
    say "book: full-day book RTL vs Python, 37 symbol-days (about 6 min each with iverilog)"
    command -v iverilog >/dev/null || { echo "iverilog is required" >&2; return 1; }
    local out=results/book-fullday-repro entry day sym fail=0
    run mkdir -p "$out"
    for entry in "${BOOK_EXACT[@]}"; do
        day="${entry%%:*}"
        for sym in ${entry#*:}; do
            [[ -f "$out/${day}_${sym}.json" ]] && continue   # idempotent
            run py -m src.commands.itch_book_day "$day" "$sym" \
                --output "$out/${day}_${sym}.json" || fail=1
        done
    done
    [[ $DRY -eq 1 ]] && return 0
    py - "$out" <<'PY'
import glob, json, sys
rows = [json.load(open(f)) for f in glob.glob(sys.argv[1] + "/*.json")]
ok = [r for r in rows if r["exact_full_day"]]
print(f"{len(ok)}/{len(rows)} symbol-days bit-exact; "
      f"{sum(r['rtl_decisions'] for r in ok):,} decisions; "
      f"{sum(r['rtl_status']['events'] for r in ok):,} book events")
PY
    expect "37/37 bit-exact; 1,288,630 decisions; 44,633,319 book events" \
           "(results/book-fullday-c742fd2/run_info.json, the board guide). The other 43 symbol-days" \
           "are expected to fault (order outside the ladder window), not to mismatch"
    return $fail
}

stage_book-heldout() {
    say "book-heldout: capacity rule vs full-day book RTL on ${#HELDOUT_DAYS[@]} held-out days" \
        "(one iverilog process per symbol-day, JOBS=${JOBS:-16} in parallel)"
    command -v iverilog >/dev/null || { echo "iverilog is required" >&2; return 1; }
    local out=results/book-heldout cap=results/itch-capacity-heldout.json
    local derived="${DERIVED:-data/itch/derived}"
    [[ -f "$cap" ]] || run py -m src.commands.itch_capacity "$derived" \
        --days "${HELDOUT_DAYS[@]}" --output "$cap"
    run py -m src.commands.itch_book_heldout select "$cap" --days "${HELDOUT_DAYS[@]}" \
        --output-dir "$out"
    run mkdir -p "$out/days" "$out/logs"
    if [[ ${#BOOK_HELDOUT[@]} -gt 0 && $DRY -eq 0 ]]; then
        local entry sym listed
        listed="$(for entry in "${BOOK_HELDOUT[@]}"; do
            for sym in ${entry#*:}; do echo "${entry%%:*} $sym"; done; done | sort)"
        if [[ "$listed" != "$(sort "$out/jobs.txt")" ]]; then
            echo "BOOK_HELDOUT differs from $out/jobs.txt (capacity or seed changed)" >&2
            return 1
        fi
    fi
    echo "+ itch_book_day per line of $out/jobs.txt (xargs -P ${JOBS:-16}), logs in $out/logs"
    if [[ $DRY -eq 0 ]]; then
        local day sym
        while read -r day sym; do   # idempotent: skip symbol-days already simulated
            [[ -f "$out/days/${day}_${sym}.json" ]] || echo "$day $sym"
        done < "$out/jobs.txt" | DERIVED="$derived" OUT="$out" xargs -P "${JOBS:-16}" -L 1 \
            bash -c 'uv run --locked python -m src.commands.itch_book_day "$0" "$1" \
                --derived "$DERIVED" --output "$OUT/days/$0_$1.json" \
                > "$OUT/logs/$0_$1.log" 2>&1' || true   # faulty days exit 1 by design
    fi
    run py -m src.commands.itch_book_heldout combine --output-dir "$out"
    expect "exact_but_diverged = exact_but_faulted = missing = 0 (claim holds); the" \
           "conservatism rate is faulty_but_would_have_been_exact over the faulty-called" \
           "symbol-days simulated (results/book-heldout/summary.json, docs/HARDWARE.md)"
}

stage_research() {
    say "research: race timing, protection, race replay, determinism"
    local timing=results/race-timing d s
    for d in "${DAYS_2025[@]}"; do for s in "${UNIVERSE[@]}"; do
        [[ -f "$timing/$d/$s.json" ]] || run py -m src.commands.itch_race_timing \
            "data/itch/derived/$d/$s.npz" --output-dir "$timing"
    done; done
    run py -m src.commands.race_timing_summary "$timing" --output-dir results/race-timing-summary
    run py -m src.commands.itch_protection data/itch/derived --split "$SPLIT_V1" \
        --policy results/itch-models/policy.json --output-dir results/itch-protection
    run py -m src.commands.itch_race_replay validate --output-dir results/race-replay
    run py -m src.commands.itch_race_replay replay data/itch/derived --split "$SPLIT_V1" \
        --policy results/itch-models/policy.json --protection results/itch-protection \
        --race-timing "$timing" --output-dir results/race-replay
    run py -m src.commands.itch_race_replay report --split "$SPLIT_V1" --race-timing "$timing" \
        --output-dir results/race-replay
    if [[ -f results/determinism/cpu_raw.txt && -d results/nexys-a7-eth-c742fd2 ]]; then
        run py -m src.commands.determinism_report --cpu-log results/determinism/cpu_raw.txt \
            --output-dir results/determinism-c742fd2
    else
        echo "determinism_report skipped: needs results/determinism/cpu_raw.txt (a CPU run on the" \
             "same machine) and the board transcripts in results/nexys-a7-eth-c742fd2"
    fi
    expect "MSL 1% of the learned-cancel benefit about 13 us [9, 26] (results/race-replay/msl.csv," \
           "docs/RESULTS_RACE.md), MSL 5% about 107 us [66, 192]; same-side cancel peak 33.5 us" \
           "(results/race-timing-summary/density.csv)"
}

stage_sealed() {
    load_extra_days
    say "sealed: Gate A and protection on ${#DAYS_SEALED[@]} extra sealed days (frozen v1)"
    local day d out
    for day in "${DAYS_SEALED[@]}"; do
        d="data/itch/derived/$day"; out="results/sealed-$day"
        if [[ ! -f "$d/manifest.json" ]]; then
            if [[ $DRY -eq 0 ]]; then
                echo "$day: not extracted; run the data-extra stage first" >&2; continue
            fi
            echo "(dry run: $day is not extracted here)"
        fi
        # shellcheck disable=SC2046
        run py -m src.commands.itch_extra_days date-check "data/itch/${EXTRA_FILE[$day]}" \
            --day "$day" --file "${EXTRA_FILE[$day]}" --derived "$d" $(closes_arg) \
            --output "$out/date-check.json" || true
        [[ -d "data/itch/datasets/$day" ]] || run py -m src.commands.itch_dataset "$d" \
            --output-dir "data/itch/datasets/$day"
        run py -m src.commands.itch_extra_days sealed-split --day "$day" \
            --activity "$d/activity.json" --base "$SPLIT_V2" --output "$out/split.json"
        run py -m src.commands.itch_train data/itch/datasets --split "$out/split.json" \
            --output-dir results/itch-models --evaluate-only --days "$day" \
            --evaluation-output "$out/gate-a/gate_a.json"
        run py -m src.commands.itch_protection data/itch/derived --split "$out/split.json" \
            --policy results/itch-models/policy.json --output-dir "$out/protection" \
            --evaluate-days "$day"
    done
    expect "results/sealed-<day>/gate-a/gate_a.json: tree_int8 and mlp_int8 Brier skill > 0" \
           "on test_seen and test_held_out (as on 2025-12-12, docs/RESULTS_ITCH.md);" \
           "results/sealed-<day>/protection/summary.csv: the tree beats keep"
}

# Ethernet board link: cable from the Nexys A7 jack straight to the host. Give the host
# port a static 192.168.1.10/24 and a static neighbor for the board, which does not
# answer ARP:
#   Linux:   sudo ip addr add 192.168.1.10/24 dev <if>
#            sudo ip neigh replace 192.168.1.128 lladdr 02:00:00:46:50:47 dev <if>
#   Windows: netsh interface ipv4 add neighbors "Ethernet" 192.168.1.128 02-00-00-46-50-47
# Allow UDP from 192.168.1.128 through the host firewall. The USB-UART design (uart_itch)
# is in boards/nexys_a7/README.md.
stage_board() {
    say "board: Vivado build + JTAG + replays (Nexys A7-100T, USB Ethernet)"
    echo "Needs Vivado 2025.2/2026.1, the board, and a host NIC at 192.168.1.10/24 with a static" \
         "neighbor for 192.168.1.128 (comment above stage_board, boards/nexys_a7/README.md)."
    run boards/nexys_a7/build.sh eth
    run boards/nexys_a7/program.sh results/nexys-a7-eth/fpgafin_nexys_eth.bit
    [[ $DRY -eq 1 ]] || sleep 5   # the PHY leaves reset about 21 ms after configuration
    local entry day sym out=results/nexys-a7-eth-repro
    run mkdir -p "$out/replays" "$out/replays-protect"
    if ! PYTHONPATH=. run py boards/nexys_a7/check_eth_model.py --board 192.168.1.128 \
            --echo-only --output "$out/host-transcript-link.json"; then
        echo "No correct echo from the board: check the cable, the host's static address and" \
             "neighbor entry, and the firewall (comment above stage_board)." >&2
        return 1
    fi
    for entry in "${BOOK_EXACT[@]}"; do
        day="${entry%%:*}"
        for sym in ${entry#*:}; do
            [[ -f "$out/replays/${day}_${sym}.json" ]] && continue
            PYTHONPATH=. run py boards/nexys_a7/check_eth_model.py --board 192.168.1.128 \
                --itch "data/itch/derived/$day/$sym.npz" --minutes 390 \
                --output "$out/replays/${day}_${sym}.json"
        done
    done
    for sym in BMNR CIFR FULC IREN QBTS SOXL WBD WVE; do   # protection mode, 2025-12-12
        [[ -f "$out/replays-protect/2025-12-12_$sym.json" ]] && continue
        PYTHONPATH=. run py boards/nexys_a7/check_eth_model.py --board 192.168.1.128 \
            --itch "data/itch/derived/2025-12-12/$sym.npz" --minutes 390 --protect \
            --output "$out/replays-protect/2025-12-12_$sym.json"
    done
    expect "1,288,630 of 1,288,630 decisions bit-exact, 0 gaps, 22-27 core cycles last byte to" \
           "verdict (posting); 289,722 of 289,722 protection actions, 22-29 cycles; 50 MHz core" \
           "(boards/nexys_a7/README.md; label provisional-smoke-hardware)"
}

stages=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run) DRY=1 ;;
        --list) sed -n '4,/^# Idempotent/p' "$0" | sed '$d'; exit 0 ;;
        -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d'; exit 0 ;;
        setup|data|data-extra|data-venues|data-iex|train|curve|protection|models|\
        models-verify|check|book|book-heldout|research|sealed|board)
            stages+=("$1") ;;
        *) echo "unknown argument: $1 (see --list)" >&2; exit 2 ;;
    esac
    shift
done
[[ ${#stages[@]} -gt 0 ]] || { echo "give at least one stage (see --list)" >&2; exit 2; }
for s in "${stages[@]}"; do "stage_$s"; done
echo; echo "reproduce.sh: requested stages finished: ${stages[*]}"

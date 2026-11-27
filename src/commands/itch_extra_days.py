"""Extra ITCH days (``manifests/itch-extra-days.json``): listing, download record, date check.

Used by ``scripts/reproduce.sh`` (``data-extra`` and ``sealed`` stages). Every
new day is evaluation only: frozen v1 shifts, models, protection tree and thresholds.

  check          validate the manifest
  list           one tab-separated line per entry: date, file, url, role, status
  record-download  SHA-256 and md5 of a downloaded file, checked against the server's
                 ``.md5sum`` when it exists (the older files' return 404: computed locally)
  date-check     first System Event of the raw file, session structure and the last trade
                 before the close per extracted symbol, against published closes if given
  universe       per-day universe by the v1 rule (universe v2) plus the v1 symbols present
  split          the evaluation-only ``itch-split-years`` split for one day
  sealed-split   ``itch-split-v2-oot`` with this day as the only out-of-time (sealed) day
  day-manifest   ``manifests/itch-<day>.json`` from the scan, extract and download record
"""

import argparse
import csv
import gzip
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from ..data.files import load_events
from ..research import extra_days
from ._run_info import read_json, write_json
from .itch_extract import choose_universe

DEFAULT_MANIFEST = Path("manifests/itch-extra-days.json")
HEAD_BYTES = 1 << 16


def load_manifest(path=DEFAULT_MANIFEST):
    manifest = read_json(path)
    return manifest, extra_days.validate_manifest(manifest)


def cmd_check(args):
    _, entries = load_manifest(args.manifest)
    counts = {}
    for entry in entries:
        key = f"{entry['role']}/{entry['status']}"
        counts[key] = counts.get(key, 0) + 1
    print(json.dumps({"entries": len(entries), "by_role_status": counts}))


def cmd_list(args):
    manifest, entries = load_manifest(args.manifest)
    statuses = extra_days.ACTIVE_STATUSES if args.active else (args.status or None)
    base = manifest.get("base_url", extra_days.BASE_URL)
    for entry in extra_days.select(entries, role=args.role, statuses=statuses):
        print("\t".join([entry["inferred_date"], entry["file"],
                         extra_days.source_url(entry, base), entry["role"], entry["status"]]))


def cmd_record_download(args):
    sha, md5, size = hashlib.sha256(), hashlib.md5(), 0
    with open(args.raw, "rb") as handle:
        while chunk := handle.read(1 << 24):
            sha.update(chunk)
            md5.update(chunk)
            size += len(chunk)
    record = {"file": args.raw.name, "url": args.url, "bytes": size,
              "sha256": sha.hexdigest(), "md5": md5.hexdigest(),
              "recorded_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "md5sum_http_status": args.md5_status, "done_http_status": args.done_status}
    server_md5 = None
    if args.md5_file and args.md5_file.exists() and args.md5_status == "200":
        text = args.md5_file.read_text(encoding="utf-8", errors="replace").split()
        server_md5 = text[0].lower() if text else None
    if server_md5:
        record["server_md5"] = server_md5
        record["download_check"] = ("md5 equals the server's .md5sum" if server_md5
                                    == record["md5"] else "md5 DIFFERS from the server's .md5sum")
    else:
        record["download_check"] = (
            f"server .md5sum returned HTTP {args.md5_status or 'n/a'} and .done returned HTTP "
            f"{args.done_status or 'n/a'}; md5 and SHA-256 computed locally")
    if args.listing_bytes is not None:
        record["listing_bytes"] = args.listing_bytes
        record["size_equals_listing"] = size == args.listing_bytes
    write_json(args.output, record)
    print(json.dumps(record))
    if (server_md5 and server_md5 != record["md5"]) or record.get("size_equals_listing") is False:
        sys.exit(1)


def _published_closes(path, day):
    with Path(path).open(newline="", encoding="utf-8") as handle:
        return {row["symbol"]: row["close"] for row in csv.DictReader(handle)
                if row["date"] == day}


def date_check_files(raw, day, file_name, derived, closes_path=None):
    """The date-check report for one day (see ``src.research.extra_days.date_check``)."""
    first = header = None
    if raw is not None and Path(raw).exists():
        with open(raw, "rb") as handle:
            header = extra_days.gzip_header(handle.read(4096))
        with gzip.open(raw, "rb") as handle:
            first = extra_days.first_system_event(handle.read(HEAD_BYTES))
    files = sorted(p for p in Path(derived).glob("*.npz"))
    if not files:
        raise SystemExit(f"no extracted symbol files in {derived}")
    # Every extracted file carries the day's system events; one file at a time (memory).
    events = extra_days.system_events(load_events(files[0]))
    session = extra_days.session_check(events, first)
    cutoff = session["times_ns"].get("M", extra_days.MARKET_CLOSE_NS)
    last = {p.stem: extra_days.last_trade_before(load_events(p), cutoff) for p in files}
    closes = _published_closes(closes_path, day) if closes_path else {}
    report = extra_days.date_check(file_name, day, session,
                                   extra_days.close_rows(day, last, closes))
    report["gzip_header"] = header
    report["closes_source"] = str(closes_path) if closes_path else None
    return report


def cmd_date_check(args):
    report = date_check_files(args.raw, args.day, args.file or args.raw.name, args.derived,
                              args.closes)
    write_json(args.output, report)
    print(json.dumps({"day": args.day, "status": report["status"],
                      "session": report["session"]["session"],
                      "closes": f"{report['closes_within_tolerance']}/"
                                f"{report['closes_compared']}"}))
    if report["status"] == "failed":
        sys.exit(1)


def cmd_universe(args):
    activity = read_json(args.activity)
    v1 = read_json(args.v1)["symbols"]
    symbols = choose_universe(activity, count=args.count)
    present = {row["symbol"] for row in activity["symbols"]}
    reference = [s for s in v1 if s in present]
    universe = {
        "schema": "itch-universe-v1", "selected_from": activity["source"],
        "selected_from_sha256": activity["source_sha256"],
        "rule": "round_lot 100, $5-$60 last add price, >=5000 executions, alphabetic, "
                "top by executions",
        "symbols": symbols,
        "label": "universe v2 (per-day, same rule as itch-universe-v1: round lot 100, last add "
                 "price $5-$60, >=5000 executions, alphabetic, top 16 by executions)",
        "trading_day": args.day,
        "v1_symbols_present_for_reference": reference,
        "extract_symbols": symbols + [s for s in reference if s not in symbols]}
    write_json(args.output, universe)
    if args.extract_output:   # what itch_extract extract reads: the v2 and v1 symbols
        write_json(args.extract_output, {"schema": "itch-universe-v1",
                                         "symbols": universe["extract_symbols"],
                                         "note": f"universe v2 of {args.day} plus the v1 "
                                                 "symbols present (for reference)"})
    print(json.dumps({"day": args.day, "symbols": symbols, "v1_reference": reference}))


def cmd_split(args):
    universe = read_json(args.universe)
    split = {"schema": "itch-split-years",
             "name": f"years replication {args.day}: universe v2 (per-day, same rule), "
                     "evaluation only",
             "contract": "itch-v1", "universe": universe["symbols"], "held_out_symbols": [],
             "days": {"test": [args.day]},
             "note": "no training; frozen v1 policy shifts, protection tree and threshold"}
    write_json(args.output, split)


def cmd_sealed_split(args):
    split = read_json(args.base)
    activity = read_json(args.activity)
    eligible = set(choose_universe(activity, count=len(activity["symbols"])))
    passing = [s for s in split["universe"] if s in eligible]
    fitted = set(split["days"]["train"]) | set(split["days"]["validation"])
    if args.day in fitted or args.day in split["days"]["test"]:
        raise SystemExit(f"{args.day} is already a fitted or opened day of {args.base}")
    split["name"] = f"second sealed day {args.day} (evaluation only)"
    split["parent"] = str(args.base)
    split["days"]["out_of_time_test"] = [args.day]
    split["universe_rule_2026"] = {
        "note": f"symbols passing the v1 universe rule on {args.day} (key name kept for "
                "src.commands.itch_protection.rule_pass_pairs)",
        "passing_on_all_three_days": passing, "passing_on_some_days": {}}
    split["sealed"] = (f"{args.day} is evaluation only: every model, shift, threshold and "
                       "kernel is frozen from v1; nothing is refit or retuned on it")
    write_json(args.output, split)
    print(json.dumps({"day": args.day, "v1_symbols_passing_rule": passing}))


def cmd_day_manifest(args):
    activity = read_json(args.activity)
    extract = read_json(args.extract_dir / "manifest.json")
    download = read_json(args.download)
    if not (activity["source_sha256"] == extract["source_sha256"] == download["sha256"]):
        raise SystemExit("scan, extract and download record disagree on the SHA-256")
    manifest = {
        "schema": "itch-day-manifest-v1", "trading_day": args.day,
        "source_url": download["url"], "source_file": download["file"],
        "source_bytes": download["bytes"], "source_sha256": download["sha256"],
        "decompressed_bytes": activity["decompressed_bytes"],
        "directory_symbols": len(activity["symbols"]),
        "universe": args.universe_note, "missing_symbols": extract["missing_symbols"],
        "extracted": extract["symbols"], "source_md5": download["md5"],
        "download_check": download["download_check"],
        "download_date": download["recorded_utc"][:10] + " (" + args.machine + ")",
        "date_check": args.date_check_status, "analysis": args.analysis}
    write_json(args.output, manifest)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check").set_defaults(func=cmd_check)
    p = sub.add_parser("list")
    p.add_argument("--role", choices=extra_days.ROLES)
    p.add_argument("--status", nargs="+", choices=extra_days.STATUSES)
    p.add_argument("--active", action="store_true",
                   help=f"only statuses {', '.join(extra_days.ACTIVE_STATUSES)}")
    p.set_defaults(func=cmd_list)
    p = sub.add_parser("record-download")
    p.add_argument("raw", type=Path)
    p.add_argument("--url", required=True)
    p.add_argument("--md5-file", type=Path)
    p.add_argument("--md5-status", default="")
    p.add_argument("--done-status", default="")
    p.add_argument("--listing-bytes", type=int)
    p.add_argument("--output", type=Path, required=True)
    p.set_defaults(func=cmd_record_download)
    p = sub.add_parser("date-check")
    p.add_argument("raw", type=Path, help="raw .gz (may be absent once deleted)")
    p.add_argument("--day", required=True)
    p.add_argument("--file", help="source file name (default: the raw file's name)")
    p.add_argument("--derived", type=Path, required=True, help="data/itch/derived/<day>")
    p.add_argument("--closes", type=Path,
                   help="CSV with date,symbol,close (published daily closes, dollars)")
    p.add_argument("--output", type=Path, required=True)
    p.set_defaults(func=cmd_date_check)
    add_universe_commands(sub)
    return parser


def add_universe_commands(sub):
    p = sub.add_parser("universe")
    p.add_argument("activity", type=Path)
    p.add_argument("--day", required=True)
    p.add_argument("--v1", type=Path, default=Path("manifests/itch-universe-v1.json"))
    p.add_argument("--count", type=int, default=16)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--extract-output", type=Path,
                   help="also write the union universe for itch_extract extract")
    p.set_defaults(func=cmd_universe)
    p = sub.add_parser("split")
    p.add_argument("universe", type=Path)
    p.add_argument("--day", required=True)
    p.add_argument("--output", type=Path, required=True)
    p.set_defaults(func=cmd_split)
    p = sub.add_parser("sealed-split")
    p.add_argument("--day", required=True)
    p.add_argument("--activity", type=Path, required=True)
    p.add_argument("--base", type=Path, default=Path("manifests/itch-split-v2-oot.json"))
    p.add_argument("--output", type=Path, required=True)
    p.set_defaults(func=cmd_sealed_split)
    p = sub.add_parser("day-manifest")
    p.add_argument("--day", required=True)
    p.add_argument("--activity", type=Path, required=True)
    p.add_argument("--extract-dir", type=Path, required=True)
    p.add_argument("--download", type=Path, required=True)
    p.add_argument("--universe-note", required=True)
    p.add_argument("--date-check-status", default="not run")
    p.add_argument("--machine", default="lab machine, raw file deleted after extraction")
    p.add_argument("--analysis", default="")
    p.add_argument("--output", type=Path, required=True)
    p.set_defaults(func=cmd_day_manifest)


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()

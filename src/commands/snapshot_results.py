"""Copy a chosen set of result files into a committed, hashed snapshot.

Usage (from the repository root)::

    python -m src.commands.snapshot_results                       # refresh the snapshot
    python -m src.commands.snapshot_results --cite-list cited.txt
    python -m src.commands.snapshot_results --extra results/itch-models/report.json

The files to copy are, in order: every file the current snapshot lists
(``files[].path``, ``refused_over_limit[].path`` and ``missing_cited`` of
``<output>/provenance.json``, read before anything is deleted; none when there is no
snapshot yet), every path or
glob in each ``--cite-list`` file (one per line, relative to results/ with or
without the ``results/`` prefix; ``#`` starts a comment), anything given with
``--extra``. A listed directory contributes its
CSV, ``*SUMMARY*.md``, ``summary.json``, ``run_info.json`` and ``manifest.json``
files (an ``--extra`` directory every file); a glob contributes its matches. A
listed path with nothing behind it under results/ stops the run before anything is
deleted, unless ``--allow-missing`` (then it is recorded in ``missing_cited``).
Files over ``--max-bytes`` (5 MB) are refused and listed so the repository stays
small; a refused file stays listed, so the next run refuses it again.
``provenance.json`` records the git commit and dirty flag, the date and the SHA-256
and size of every copied file. The previous snapshot is deleted first; its history
is in Git. This only reads ``results/``.
"""

import argparse
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from ._run_info import command_line, file_sha256, git_state

MAX_BYTES = 5 * 1024 * 1024


def snapshot_listed(output):
    """Paths (relative to results/) the snapshot at ``output`` lists, copied or refused."""
    path = Path(output) / "provenance.json"
    if not path.exists():
        return []
    provenance = json.loads(path.read_text(encoding="utf-8"))
    listed = []
    for entry in provenance.get("files", []) + provenance.get("refused_over_limit", []):
        if entry["path"] not in listed:
            listed.append(entry["path"])
    # A path kept with --allow-missing stays listed, so the next run still asks for it.
    for path in provenance.get("missing_cited", []):
        if path not in listed:
            listed.append(path)
    return listed


def read_cite_list(path):
    """Paths or globs in a cite-list file, one per line; ``#`` comments and blanks skipped."""
    entries = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        entry = line.strip()
        if entry.startswith("#"):
            continue
        entry = entry.split(" #", 1)[0].strip()
        if entry and entry not in entries:
            entries.append(entry)
    return entries


def directory_kind(path):
    """Files of a listed directory that go into the snapshot."""
    name = path.name
    return path.suffix == ".csv" or (path.suffix == ".md" and "SUMMARY" in name) or \
        name in ("summary.json", "run_info.json", "manifest.json")


def expand(results, relative, every_file=False):
    """Files under ``results`` named by one path relative to results/: a file, a glob, or
    a directory (its snapshot kinds, or every file when ``every_file``)."""
    def folder_files(folder):
        return [path for path in sorted(folder.rglob("*"))
                if path.is_file() and (every_file or directory_kind(path))]
    if any(char in relative for char in "*?["):
        matches = sorted(results.glob(relative.rstrip("/")))
        files = [path for path in matches if path.is_file()]
        for folder in (path for path in matches if path.is_dir()):
            files += folder_files(folder)
        return files
    target = results / relative
    if target.is_dir():
        return folder_files(target)
    return [target] if target.is_file() else []


def select(results, cited, extra=()):
    """(files, missing): result files to copy, and listed paths with nothing behind them."""
    files, missing = [], []
    requests = [(path, False) for path in cited] + [(path, True) for path in extra]
    for path, every_file in requests:
        relative = path[len("results/"):] if path.startswith("results/") else path
        found = expand(results, relative, every_file)
        if not found:
            missing.append(path)
        files += [item for item in found if item not in files]
    return files, missing


def snapshot(results, output, files, max_bytes=MAX_BYTES):
    """Replace ``output`` with copies of ``files``; return (copied entries, refused entries)."""
    results, output = Path(results).resolve(), Path(output).resolve()
    if output == results or output in results.parents or results in output.parents:
        raise SystemExit(f"refusing to write the snapshot to {output}: it overlaps {results}")
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    copied, refused = [], []
    for path in files:
        relative = path.resolve().relative_to(results).as_posix()
        size = path.stat().st_size
        if size > max_bytes:
            refused.append({"path": relative, "bytes": size})
            continue
        destination = output / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
        copied.append({"path": relative, "bytes": size, "sha256": file_sha256(destination)})
    return copied, refused


def write_json(path, value):
    with Path(path).open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, indent=1, ensure_ascii=False)
        handle.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path, default=Path("."),
                        help="repository root: the default results/ and snapshot locations "
                             "and the recorded git commit (default: .)")
    parser.add_argument("--results", type=Path, default=None,
                        help="results directory (default: <repo>/results)")
    parser.add_argument("--output", type=Path, default=None,
                        help="snapshot directory (default: <repo>/artifacts/results-snapshot)")
    parser.add_argument("--cite-list", action="append", default=[], type=Path, metavar="FILE",
                        help="file of results paths or globs to include, one per line "
                             "(repeatable)")
    parser.add_argument("--extra", action="append", default=[], metavar="PATH",
                        help="another results file, directory or glob to include (repeatable)")
    parser.add_argument("--allow-missing", action="store_true",
                        help="record listed paths missing under results/ instead of stopping")
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES,
                        help="refuse files larger than this (default: 5 MB)")
    args = parser.parse_args(argv)
    results = args.results or args.repo / "results"
    output = args.output or args.repo / "artifacts" / "results-snapshot"
    if not results.is_dir():
        raise SystemExit(f"no results directory at {results}")
    # Read the current list before snapshot() deletes it.
    listed = snapshot_listed(output)
    for cite_list in args.cite_list:
        listed += [path for path in read_cite_list(cite_list) if path not in listed]
    files, missing = select(results, listed, args.extra)
    if missing and not args.allow_missing:
        raise SystemExit("listed but missing under results/ (nothing was changed; pass "
                         "--allow-missing to snapshot the rest):\n  " + "\n  ".join(missing))
    # Before the copy: once the snapshot is tracked, rewriting it makes the tree dirty.
    commit, dirty = git_state(args.repo)
    copied, refused = snapshot(results, output, files, args.max_bytes)
    write_json(output / "provenance.json", {
        "command": command_line("src.commands.snapshot_results", argv),
        "git_commit": commit, "git_dirty": dirty,
        "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "results_root": "results" if args.results is None else args.results.as_posix(),
        "max_bytes": args.max_bytes, "files": copied,
        "refused_over_limit": refused, "missing_cited": missing,
        "note": "Copies of the listed result files, byte for byte; regenerate with "
                "the command above, never edit by hand."})
    print(json.dumps({"output": str(output), "copied": len(copied),
                      "bytes": sum(item["bytes"] for item in copied),
                      "refused_over_limit": refused, "missing_cited": missing}, indent=1))


if __name__ == "__main__":
    main()

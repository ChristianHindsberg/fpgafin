"""Write ``run_info.json`` next to a result: what produced it and how to read it.

Result-producing commands call :func:`write_run_info` at the end of a run. The
file records the command, git commit and dirty flag, date, machine, inputs, the
hypothesis the result tests, and how to analyse it (``how_to_analyse`` with
``tables``, ``plots``, ``confirms_if``, ``refutes_if``), plus the evidence label
and caveats.

Two optional keys follow ``caveats`` when a command passes them:
``simulator``, the simulator options the run used (a
``src.research.simulator_mode.simulator_record`` dict, or a list or dict of
them for a command that runs several variants), stored as given; and
``arguments``, the command's resolved arguments (``vars(args)``, defaults
included) made JSON-safe with sorted keys. Omitted when not passed, so older
files and callers keep their exact form.
"""

import csv
import hashlib
import json
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

FILE_NAME = "run_info.json"


def file_sha256(path):
    """Hex SHA-256 of a file, read in 1 MiB blocks."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path):
    """Parse a UTF-8 JSON file."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    """Write ``value`` as UTF-8 JSON, indent 1, LF newlines, one trailing newline."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1) + "\n", encoding="utf-8", newline="\n")


def write_csv(path, header, rows):
    """Write a UTF-8 CSV: one header row, then ``rows``."""
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def command_line(module, argv=None):
    """The command as documented: ``python -m <module> <args>``."""
    args = sys.argv[1:] if argv is None else list(argv)
    return " ".join(["python", "-m", module, *map(str, args)])


def git_state(root="."):
    """(commit, dirty) of the repository at ``root``; (None, None) outside a repository."""
    def git(*args):
        done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                              encoding="utf-8", check=False)
        return done.stdout.strip() if done.returncode == 0 else None
    try:
        commit = git("rev-parse", "HEAD")
        status = git("status", "--porcelain", "--untracked-files=no")
    except OSError:
        return None, None
    return commit, (bool(status) if status is not None else None)


def json_safe(value):
    """``value`` as plain JSON: paths to str, tuples and sets to lists, dict keys sorted.

    Anything else that JSON cannot hold (a function, an array) becomes its ``str``.
    """
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): json_safe(value[key]) for key in sorted(value, key=str)}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((json_safe(item) for item in value), key=str)
    if hasattr(value, "item") and getattr(value, "shape", None) == ():
        return json_safe(value.item())
    return str(value)


def build_run_info(*, name, title, command, hypothesis, how_to_analyse, evidence_label,
                   inputs=(), caveats=(), git_commit=None, git_dirty=None, date=None,
                   machine=None, simulator=None, args=None):
    """Assemble the run_info dict in schema order. Pure: every value is passed in.

    ``simulator`` and ``args`` are optional: when None their keys (``simulator``,
    ``arguments``) are left out (module docstring).
    """
    analyse = {"tables": dict(how_to_analyse.get("tables", {})),
               "plots": list(how_to_analyse.get("plots", [])),
               "confirms_if": how_to_analyse.get("confirms_if", ""),
               "refutes_if": how_to_analyse.get("refutes_if", "")}
    info = {"name": name, "title": title, "command": command, "git_commit": git_commit,
            "git_dirty": git_dirty, "date": date, "machine": machine, "inputs": list(inputs),
            "hypothesis": hypothesis, "how_to_analyse": analyse,
            "evidence_label": evidence_label, "caveats": list(caveats)}
    if simulator is not None:
        info["simulator"] = simulator
    if args is not None:
        info["arguments"] = json_safe(dict(args))
    return info


def write_run_info(output_dir, *, command, root=".", **fields):
    """Fill git state, date and hostname, then write ``<output_dir>/run_info.json``.

    ``fields`` are the :func:`build_run_info` arguments (``simulator`` and
    ``args`` optional). Explicit ``git_commit``,
    ``git_dirty``, ``date`` and ``machine`` win over the probed values (for results
    produced elsewhere). Returns the written dict.
    """
    commit, dirty = git_state(root)
    fields.setdefault("git_commit", commit)
    fields.setdefault("git_dirty", dirty)
    fields.setdefault("date", datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    fields.setdefault("machine", socket.gethostname())
    info = build_run_info(command=command, **fields)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / FILE_NAME).write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
    return info

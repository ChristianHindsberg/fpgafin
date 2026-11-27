"""Extra ITCH sample days: manifest schema, file-name dates, and the trading-date check.

``manifests/itch-extra-days.json`` lists the free EMI files that may be added as
evaluation-only days (frozen models, nothing refit): the file name, the date
inferred from the name, a status and a role (``years`` for the across-years race
study, ``sealed`` for a second sealed Gate A day). ``scripts/reproduce.sh`` reads it.

An ITCH 5.0 System Event message carries a nanoseconds-since-midnight timestamp
and an event code but no calendar date, so the date itself cannot be read from
the feed. :func:`date_check` therefore combines (1) the date inferred from the
file name, which must be a weekday; (2) the session structure of the system
events, starting with the first one, which must be Start of Messages (``O``)
before Start of Market Hours (``Q``) at 09:30, and the End of Market Hours
(``M``) time, which tells a full day (16:00) from an early close; and (3) the
closing-price check: the last Nasdaq trade before the market close per symbol
against the published daily close (as in ``results/date-check/``). Only (3) ties
the file to one calendar day. Everything here takes and returns plain values.
"""

import datetime as dt
import re
import struct
from decimal import Decimal

import numpy as np

from ..data.itch import EXECUTED_WITH_PRICE, SYSTEM_EVENT, TRADE, ItchScanner

SCHEMA = "itch-extra-days-v1"
STATUSES = ("candidate", "approved", "downloaded", "extracted", "processed", "excluded")
# Statuses whose files the data stage downloads or reuses.
ACTIVE_STATUSES = ("approved", "downloaded", "extracted", "processed")
ROLES = ("years", "sealed")
ENTRY_FIELDS = ("file", "inferred_date", "status", "role")
BASE_URL = "https://emi.nasdaq.com/ITCH/Nasdaq%20ITCH/"

SECOND_NS = 1_000_000_000
MARKET_OPEN_NS = 34_200 * SECOND_NS    # 09:30:00
MARKET_CLOSE_NS = 57_600 * SECOND_NS   # 16:00:00
EARLY_CLOSE_NS = 46_800 * SECOND_NS    # 13:00:00
SESSION_ORDER = "OSQMEC"               # ITCH 5.0 system event codes in session order
CLOSE_TOLERANCE_PRICE4 = 500           # $0.05: the last trade is not the closing auction
CLOSE_MATCH_SHARE = 2 / 3

_NAME_PATTERNS = (
    # 01302019.NASDAQ_ITCH50.gz: MMDDYYYY
    (re.compile(r"^(\d{2})(\d{2})(\d{4})\.NASDAQ_ITCH50\.gz$"),
     lambda m, year: (int(m[3]), int(m[1]), int(m[2]))),
    # S071321-v50.txt.gz: SMMDDYY
    (re.compile(r"^S(\d{2})(\d{2})(\d{2})-v50\.txt\.gz$"),
     lambda m, year: (2000 + int(m[3]), int(m[1]), int(m[2]))),
    # itch50_05_15.gz: MM_DD, the year is not in the name
    (re.compile(r"^itch50_(\d{2})_(\d{2})\.gz$"),
     lambda m, year: (year, int(m[1]), int(m[2]))),
)


def infer_date(file_name, year=None):
    """ISO date implied by an EMI file name; ``year`` is needed for ``itch50_MM_DD.gz``."""
    for pattern, parts in _NAME_PATTERNS:
        match = pattern.match(file_name)
        if match:
            y, m, d = parts(match, year)
            if y is None:
                raise ValueError(f"{file_name}: the year is not in the name; pass year")
            return dt.date(y, m, d).isoformat()
    raise ValueError(f"{file_name}: not a known EMI ITCH file name")


def validate_manifest(manifest):
    """Check the extra-days manifest; return its entries. Raises ``ValueError``."""
    if manifest.get("schema") != SCHEMA:
        raise ValueError(f"schema must be {SCHEMA}")
    entries = manifest.get("days")
    if not isinstance(entries, list) or not entries:
        raise ValueError("days must be a non-empty list")
    files, dates = set(), set()
    for entry in entries:
        missing = [field for field in ENTRY_FIELDS if field not in entry]
        if missing:
            raise ValueError(f"{entry.get('file', entry)}: missing {missing}")
        name, date = entry["file"], entry["inferred_date"]
        year = int(date[:4]) if re.match(r"^\d{4}-", str(date)) else None
        if infer_date(name, year) != date:
            raise ValueError(f"{name}: inferred_date {date} does not match the name")
        if dt.date.fromisoformat(date).weekday() >= 5:
            raise ValueError(f"{name}: {date} is a weekend")
        if entry["status"] not in STATUSES:
            raise ValueError(f"{name}: status must be one of {STATUSES}")
        if entry["role"] not in ROLES:
            raise ValueError(f"{name}: role must be one of {ROLES}")
        if name in files or date in dates:
            raise ValueError(f"{name}: duplicate file or date")
        files.add(name)
        dates.add(date)
    return entries


def select(entries, *, role=None, statuses=None):
    """Entries with ``role`` (any when None) and a status in ``statuses`` (any when None)."""
    return [e for e in entries if (role is None or e["role"] == role)
            and (statuses is None or e["status"] in statuses)]


def source_url(entry, base_url=BASE_URL):
    return entry.get("url") or base_url + entry["file"]


# --------------------------------------------------------------------- raw file head

def gzip_header(head):
    """``{"mtime": int or None, "name": str or None}`` from the first bytes of a gzip file.

    The original file name and modification time are optional gzip header fields;
    they are reported as supporting evidence, never as the date.
    """
    if len(head) < 10 or head[:2] != b"\x1f\x8b":
        raise ValueError("not a gzip stream")
    flags = head[3]
    mtime = struct.unpack("<I", head[4:8])[0] or None
    at = 10
    if flags & 0x04:   # FEXTRA
        at += 2 + struct.unpack("<H", head[at:at + 2])[0]
    name = None
    if flags & 0x08:   # FNAME
        end = head.index(b"\x00", at)
        name = head[at:end].decode("latin-1")
    return {"mtime": mtime, "name": name}


def system_events(rows):
    """``[(timestamp_ns, code)]`` of the System Event rows of decoded columns, in order."""
    kind = np.asarray(rows["kind"])
    mask = kind == SYSTEM_EVENT
    return [(int(t), chr(int(c))) for t, c in
            zip(np.asarray(rows["timestamp_ns"])[mask], np.asarray(rows["aux"])[mask])]


def first_system_event(stream_head):
    """``(timestamp_ns, code)`` of the first System Event in a decompressed stream head.

    ``stream_head`` is the first bytes of the decompressed day; a message cut at
    the end is ignored. Returns None when the head holds no System Event.
    """
    scanner = ItchScanner(locates=[])
    rows = scanner.feed(stream_head)
    for row in rows:
        if row[2] == SYSTEM_EVENT:
            return int(row[0]), chr(int(row[9]))
    return None


def session_check(events, first=None):
    """Session structure from the System Events ``[(timestamp_ns, code)]``.

    ``first`` is the first System Event of the raw stream when it was read
    separately (it must equal ``events[0]`` when both are given).
    """
    first = first or (events[0] if events else None)
    times = {}
    for timestamp, code in events:
        times.setdefault(code, timestamp)
    codes = [code for _, code in events if code in SESSION_ORDER]
    ordered = codes == sorted(codes, key=SESSION_ORDER.index)
    open_ns, close_ns = times.get("Q"), times.get("M")
    full_day = close_ns is not None and abs(close_ns - MARKET_CLOSE_NS) < 60 * SECOND_NS
    early = close_ns is not None and abs(close_ns - EARLY_CLOSE_NS) < 60 * SECOND_NS
    checks = {
        "first_event_is_start_of_messages": first is not None and first[1] == "O",
        "first_event_before_market_open": (first is not None and open_ns is not None
                                           and first[0] < open_ns),
        "first_event_matches_extracted": (not events or first is None
                                          or tuple(first) == tuple(events[0])),
        "events_in_session_order": ordered and all(c in times for c in SESSION_ORDER),
        "market_open_at_0930": (open_ns is not None
                                and abs(open_ns - MARKET_OPEN_NS) < 60 * SECOND_NS),
        "market_close_at_1600_or_1300": full_day or early,
    }
    return {"first_event": None if first is None else {"timestamp_ns": first[0],
                                                       "code": first[1]},
            "times_ns": times, "session": "full" if full_day else
            ("early_close" if early else "unknown"),
            "checks": checks, "passed": all(checks.values())}


# ------------------------------------------------------------------- closing prices

def last_trade_before(rows, cutoff_ns):
    """Price(4) of the last printable C or P execution before ``cutoff_ns``; None if none.

    Same rule as ``results/date-check/`` (last C/P trade before 16:00).
    """
    kind = np.asarray(rows["kind"])
    t = np.asarray(rows["timestamp_ns"])
    printable = (kind == EXECUTED_WITH_PRICE) & (np.asarray(rows["aux"]) == ord("Y"))
    mask = (printable | (kind == TRADE)) & (t < cutoff_ns)
    index = np.flatnonzero(mask)
    return int(np.asarray(rows["price"])[index[-1]]) if len(index) else None


def price4(text):
    """Dollar string to price(4) integer, exactly."""
    return int((Decimal(str(text)) * 10_000).to_integral_value())


def close_rows(day, last_trades, closes):
    """Per-symbol comparison rows; ``closes`` maps symbol to the published close string."""
    rows = []
    for symbol in sorted(last_trades):
        if symbol not in closes or last_trades[symbol] is None:
            continue
        published = price4(closes[symbol])
        diff = abs(last_trades[symbol] - published)
        rows.append({"day": day, "symbol": symbol, "itch_last_trade_price4": last_trades[symbol],
                     "published_close_price4": published, "abs_diff_price4": diff,
                     "within_tolerance": diff <= CLOSE_TOLERANCE_PRICE4})
    return rows


def date_check(file_name, inferred_date, session, comparisons):
    """Combine the name, session and closing-price checks into a status.

    ``confirmed``: the date is a weekday, the session checks pass, and at least
    two symbols were compared with at least two thirds within $0.05.
    ``structure-only``: no published closes yet. ``failed``: anything else.
    """
    weekday = dt.date.fromisoformat(inferred_date).weekday() < 5
    within = sum(r["within_tolerance"] for r in comparisons)
    closes_match = (len(comparisons) >= 2
                    and within >= CLOSE_MATCH_SHARE * len(comparisons))
    if not (weekday and session["passed"]):
        status = "failed"
    elif not comparisons:
        status = "structure-only"
    else:
        status = "confirmed" if closes_match else "failed"
    return {"file": file_name, "inferred_date": inferred_date, "weekday": weekday,
            "session": session, "closes_compared": len(comparisons),
            "closes_within_tolerance": int(within),
            "close_tolerance_price4": CLOSE_TOLERANCE_PRICE4, "closes": comparisons,
            "status": status,
            "note": "ITCH system events carry no calendar date; only the closing-price "
                    "comparison ties the file to one day"}


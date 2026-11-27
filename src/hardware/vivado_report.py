"""Extract a small, explicit subset of routed Vivado text reports.

Missing fields remain null. This parser does not turn a report into a physical
measurement. The one derived number, ``achievable_period_ns``, is the
constraint minus the worst setup slack: the period this placement and routing
would meet, not an Fmax (a different constraint gives a different placement).
"""

import re


def _row(report: str, name: str):
    match = re.search(
        rf"^\s*\|\s*{re.escape(name)}\s*\|\s*([0-9,]+(?:\.[0-9]+)?)\s*\|",
        report, re.MULTILINE,
    )
    if not match:
        return None
    # Block RAM Tile counts in half-tile steps when a RAMB18 is used.
    value = float(match.group(1).replace(",", ""))
    return int(value) if value.is_integer() else value


def _slacks(report: str):
    lines = report.splitlines()
    for index, line in enumerate(lines):
        if "WNS(ns)" not in line or "TNS(ns)" not in line:
            continue
        for candidate in lines[index + 1:index + 5]:
            numbers = re.match(
                r"^\s*\|?\s*(-?\d+(?:\.\d+)?)\s*\|?\s+(-?\d+(?:\.\d+)?)\b", candidate)
            if numbers:
                return float(numbers.group(1)), float(numbers.group(2))
    return None, None


def _top(report: str):
    """The ``| Design : <top>`` field of the report header, or None."""
    match = re.search(r"^\|\s*Design\s*:\s*(\S+)", report, re.MULTILINE)
    return match.group(1) if match else None


def _vivado_version(report: str):
    """``2025.2`` from ``| Tool Version : Vivado v.2025.2 (lin64) ...``, or None."""
    match = re.search(r"^\|\s*Tool Version\s*:\s*Vivado\s+v\.(\S+)", report, re.MULTILINE)
    return match.group(1) if match else None


def _clock_period(report: str):
    """The period of the only clock in the Clock Summary; None if absent or several."""
    lines = report.splitlines()
    for index, line in enumerate(lines):
        if not re.match(r"^\s*Clock\s+Waveform\(ns\)\s+Period\(ns\)", line):
            continue
        periods = []
        for row in lines[index + 2:]:
            match = re.match(r"^\s*\S+\s+\{[^}]*\}\s+(\d+(?:\.\d+)?)\b", row)
            if not match:
                break
            periods.append(float(match.group(1)))
        return periods[0] if len(periods) == 1 else None
    return None


def achievable_period_ns(period_ns, wns_ns):
    """Constraint minus worst setup slack (ns, to the picosecond), or None.

    This is the achievable period at this placement, not an Fmax.
    """
    if period_ns is None or wns_ns is None:
        return None
    return round(float(period_ns) - float(wns_ns), 3)


def parse_reports(utilization: str, timing: str, power=None, *, core=None, period_ns=None,
                  vivado_version=None):
    """Return routed utilization and timing fields or null when absent.

    ``core``, ``period_ns`` and ``vivado_version`` come from the build's own
    records when given. Otherwise the version and top module are read from the
    timing report header and the period from its Clock Summary (single-clock
    designs only); ``core`` stays null.
    """
    wns, tns = _slacks(timing)
    if period_ns is None:
        period_ns = _clock_period(timing)
    period_ns = None if period_ns is None else float(period_ns)
    return {
        "core": core,
        "top": _top(timing),
        "period_ns": period_ns,
        "vivado_version": vivado_version or _vivado_version(timing),
        "slice_luts": _row(utilization, "Slice LUTs"),
        "slice_registers": _row(utilization, "Slice Registers"),
        "block_ram_tiles": _row(utilization, "Block RAM Tile"),
        "dsps": _row(utilization, "DSPs"),
        "wns_ns": wns,
        "tns_ns": tns,
        "achievable_period_ns": achievable_period_ns(period_ns, wns),
        "power_w": None,
        "source": "vivado-routed-report",
    }

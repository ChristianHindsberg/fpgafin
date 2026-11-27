"""Capacity model of the on-chip ITCH book (``rtl/itch_book.sv``).

The RTL keeps orders in a two-choice hash table (two banks of ``2**sets_bits``
sets by four ways) and prices in a ``2**ladder_bits``-tick window per side. It
fails closed when both candidate sets are full, and it is not tradable while
an order outside the window could be at the touch. This module replays the
exact placement policy and window classification over one symbol-day so the
results can state, per symbol-day, whether the on-chip book would have stayed
exact, without running the RTL simulation over the full day.
"""

import numpy as np

from ..data.itch import (
    ADD,
    ADD_ATTRIBUTED,
    CANCEL,
    DELETE,
    EXECUTED,
    EXECUTED_WITH_PRICE,
    REPLACE,
    SYSTEM_EVENT,
    TRADING_ACTION,
)


def hash_a(ref, bits):
    return (ref ^ (ref >> bits) ^ (ref >> (2 * bits))) & ((1 << bits) - 1)


def hash_b(ref, bits):
    return ((ref * 2654435761) & 0xFFFFFFFF) >> (32 - bits)


def capacity_report(events, *, ladder_base, tick=100, sets_bits=12, ways=4, ladder_bits=11,
                    share_bits=24):
    """Return overflow, window, and width counts for one symbol-day.

    ``outside_touch_removals`` counts executions, cancels and deletes of an order
    outside the ladder window, while the market is open and trading, when that
    order could be the touch (a bid above or ask below the window, or any
    outside order while its side has nothing inside the window). Python adds
    such a removal to the touch flows; the RTL cannot see the order's price, so
    it faults instead (fails closed), and the day is not exact on chip.
    """
    occupancy = {0: np.zeros(1 << sets_bits, dtype=np.int64),
                 1: np.zeros(1 << sets_bits, dtype=np.int64)}
    location, remaining, sides, placement = {}, {}, {}, {}
    inside = {1: 0, -1: 0}
    market_open = trading = False
    levels = (1 << ladder_bits) - 1          # the top index is reserved
    report = {"orders": 0, "overflows": 0, "outside_window_adds": 0,
              "harmful_outside_adds": 0, "off_grid_inside": 0, "wide_orders": 0,
              "large_refs": 0, "peak_live": 0, "outside_touch_removals": 0}

    def insert(ref, side, price, shares):
        report["orders"] += 1
        if ref >= (1 << 31):
            report["large_refs"] += 1
            return
        if shares >= (1 << share_bits):
            report["wide_orders"] += 1
        offset = price - ladder_base
        index = offset // tick
        outside = offset < 0 or index >= levels
        harmful = outside and ((side > 0 and offset >= 0) or (side < 0 and offset < 0))
        if outside:
            report["outside_window_adds"] += 1
            if harmful:
                report["harmful_outside_adds"] += 1
        elif price % tick != ladder_base % tick:
            report["off_grid_inside"] += 1
        a, b = hash_a(ref, sets_bits), hash_b(ref, sets_bits)
        used_a, used_b = occupancy[0][a], occupancy[1][b]
        if used_a < ways and (used_a <= used_b or used_b == ways):
            occupancy[0][a] += 1
            location[ref] = (0, a)
        elif used_b < ways:
            occupancy[1][b] += 1
            location[ref] = (1, b)
        else:
            report["overflows"] += 1
            return
        remaining[ref] = shares
        sides[ref] = side
        placement[ref] = (outside, harmful)
        if not outside:
            inside[side] += 1
        report["peak_live"] = max(report["peak_live"], len(location))

    def remove(ref):
        bank, index = location.pop(ref)
        occupancy[bank][index] -= 1
        remaining.pop(ref)
        outside, _ = placement.pop(ref)
        if not outside:
            inside[sides[ref]] -= 1
        return sides.pop(ref)

    def touch_flow(ref, amount):
        # A removal Python may count as touch flow but the RTL cannot price.
        outside, harmful = placement[ref]
        could_be_touch = harmful or inside[sides[ref]] == 0
        if amount > 0 and outside and market_open and trading and could_be_touch:
            report["outside_touch_removals"] += 1

    kinds = events["kind"].tolist()
    aux = events["aux"].tolist()
    for i, kind in enumerate(kinds):
        ref = int(events["ref"][i])
        if kind == SYSTEM_EVENT:
            if aux[i] == ord("Q"):
                market_open = True
            elif aux[i] == ord("M"):
                market_open = False
        elif kind == TRADING_ACTION:
            trading = aux[i] == ord("T")
        elif kind in (ADD, ADD_ATTRIBUTED):
            insert(ref, int(events["side"][i]), int(events["price"][i]),
                   int(events["shares"][i]))
        elif kind == REPLACE:
            if ref in location:
                insert(int(events["new_ref"][i]), remove(ref), int(events["price"][i]),
                       int(events["shares"][i]))
        elif kind == DELETE and ref in location:
            touch_flow(ref, remaining[ref])
            remove(ref)
        elif kind in (EXECUTED, EXECUTED_WITH_PRICE, CANCEL) and ref in location:
            touch_flow(ref, min(int(events["shares"][i]), remaining[ref]))
            remaining[ref] -= int(events["shares"][i])
            if remaining[ref] <= 0:
                remove(ref)
    report["exact_on_chip"] = (report["overflows"] == 0 and report["large_refs"] == 0
                               and report["off_grid_inside"] == 0
                               and report["wide_orders"] == 0
                               and report["outside_touch_removals"] == 0)
    return report

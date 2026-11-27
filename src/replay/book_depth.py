"""Walk the displayed far-side depth of a replayed ITCH book (T64).

A marketable order for ``shares`` arriving after event ``k`` takes the
opposite side's displayed levels from the touch outward: the asks upward for
a buy, the bids downward for a sell. Levels are rebuilt from the replay's
removal and add columns (the same ones :mod:`src.replay.itch_queue_sim`
reads), so hidden liquidity is invisible and our order never changes other
participants' behavior. Levels are probed on the ``tick`` grid from the
replay's touch outward, at most ``max_levels`` ticks; shares that the probed
levels cannot supply are priced at the last probed level with liquidity and
flagged as short. With ``shortfall_ticks`` > 0 (T68) they are priced
pessimistically instead: split into lots of the mean walked size per level,
lot ``j`` costs ``j * shortfall_ticks`` ticks beyond the last level.
"""

from dataclasses import dataclass

import numba
import numpy as np
from numba import types
from numba.typed import Dict

from ..data.l3_book import ACTION_ADD

MAX_LEVELS = 2_000


@numba.njit(cache=True)
def _walk(action, r_side, r_price, r_shares, new_entry, new_price, new_shares, best_bid,
          best_ask, q_event, q_side, q_shares, tick, max_levels, shortfall_ticks):
    n = action.shape[0]
    queries = q_event.shape[0]
    order = np.argsort(q_event, kind="mergesort")
    notional = np.zeros(queries, dtype=np.int64)
    walked = np.zeros(queries, dtype=np.int64)
    levels = np.zeros(queries, dtype=np.int64)
    short = np.zeros(queries, dtype=np.bool_)
    touch_empty = np.zeros(queries, dtype=np.bool_)
    bids = Dict.empty(key_type=types.int64, value_type=types.int64)
    asks = Dict.empty(key_type=types.int64, value_type=types.int64)
    qi = 0
    while qi < queries and q_event[order[qi]] < 0:
        qi += 1
    for j in range(n):
        act = action[j]
        if act != 0 and act != ACTION_ADD:
            book = bids if r_side[j] > 0 else asks
            p = r_price[j]
            if p in book:
                left = book[p] - r_shares[j]
                if left > 0:
                    book[p] = left
                else:
                    del book[p]
        if new_entry[j] == j:
            book = bids if r_side[j] > 0 else asks
            p = new_price[j]
            if p in book:
                book[p] += new_shares[j]
            else:
                book[p] = new_shares[j]
        while qi < queries and q_event[order[qi]] == j:
            q = order[qi]
            qi += 1
            want = q_shares[q]
            if want <= 0:
                continue
            if q_side[q] > 0:
                book, price, step = asks, best_ask[j], tick
            else:
                book, price, step = bids, best_bid[j], -tick
            if price <= 0:
                short[q] = True
                continue
            if price not in book:
                touch_empty[q] = True
            last = 0
            left = want
            for _ in range(max_levels):
                if price <= 0:
                    break
                if price in book:
                    take = book[price] if book[price] < left else left
                    notional[q] += take * price
                    left -= take
                    levels[q] += 1
                    last = price
                    if left == 0:
                        break
                price += step
            walked[q] = want - left
            if left > 0:
                short[q] = True
                if last > 0 and shortfall_ticks > 0:
                    lot = walked[q] // levels[q] if levels[q] > 0 else 1
                    if lot < 1:
                        lot = 1
                    # The lot counter must not reuse j, the event index of the outer
                    # loop: that skipped every later query (fixed 2026-10-28).
                    lot_number = 0
                    while left > 0:
                        lot_number += 1
                        take = lot if lot < left else left
                        worse = last + step * shortfall_ticks * lot_number
                        notional[q] += take * (worse if worse > 0 else 0)
                        left -= take
                    walked[q] = want
                elif last > 0:
                    notional[q] += left * last
                    walked[q] = want
    return notional, walked, levels, short, touch_empty


@dataclass(frozen=True)
class DepthWalk:
    """Per-query result of :func:`walk_far_side`.

    ``notional`` is the sum of shares x price(4) taken (short shares priced at
    the last level with liquidity); ``levels`` counts the price levels touched;
    ``short`` marks queries the probed depth could not fill; ``touch_empty``
    marks queries whose replay touch had no rebuilt level (a consistency check
    that should stay zero).
    """

    notional: np.ndarray
    walked: np.ndarray
    levels: np.ndarray
    short: np.ndarray
    touch_empty: np.ndarray


@dataclass(frozen=True)
class Route:
    """Another venue's book for :func:`walk_consolidated`.

    ``delay_ns`` is the venue's inbound delay (IEX's 350 us speed bump, T77): a
    take sent at time t meets that book as it stands at t + ``delay_ns``.
    """

    replay: object
    delay_ns: int = 0


ROUTE_LEVELS = 32   # displayed levels per venue a consolidated take may use


@numba.njit(cache=True)
def _levels(action, r_side, r_price, r_shares, new_entry, new_price, new_shares, best_bid,
            best_ask, q_event, q_side, k, tick, max_levels):
    """The first ``k`` displayed far-side levels (price, shares) after each query's event."""
    n = action.shape[0]
    queries = q_event.shape[0]
    order = np.argsort(q_event, kind="mergesort")
    prices = np.zeros((queries, k), dtype=np.int64)
    sizes = np.zeros((queries, k), dtype=np.int64)
    bids = Dict.empty(key_type=types.int64, value_type=types.int64)
    asks = Dict.empty(key_type=types.int64, value_type=types.int64)
    qi = 0
    while qi < queries and q_event[order[qi]] < 0:
        qi += 1
    for j in range(n):
        act = action[j]
        if act != 0 and act != ACTION_ADD:
            book = bids if r_side[j] > 0 else asks
            p = r_price[j]
            if p in book:
                left = book[p] - r_shares[j]
                if left > 0:
                    book[p] = left
                else:
                    del book[p]
        if new_entry[j] == j:
            book = bids if r_side[j] > 0 else asks
            p = new_price[j]
            if p in book:
                book[p] += new_shares[j]
            else:
                book[p] = new_shares[j]
        while qi < queries and q_event[order[qi]] == j:
            q = order[qi]
            qi += 1
            if q_side[q] > 0:
                book, price, step = asks, best_ask[j], tick
            else:
                book, price, step = bids, best_bid[j], -tick
            found = 0
            for _ in range(max_levels):
                if price <= 0 or found == k:
                    break
                if price in book:
                    prices[q, found] = price
                    sizes[q, found] = book[price]
                    found += 1
                price += step
    return prices, sizes


@numba.njit(cache=True)
def _walk_merged(prices, sizes, q_side, q_shares, shortfall_ticks, tick):
    """Walk merged multi-venue levels best price first (size 0 marks an empty slot)."""
    queries = prices.shape[0]
    notional = np.zeros(queries, dtype=np.int64)
    walked = np.zeros(queries, dtype=np.int64)
    levels = np.zeros(queries, dtype=np.int64)
    short = np.zeros(queries, dtype=np.bool_)
    for q in range(queries):
        want = q_shares[q]
        if want <= 0:
            continue
        sign = 1 if q_side[q] > 0 else -1
        key = np.where(sizes[q] > 0, sign * prices[q], 9_223_372_036_854_775_807)
        order = np.argsort(key, kind="mergesort")
        left = want
        last = 0
        for idx in order:
            if sizes[q, idx] <= 0:
                break
            take = sizes[q, idx] if sizes[q, idx] < left else left
            notional[q] += take * prices[q, idx]
            left -= take
            levels[q] += 1
            last = prices[q, idx]
            if left == 0:
                break
        walked[q] = want - left
        if left > 0:
            short[q] = True
            if last > 0 and shortfall_ticks > 0:
                lot = walked[q] // levels[q] if levels[q] > 0 else 1
                if lot < 1:
                    lot = 1
                lot_number = 0
                while left > 0:
                    lot_number += 1
                    take = lot if lot < left else left
                    worse = last + sign * tick * shortfall_ticks * lot_number
                    notional[q] += take * (worse if worse > 0 else 0)
                    left -= take
                walked[q] = want
            elif last > 0:
                notional[q] += left * last
                walked[q] = want
    return notional, walked, levels, short


def far_side_levels(replay, *, event, side, tick, k=ROUTE_LEVELS, max_levels=MAX_LEVELS):
    """``(prices, sizes)``, shape ``(..., k)``: the first ``k`` far-side levels after ``event``.

    Unused slots have size 0. Queries with ``event < 0`` return empty levels.
    """
    shape = np.broadcast(np.asarray(event), np.asarray(side)).shape
    q_event, q_side = (
        np.ascontiguousarray(np.broadcast_to(np.asarray(v, dtype=np.int64), shape)).ravel()
        for v in (event, side))
    if np.any(q_event >= replay.timestamp_ns.size):
        raise ValueError("event index past the end of the replay")
    prices, sizes = _levels(replay.action, replay.side, replay.price, replay.shares,
                            replay.new_entry, replay.new_price, replay.new_shares,
                            replay.best_bid, replay.best_ask, q_event, q_side, int(k),
                            int(tick), int(max_levels))
    return prices.reshape(shape + (k,)), sizes.reshape(shape + (k,))


def walk_consolidated(replay, routes, *, event, side, shares, tick, shortfall_ticks=0,
                      k=ROUTE_LEVELS):
    """Take ``shares`` across ``replay`` and the ``routes`` books, best displayed price first.

    ``event`` indexes ``replay``; ``routes`` are :class:`Route` values (a bare
    replay is a route without delay). Each route book is read at its last event
    at or before that event's timestamp plus the route's delay (venue clocks
    taken as aligned). The merged
    walk uses at most ``k`` levels per venue; a shortfall is priced as in
    :func:`walk_far_side`. ``touch_empty`` is reported all False (a per-venue
    check of :func:`walk_far_side` that does not apply to a merged book).
    """
    shape = np.broadcast(np.asarray(event), np.asarray(side), np.asarray(shares)).shape
    event = np.broadcast_to(np.asarray(event, dtype=np.int64), shape)
    side = np.broadcast_to(np.asarray(side, dtype=np.int64), shape)
    times = np.where(event >= 0, replay.timestamp_ns[np.maximum(event, 0)], -1)
    books = [far_side_levels(replay, event=event, side=side, tick=tick, k=k)]
    for route in routes:
        route = route if isinstance(route, Route) else Route(route)
        other = route.replay
        e = np.searchsorted(other.timestamp_ns, times + route.delay_ns, side="right") - 1
        e = np.where(event >= 0, e, -1)
        books.append(far_side_levels(other, event=e, side=side, tick=tick, k=k))
    prices = np.concatenate([p for p, _ in books], axis=-1).reshape(-1, k * len(books))
    sizes = np.concatenate([s for _, s in books], axis=-1).reshape(-1, k * len(books))
    q_shares = np.ascontiguousarray(np.broadcast_to(np.asarray(shares, dtype=np.int64),
                                                    shape)).ravel()
    q_side = np.ascontiguousarray(side).ravel()
    q_shares = np.where(np.ascontiguousarray(event).ravel() >= 0, q_shares, 0)
    notional, walked, levels, short = _walk_merged(
        np.ascontiguousarray(prices), np.ascontiguousarray(sizes), q_side, q_shares,
        int(shortfall_ticks), int(tick))
    return DepthWalk(notional.reshape(shape), walked.reshape(shape), levels.reshape(shape),
                     short.reshape(shape), np.zeros(shape, dtype=bool))


def walk_far_side(replay, *, event, side, shares, tick, max_levels=MAX_LEVELS,
                  shortfall_ticks=0):
    """Take ``shares`` from the far side right after ``event`` (index into the replay).

    ``side`` is ours (+1 buy walks the asks, -1 sell walks the bids). Arrays
    broadcast. Queries with ``event < 0`` or ``shares <= 0`` cost nothing.
    ``shortfall_ticks`` 0 (the default) prices a shortfall at the last level
    with liquidity; above 0 it prices lot ``j`` of the shortfall ``j *
    shortfall_ticks`` ticks beyond it (the module docstring).
    """
    shape = np.broadcast(np.asarray(event), np.asarray(side), np.asarray(shares)).shape
    q_event, q_side, q_shares = (
        np.ascontiguousarray(np.broadcast_to(np.asarray(v, dtype=np.int64), shape)).ravel()
        for v in (event, side, shares))
    if np.any(q_event >= replay.timestamp_ns.size):
        raise ValueError("event index past the end of the replay")
    out = _walk(replay.action, replay.side, replay.price, replay.shares, replay.new_entry,
                replay.new_price, replay.new_shares, replay.best_bid, replay.best_ask,
                q_event, q_side, q_shares, int(tick), int(max_levels), int(shortfall_ticks))
    return DepthWalk(*(value.reshape(shape) for value in out))

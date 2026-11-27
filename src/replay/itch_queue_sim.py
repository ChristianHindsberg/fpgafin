"""Exact-queue passive order simulation on a replayed ITCH book.

A hypothetical displayed limit order is decided after event ``d`` and arrives
``latency_ns`` later. Arrival is placed between ITCH events by timestamp; for
events whose timestamp equals the arrival time the race is unknowable from
replay, so two bounds are simulated:

* ``optimistic``: our order arrives before those events;
* ``pessimistic``: our order arrives after them.

The queue ahead starts at the displayed shares at our price after event ``d``
and moves with every add and removal at that price until arrival. After
arrival:

* removals of orders that entered before arrival shrink the queue ahead;
* executions of orders that entered after arrival (behind us) are matched
  against any remaining queue ahead first and then fill us, because
  price-time priority would have filled us before them;
* an execution on our side at a price worse than ours means the aggressor
  swept through our level, so the rest of our order fills (``sweep_cap``
  caps that fill at the shares executed at the worse price instead: the
  aggressor would have traded those shares with us first, and no more);
* an opposite-side add at a price that crosses ours would have traded with us.

The order is rejected (post-only) when it would cross the book at arrival,
and is cancelled ``life`` after arrival or at the close. Our order never
changes other participants' behavior; that limitation is stated in the
research contract. Markouts are integers in half price units, so the midpoint
``(bid + ask) / 2`` stays exact: ``adverse = 2*p - (bid + ask)`` for a buy
(positive means the market moved against the fill).
"""

from dataclasses import dataclass

import numba
import numpy as np

from ..data.l3_book import ACTION_ADD, ACTION_EXECUTE

STATUS_OK = 0
STATUS_REJECTED = 1
STATUS_NO_ARRIVAL = 2


@numba.njit(cache=True)
def _simulate(ts, action, r_side, r_price, r_entry, r_shares, new_entry, new_price,
              new_shares, bid0, ask0, tradable, close_ns,
              q_decision, q_side, q_price, q_size, q_ahead, q_latency, q_bound,
              q_cancel, horizons, markouts, sweep_cap):
    queries = q_decision.shape[0]
    n = ts.shape[0]
    h_count = horizons.shape[0]
    m_count = markouts.shape[0]
    life = horizons[h_count - 1]
    status = np.zeros(queries, dtype=np.int64)
    arrival_ns = np.zeros(queries, dtype=np.int64)
    ahead_at_arrival = np.zeros(queries, dtype=np.int64)
    first_fill_ns = np.full(queries, -1, dtype=np.int64)
    filled = np.zeros((queries, h_count), dtype=np.int64)
    adverse = np.zeros((queries, h_count, m_count), dtype=np.int64)
    covered = np.zeros((queries, h_count, m_count), dtype=np.int64)
    for q in range(queries):
        d = q_decision[q]
        s = q_side[q]
        p = q_price[q]
        remaining = q_size[q]
        t_arrival = ts[d] + q_latency[q]
        arrival_ns[q] = t_arrival
        if q_bound[q] == 0:
            a = np.searchsorted(ts, t_arrival, side="left")
        else:
            a = np.searchsorted(ts, t_arrival, side="right")
        if a <= d:
            a = d + 1
        if a >= n or t_arrival > close_ns:
            status[q] = STATUS_NO_ARRIVAL
            continue
        ahead = q_ahead[q]
        for j in range(d + 1, a):
            act = action[j]
            if act != 0 and act != ACTION_ADD and r_side[j] == s and r_price[j] == p:
                ahead -= r_shares[j]
            if new_entry[j] == j and r_side[j] == s and new_price[j] == p:
                ahead += new_shares[j]
        if ahead < 0:
            ahead = 0
        ahead_at_arrival[q] = ahead
        before = a - 1
        if not tradable[before] or (s > 0 and p >= ask0[before]) or (
                s < 0 and p <= bid0[before]):
            status[q] = STATUS_REJECTED
            continue
        deadline = t_arrival + life
        j = a
        cancel = q_cancel[q]
        while j < n and remaining > 0 and ts[j] <= deadline and ts[j] <= close_ns:
            # A cancel arriving at ``cancel`` removes the order: optimistically
            # ahead of same-timestamp events, pessimistically behind them.
            if cancel >= 0 and (ts[j] > cancel or (q_bound[q] == 0 and ts[j] == cancel)):
                break
            fill = 0
            act = action[j]
            if act != 0 and act != ACTION_ADD and r_side[j] == s:
                if r_price[j] == p:
                    amount = r_shares[j]
                    if r_entry[j] < a:
                        ahead -= amount
                        if ahead < 0:
                            ahead = 0
                    elif act == ACTION_EXECUTE:
                        use = amount if amount < ahead else ahead
                        ahead -= use
                        fill = amount - use
                elif act == ACTION_EXECUTE and (
                        (s > 0 and r_price[j] < p) or (s < 0 and r_price[j] > p)):
                    fill = r_shares[j] if sweep_cap else remaining
            if new_entry[j] == j and r_side[j] == -s and (
                    (s > 0 and new_price[j] <= p) or (s < 0 and new_price[j] >= p)):
                fill += new_shares[j]
            if fill > 0:
                if fill > remaining:
                    fill = remaining
                remaining -= fill
                t_fill = ts[j]
                if first_fill_ns[q] < 0:
                    first_fill_ns[q] = t_fill
                for h in range(h_count):
                    if t_fill > t_arrival + horizons[h]:
                        continue
                    filled[q, h] += fill
                    for m in range(m_count):
                        t_mark = t_fill + markouts[m]
                        if t_mark > close_ns:
                            continue
                        k = np.searchsorted(ts, t_mark, side="right") - 1
                        if k < 0 or not tradable[k]:
                            continue
                        mid2 = bid0[k] + ask0[k]
                        covered[q, h, m] += fill
                        if s > 0:
                            adverse[q, h, m] += fill * (2 * p - mid2)
                        else:
                            adverse[q, h, m] += fill * (mid2 - 2 * p)
            j += 1
    return (status, arrival_ns, ahead_at_arrival, first_fill_ns, filled, adverse,
            covered)


@dataclass(frozen=True)
class QueueOutcomes:
    """Per-query simulation results.

    ``filled[q, h]`` is shares filled within ``horizons[h]`` of arrival.
    ``adverse_half[q, h, m]`` sums ``shares * adverse half-units`` over those
    fills whose markout ``markouts[m]`` is covered; ``covered[q, h, m]`` is the
    matching share count.
    """

    status: np.ndarray
    arrival_ns: np.ndarray
    ahead_at_arrival: np.ndarray
    first_fill_ns: np.ndarray
    filled: np.ndarray
    adverse_half: np.ndarray
    covered: np.ndarray


def simulate_orders(replay, *, decision, side, price, size, ahead, latency_ns, bound,
                    horizons_ns, markouts_ns, cancel_ns=-1, sweep_cap=False):
    """Simulate one hypothetical order per row of the query arrays.

    ``decision`` holds event indices from ``replay.decision_index``; ``ahead``
    is the displayed queue at ``price`` after that event (feature
    ``queue_ahead_shares``). ``horizons_ns`` must be strictly increasing; its
    last entry is the order life. ``cancel_ns`` is an absolute cancel-arrival
    time per order (-1 for none); fills after it do not happen.

    ``sweep_cap`` (T64, default off = the frozen ``itch-v1`` behaviour): an
    execution on our side at a price worse than ours fills us for at most the
    shares it executed, instead of the rest of our order. Summed over the
    messages of one aggressor's sweep this is the cumulative worse-price
    executed amount, still capped by what remains of our order.
    """
    horizons = np.asarray(horizons_ns, dtype=np.int64)
    markouts = np.asarray(markouts_ns, dtype=np.int64)
    if horizons.size == 0 or np.any(np.diff(horizons) <= 0) or np.any(horizons <= 0):
        raise ValueError("horizons must be positive and strictly increasing")
    if np.any(markouts < 0):
        raise ValueError("markout horizons must be non-negative")
    queries = [np.ascontiguousarray(np.broadcast_to(np.asarray(value, dtype=np.int64),
                                                    np.shape(decision)))
               for value in (decision, side, price, size, ahead, latency_ns, bound,
                             cancel_ns)]
    if np.any(queries[3] <= 0) or np.any(queries[5] < 0):
        raise ValueError("order size must be positive and latency non-negative")
    close = replay.close_ns if replay.close_ns >= 0 else int(replay.timestamp_ns[-1])
    out = _simulate(replay.timestamp_ns, replay.action, replay.side, replay.price,
                    replay.entry, replay.shares, replay.new_entry, replay.new_price,
                    replay.new_shares, replay.best_bid, replay.best_ask, replay.tradable,
                    close, *queries, horizons, markouts, bool(sweep_cap))
    return QueueOutcomes(*out)

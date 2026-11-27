"""Event-driven quote protection (Pivot 1): keep, cancel, or move a resting order.

A passive order posted at a regular `itch-v1` decision rests for its 1 s life.
At every touch-changing event while it rests (the *monitoring events*), a
controller may cancel it, or cancel and repost one tick further from the
touch ("move"). The cancel or the repost reaches the book ``L`` after the
event, so a fill that happens before then still happens. That makes the
value of protection depend directly on latency.

Labels come from the unprotected order: a monitoring event is *imminent
toxic* when the order's first fill is adverse on net (its 100 ms markout
exceeds the rebate) and happens within ``IMMINENT_NS`` of the event.
Features are the same 20 side-normalized INT8 features as the posting model,
computed at every monitoring event, so the on-chip book and tree serve both
decisions.

Plain values in and out; file I/O lives in ``src/commands/itch_protection.py``.
"""

import numpy as np

from ..data.l3_book import BookConfig, replay_book
from ..replay.itch_queue_sim import STATUS_OK, simulate_orders
from .contract_itch import (
    BOOK_CONFIG,
    FILL_HORIZONS_NS,
    MAKER_REBATE,
    MARKOUTS_NS,
    ORDER_LIFE_INDEX,
    ORDER_SHARES,
    POLICY_MARKOUT_INDEX,
    RACE_WINDOW_NS,
    TICK,
    quantize_features,
)

IMMINENT_NS = 50_000_000            # a toxic fill within 50 ms of the event
PROTECTED_CANDIDATES = (0, 2)       # buy and sell joining the touch (offset 0)
LIFE_NS = FILL_HORIZONS_NS[ORDER_LIFE_INDEX]


def value_half(out):
    """Realized value per order (half price(4) units x shares), life horizon."""
    adverse = out.adverse_half[:, ORDER_LIFE_INDEX, POLICY_MARKOUT_INDEX]
    covered = out.covered[:, ORDER_LIFE_INDEX, POLICY_MARKOUT_INDEX]
    return 2 * MAKER_REBATE * covered - adverse


def build_protection_day(events, shifts, *, symbol, day, config=BOOK_CONFIG,
                         reference_latency_ns=1_000):
    """Orders, their monitoring rows, INT8 features, and labels for one symbol-day."""
    decisions = replay_book(events, config)
    monitor_config = BookConfig(tick=config.tick, decision_spacing_ns=0,
                                open_exclusion_ns=config.open_exclusion_ns,
                                close_exclusion_ns=config.close_exclusion_ns,
                                flow_half_life_log2=config.flow_half_life_log2,
                                maximum_spread_ticks=config.maximum_spread_ticks)
    monitor = replay_book(events, monitor_config)
    if not np.array_equal(decisions.timestamp_ns, monitor.timestamp_ns):
        raise AssertionError("both replays must index the same events")
    m_index = monitor.decision_index
    m_ts = monitor.timestamp_ns[m_index]

    candidates = np.asarray(PROTECTED_CANDIDATES)
    n_orders = decisions.decision_index.size * candidates.size
    d_rows = np.repeat(decisions.decision_index, candidates.size)
    cand = np.tile(candidates, decisions.decision_index.size)
    side = np.where(cand < 2, 1, -1)
    price = decisions.decision_price[:, candidates].reshape(n_orders)
    ahead = decisions.decision_features[:, candidates, 8].reshape(n_orders).astype(np.int64)
    base = simulate_orders(decisions, decision=d_rows, side=side, price=price,
                           size=ORDER_SHARES, ahead=ahead, latency_ns=reference_latency_ns,
                           bound=1, horizons_ns=FILL_HORIZONS_NS, markouts_ns=MARKOUTS_NS)
    value = value_half(base)
    toxic = (base.status == STATUS_OK) & (base.first_fill_ns >= 0) & (value < 0)

    order_rows, event_rows = [], []
    for order in range(n_orders):
        if base.status[order] != STATUS_OK:
            continue
        start = base.arrival_ns[order]
        end = base.first_fill_ns[order] if base.first_fill_ns[order] >= 0 else start + LIFE_NS
        lo = np.searchsorted(m_ts, start, side="right")
        hi = np.searchsorted(m_ts, end, side="left")
        if hi > lo:
            order_rows.append(np.full(hi - lo, order, dtype=np.int64))
            event_rows.append(np.arange(lo, hi, dtype=np.int64))
    order_of_row = np.concatenate(order_rows) if order_rows else np.zeros(0, np.int64)
    m_of_row = np.concatenate(event_rows) if event_rows else np.zeros(0, np.int64)
    raw = monitor.decision_features[m_of_row, cand[order_of_row]].astype(np.int64)
    features = quantize_features(raw, shifts)
    row_ts = m_ts[m_of_row]
    first_fill = base.first_fill_ns[order_of_row]
    imminent = toxic[order_of_row] & (first_fill - row_ts <= IMMINENT_NS)
    move_ahead = monitor.decision_features[m_of_row, cand[order_of_row] + 1, 8].astype(np.int64)
    # One tick behind the touch at the monitoring event (T64 ``move_fix``); the
    # queue ``move_ahead`` is the displayed queue at exactly this price.
    move_price = monitor.decision_price[m_of_row, cand[order_of_row] + 1].astype(np.int64)
    return {
        "symbol": symbol, "day": day,
        "order_decision": d_rows, "order_side": side, "order_price": price,
        "order_ahead": ahead, "order_status": base.status, "order_arrival": base.arrival_ns,
        "order_first_fill": base.first_fill_ns, "order_value_reference": value,
        "order_toxic": toxic,
        "row_order": order_of_row, "row_event": m_index[m_of_row], "row_ts": row_ts,
        "row_features": features, "row_label": imminent, "row_move_ahead": move_ahead,
        "row_move_price": move_price,
        "_replay": decisions,
    }


def first_trigger(data, scores, threshold):
    """Per order, the first monitoring row whose score exceeds ``threshold`` (or -1)."""
    trigger = np.full(data["order_decision"].size, -1, dtype=np.int64)
    hit = np.flatnonzero(scores > threshold)
    orders = data["row_order"][hit]
    # rows are ordered by order then time, so the first hit per order is the earliest
    unique, first = np.unique(orders, return_index=True)
    trigger[unique] = hit[first]
    return trigger


def _fill_sums(out):
    """Per-order covered shares and adverse half-units at the life horizon and policy markout."""
    return (out.covered[:, ORDER_LIFE_INDEX, POLICY_MARKOUT_INDEX],
            out.adverse_half[:, ORDER_LIFE_INDEX, POLICY_MARKOUT_INDEX])


def protection_orders(data, trigger, *, latency_ns, bound, sweep_cap=False):
    """Simulation of all orders when triggered ones cancel at latency L (no move).

    Returns the :func:`simulate_orders` output; its per-order ``first_fill_ns``,
    ``covered`` and ``adverse_half`` give the value at any rebate
    (:func:`value_half`). :func:`protection_value` sums it. ``sweep_cap`` is
    passed to :func:`simulate_orders` (T64; default off = ``itch-v1``).
    """
    replay = data["_replay"]
    shift = -RACE_WINDOW_NS if bound == 0 else RACE_WINDOW_NS
    post_latency = max(latency_ns + shift, 0)
    rows = trigger[trigger >= 0]
    cancel = np.full(trigger.size, -1, dtype=np.int64)
    request = data["row_ts"][rows]
    cancel[trigger >= 0] = request + max(latency_ns + shift, 1)
    return simulate_orders(replay, decision=data["order_decision"], side=data["order_side"],
                           price=data["order_price"], size=ORDER_SHARES,
                           ahead=data["order_ahead"], latency_ns=post_latency, bound=bound,
                           horizons_ns=FILL_HORIZONS_NS, markouts_ns=MARKOUTS_NS,
                           cancel_ns=cancel, sweep_cap=sweep_cap)


def protection_value(data, trigger, *, latency_ns, bound, action="cancel", move_fix=False,
                     sweep_cap=False):
    """Total value of all orders when triggered orders cancel (or move) at latency L.

    The order itself is posted with the same latency ``L``. A cancel requested
    at the trigger event reaches the book at ``t + L`` (optimistic: ``L``
    minus the race window, never before the event; pessimistic: plus it).
    ``move`` also posts a new order one tick behind the touch at that time.

    The frozen ``itch-v1`` move (``move_fix=False``) reposts ``ORDER_SHARES``
    at the original price minus one tick with the queue of the price one tick
    behind the touch at the trigger event; the two only agree while the touch
    has not moved. ``move_fix=True`` (T64) reposts the shares still unfilled
    when the cancel lands, at one tick behind the touch at the trigger event,
    with that price's displayed queue. ``sweep_cap`` is passed to every
    :func:`simulate_orders` call.
    """
    replay = data["_replay"]
    shift = -RACE_WINDOW_NS if bound == 0 else RACE_WINDOW_NS
    rows = trigger[trigger >= 0]
    out = protection_orders(data, trigger, latency_ns=latency_ns, bound=bound,
                            sweep_cap=sweep_cap)
    value = value_half(out)
    total = int(value.sum())
    moved_value = 0
    covered, adverse = (int(x.sum()) for x in _fill_sums(out))
    if action == "move" and rows.size:
        orders = np.flatnonzero(trigger >= 0)
        # Only orders with shares left when the cancel lands are reposted.
        alive = out.filled[orders, ORDER_LIFE_INDEX] < ORDER_SHARES
        orders, moved_rows = orders[alive], rows[alive]
        if orders.size:
            side = data["order_side"][orders]
            if move_fix:
                price = data["row_move_price"][moved_rows]
                size = ORDER_SHARES - out.filled[orders, ORDER_LIFE_INDEX]
            else:
                price = data["order_price"][orders] - side * TICK
                size = ORDER_SHARES
            moved = simulate_orders(
                replay, decision=data["row_event"][moved_rows], side=side,
                price=price, size=size,
                ahead=data["row_move_ahead"][moved_rows],
                latency_ns=max(latency_ns + shift, 1), bound=bound,
                horizons_ns=FILL_HORIZONS_NS, markouts_ns=MARKOUTS_NS, sweep_cap=sweep_cap)
            moved_value = int(value_half(moved).sum())
            moved_covered, moved_adverse = (int(x.sum()) for x in _fill_sums(moved))
            covered, adverse = covered + moved_covered, adverse + moved_adverse
    return {"orders": int(trigger.size), "triggered": int(rows.size),
            "value": total + moved_value, "value_original": total,
            "value_moved": moved_value, "covered": covered, "adverse_half": adverse,
            "fills": int((out.filled[:, ORDER_LIFE_INDEX] > 0).sum())}


def oracle_trigger(data):
    """Trigger at the last monitoring event before each toxic order's first fill."""
    trigger = np.full(data["order_decision"].size, -1, dtype=np.int64)
    toxic_rows = np.flatnonzero(data["order_toxic"][data["row_order"]])
    orders = data["row_order"][toxic_rows]
    reverse = toxic_rows[::-1]
    unique, last = np.unique(orders[::-1], return_index=True)
    trigger[unique] = reverse[last]
    return trigger


def trigger_gaps(data, trigger):
    """Signal-to-fill gaps (ns) for triggered orders that were toxic."""
    rows = trigger[trigger >= 0]
    orders = data["row_order"][rows]
    toxic = data["order_toxic"][orders]
    return (data["order_first_fill"][orders] - data["row_ts"][rows])[toxic]


def participant_cancel_gaps(replay, window_ns=10_000_000):
    """How close to a level-clearing sweep real participants cancel at that level.

    For every execution that empties the touch on its side, collect the time
    from each cancel or delete at that price and side within ``window_ns``
    before it. The distribution is an empirical benchmark for how fast other
    participants react before toxic sweeps.
    """
    from ..data.l3_book import ACTION_CANCEL, ACTION_EXECUTE
    ts, action, side, price = replay.timestamp_ns, replay.action, replay.side, replay.price
    bid, ask = replay.best_bid, replay.best_ask
    gaps = []
    sweeps = 0
    for e in np.flatnonzero(action == ACTION_EXECUTE)[1:]:
        before = bid[e - 1] if side[e] > 0 else ask[e - 1]
        after = bid[e] if side[e] > 0 else ask[e]
        if price[e] != before or after == before or not replay.tradable[e - 1]:
            continue
        sweeps += 1
        lo = np.searchsorted(ts, ts[e] - window_ns, side="left")
        window = np.arange(lo, e)
        mask = (action[window] == ACTION_CANCEL) & (side[window] == side[e]) & (
            price[window] == price[e]) & (replay.new_entry[window] != window)
        gaps.append(ts[e] - ts[window[mask]])
    flat = np.concatenate(gaps) if gaps else np.zeros(0, np.int64)
    return {"sweeps": sweeps, "cancels": int(flat.size), "gaps_ns": flat}

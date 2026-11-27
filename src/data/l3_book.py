"""Per-symbol ITCH order-by-order book replay and `itch-v1` raw features.

One deterministic Numba pass rebuilds a symbol's displayed book from an empty
start-of-day state, resolves every execution/cancel/replace to the side,
price, and queue-entry index of the order it touches, records the touch after
every event, and samples decision points with their side-normalized raw
integer features. Hidden-order trades (P) and crosses (Q) never change the
displayed book.

The queue-entry index is what makes queue position exact: an order is ahead of
a hypothetical order that arrived before event ``a`` exactly when its entry
index is lower than ``a``. Replace (U) loses priority, so its new order enters
at the replace index.
"""

from dataclasses import dataclass

import numba
import numpy as np
from numba import types
from numba.typed import Dict

from .itch import (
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

FEATURE_NAMES = (
    "spread_ticks",
    "near_touch_shares",
    "far_touch_shares",
    "near_touch_orders",
    "far_touch_orders",
    "near_level1_shares",
    "far_level1_shares",
    "touch_imbalance_shares",
    "queue_ahead_shares",
    "offset_ticks",
    "near_add_flow",
    "near_cancel_flow",
    "near_execution_flow",
    "far_add_flow",
    "far_cancel_flow",
    "far_execution_flow",
    "last_execution_sign",
    "last_execution_age_log2",
    "near_touch_age_log2",
    "far_touch_age_log2",
)

# Resolved action of each event against the displayed book.
ACTION_NONE = 0
ACTION_ADD = 1
ACTION_EXECUTE = 2
ACTION_CANCEL = 3   # X, D, and the removal half of U

ANOMALY_NAMES = ("unknown_reference", "overfill", "overcancel", "duplicate_reference",
                 "crossed_after_event", "nonpositive_add")

AGE_NONE_LOG2 = 48


@dataclass(frozen=True)
class BookConfig:
    """Parameters of one replay; all integers in ITCH units."""

    tick: int = 100                       # $0.01 in price(4) units
    decision_spacing_ns: int = 250_000_000
    open_exclusion_ns: int = 300_000_000_000
    close_exclusion_ns: int = 300_000_000_000
    flow_half_life_log2: int = 23         # 2**23 ns ~ 8.4 ms
    maximum_spread_ticks: int = 20


@numba.njit(cache=True, inline="always")
def _bit_length(value):
    length = 0
    while value > 0:
        value >>= 1
        length += 1
    return length


@numba.njit(cache=True)
def _best(levels, side):
    best = 0
    found = False
    for price in levels:
        if not found or (price > best if side > 0 else price < best):
            best = price
            found = True
    return best


@numba.njit(cache=True)
def _second(levels, side, best):
    second = 0
    found = False
    for price in levels:
        if price == best:
            continue
        if not found or (price > second if side > 0 else price < second):
            second = price
            found = True
    return second


@numba.njit(cache=True)
def _replay(ts, kind, side, ref, new_ref, shares, price, aux,
            tick, spacing, open_exclusion, close_exclusion, half_life, max_spread):
    n = ts.shape[0]
    r_action = np.zeros(n, dtype=np.int64)
    r_side = np.zeros(n, dtype=np.int64)
    r_price = np.zeros(n, dtype=np.int64)
    r_entry = np.full(n, -1, dtype=np.int64)
    r_shares = np.zeros(n, dtype=np.int64)
    r_new_entry = np.full(n, -1, dtype=np.int64)
    bid0 = np.zeros(n, dtype=np.int64)
    ask0 = np.zeros(n, dtype=np.int64)
    tradable = np.zeros(n, dtype=np.bool_)
    anomalies = np.zeros(6, dtype=np.int64)

    slots = Dict.empty(key_type=types.int64, value_type=types.int64)
    o_side = np.zeros(n + 1, dtype=np.int64)
    o_price = np.zeros(n + 1, dtype=np.int64)
    o_shares = np.zeros(n + 1, dtype=np.int64)
    o_entry = np.zeros(n + 1, dtype=np.int64)
    used = 0
    bid_shares = Dict.empty(key_type=types.int64, value_type=types.int64)
    bid_count = Dict.empty(key_type=types.int64, value_type=types.int64)
    ask_shares = Dict.empty(key_type=types.int64, value_type=types.int64)
    ask_count = Dict.empty(key_type=types.int64, value_type=types.int64)
    best_bid = 0
    best_ask = 0

    market_open = False
    open_ts = -1
    close_ts = -1
    trading = False
    # flows[side_index, metric]: side 0 bid, 1 ask; metric 0 add, 1 cancel, 2 execute
    flows = np.zeros((2, 3), dtype=np.int64)
    last_bucket = 0
    last_exec_ts = -1
    last_exec_side = 0
    touch_change_ts = np.full(2, -1, dtype=np.int64)
    last_decision = -(1 << 62)

    capacity = n
    d_index = np.zeros(capacity, dtype=np.int64)
    d_features = np.zeros((capacity, 4, 20), dtype=np.int32)   # raw values stay far below 2**31
    d_price = np.zeros((capacity, 4), dtype=np.int64)
    decisions = 0

    for i in range(n):
        t = ts[i]
        k = kind[i]
        bucket = t >> half_life
        if bucket > last_bucket:
            steps = bucket - last_bucket
            if steps > 63:
                steps = 63
            for a in range(2):
                for b in range(3):
                    flows[a, b] >>= steps
            last_bucket = bucket
        before_bid = best_bid
        before_ask = best_ask
        before_bid_size = bid_shares[best_bid] if best_bid != 0 else 0
        before_ask_size = ask_shares[best_ask] if best_ask != 0 else 0
        added_side = 0
        added_price = 0

        if k == SYSTEM_EVENT:
            if aux[i] == 81:      # Q: start of market hours
                market_open = True
                open_ts = t
            elif aux[i] == 77:    # M: end of market hours
                market_open = False
                close_ts = t
        elif k == TRADING_ACTION:
            trading = aux[i] == 84  # T
        elif k == ADD or k == ADD_ATTRIBUTED or k == REPLACE:
            add_side = side[i]
            add_price = price[i]
            add_ref = ref[i]
            if k == REPLACE:
                add_ref = new_ref[i]
                if ref[i] in slots:
                    slot = slots[ref[i]]
                    removed = o_shares[slot]
                    add_side = o_side[slot]
                    r_action[i] = ACTION_CANCEL
                    r_side[i] = add_side
                    r_price[i] = o_price[slot]
                    r_entry[i] = o_entry[slot]
                    r_shares[i] = removed
                    if add_side > 0:
                        bid_shares[o_price[slot]] -= removed
                        bid_count[o_price[slot]] -= 1
                        if bid_count[o_price[slot]] == 0:
                            del bid_shares[o_price[slot]]
                            del bid_count[o_price[slot]]
                    else:
                        ask_shares[o_price[slot]] -= removed
                        ask_count[o_price[slot]] -= 1
                        if ask_count[o_price[slot]] == 0:
                            del ask_shares[o_price[slot]]
                            del ask_count[o_price[slot]]
                    del slots[ref[i]]
                else:
                    anomalies[0] += 1
                    add_side = 0
            else:
                r_action[i] = ACTION_ADD
                r_side[i] = add_side
                r_price[i] = add_price
                r_entry[i] = i
                r_shares[i] = shares[i]
            if add_side != 0:
                if shares[i] <= 0 or add_price <= 0:
                    anomalies[5] += 1
                elif add_ref in slots:
                    anomalies[3] += 1
                else:
                    slot = used
                    used += 1
                    slots[add_ref] = slot
                    o_side[slot] = add_side
                    o_price[slot] = add_price
                    o_shares[slot] = shares[i]
                    o_entry[slot] = i
                    r_new_entry[i] = i
                    added_side = add_side
                    added_price = add_price
                    if add_side > 0:
                        if add_price in bid_shares:
                            bid_shares[add_price] += shares[i]
                            bid_count[add_price] += 1
                        else:
                            bid_shares[add_price] = shares[i]
                            bid_count[add_price] = 1
                    else:
                        if add_price in ask_shares:
                            ask_shares[add_price] += shares[i]
                            ask_count[add_price] += 1
                        else:
                            ask_shares[add_price] = shares[i]
                            ask_count[add_price] = 1
                    if trading and market_open:
                        index = 0 if add_side > 0 else 1
                        touch = before_bid if add_side > 0 else before_ask
                        if touch == 0 or (add_price >= touch if add_side > 0
                                          else add_price <= touch):
                            flows[index, 0] += shares[i]
        elif (k == EXECUTED or k == EXECUTED_WITH_PRICE or k == CANCEL
              or k == DELETE):
            if ref[i] in slots:
                slot = slots[ref[i]]
                remaining = o_shares[slot]
                amount = remaining if k == DELETE else shares[i]
                if amount > remaining:
                    anomalies[1 if (k == EXECUTED or k == EXECUTED_WITH_PRICE) else 2] += 1
                    amount = remaining
                order_side = o_side[slot]
                order_price = o_price[slot]
                execute = k == EXECUTED or k == EXECUTED_WITH_PRICE
                r_action[i] = ACTION_EXECUTE if execute else ACTION_CANCEL
                r_side[i] = order_side
                r_price[i] = order_price
                r_entry[i] = o_entry[slot]
                r_shares[i] = amount
                o_shares[slot] = remaining - amount
                if order_side > 0:
                    bid_shares[order_price] -= amount
                    if o_shares[slot] == 0:
                        bid_count[order_price] -= 1
                        if bid_count[order_price] == 0:
                            del bid_shares[order_price]
                            del bid_count[order_price]
                else:
                    ask_shares[order_price] -= amount
                    if o_shares[slot] == 0:
                        ask_count[order_price] -= 1
                        if ask_count[order_price] == 0:
                            del ask_shares[order_price]
                            del ask_count[order_price]
                if o_shares[slot] == 0:
                    del slots[ref[i]]
                index = 0 if order_side > 0 else 1
                touch = before_bid if order_side > 0 else before_ask
                if trading and market_open and order_price == touch:
                    flows[index, 2 if execute else 1] += amount
                if execute:
                    last_exec_ts = t
                    last_exec_side = order_side
            else:
                anomalies[0] += 1

        if added_side > 0 and (best_bid == 0 or added_price > best_bid):
            best_bid = added_price
        elif best_bid != 0 and best_bid not in bid_shares:
            best_bid = _best(bid_shares, 1) if len(bid_shares) else 0
        if added_side < 0 and (best_ask == 0 or added_price < best_ask):
            best_ask = added_price
        elif best_ask != 0 and best_ask not in ask_shares:
            best_ask = _best(ask_shares, -1) if len(ask_shares) else 0
        if best_bid != 0 and best_bid not in bid_shares:
            best_bid = _best(bid_shares, 1) if len(bid_shares) else 0
        if best_ask != 0 and best_ask not in ask_shares:
            best_ask = _best(ask_shares, -1) if len(ask_shares) else 0
        if best_bid != before_bid:
            touch_change_ts[0] = t
        if best_ask != before_ask:
            touch_change_ts[1] = t
        bid0[i] = best_bid
        ask0[i] = best_ask
        valid_book = best_bid > 0 and best_ask > 0 and best_bid < best_ask
        if (best_bid > 0 and best_ask > 0 and best_bid >= best_ask and market_open
                and trading):
            anomalies[4] += 1
        tradable[i] = market_open and trading and valid_book

        if not tradable[i] or open_ts < 0 or t < open_ts + open_exclusion:
            continue
        if t - last_decision < spacing:
            continue
        after_bid_size = bid_shares[best_bid]
        after_ask_size = ask_shares[best_ask]
        if (best_bid == before_bid and best_ask == before_ask
                and after_bid_size == before_bid_size and after_ask_size == before_ask_size):
            continue
        spread = best_ask - best_bid
        if spread // tick > max_spread or spread < tick:
            continue
        last_decision = t
        d_index[decisions] = i
        second_bid = _second(bid_shares, 1, best_bid)
        second_ask = _second(ask_shares, -1, best_ask)
        for candidate in range(4):
            near = 1 if candidate < 2 else -1
            offset = candidate % 2
            near_best = best_bid if near > 0 else best_ask
            far_best = best_ask if near > 0 else best_bid
            near_levels = bid_shares if near > 0 else ask_shares
            near_counts = bid_count if near > 0 else ask_count
            far_levels = ask_shares if near > 0 else bid_shares
            far_counts = ask_count if near > 0 else bid_count
            near_second = second_bid if near > 0 else second_ask
            far_second = second_ask if near > 0 else second_bid
            p = near_best - near * offset * tick
            d_price[decisions, candidate] = p
            f = d_features[decisions, candidate]
            ni = 0 if near > 0 else 1
            fi = 1 - ni
            f[0] = spread // tick
            f[1] = near_levels[near_best]
            f[2] = far_levels[far_best]
            f[3] = near_counts[near_best]
            f[4] = far_counts[far_best]
            f[5] = near_levels[near_second] if near_second != 0 else 0
            f[6] = far_levels[far_second] if far_second != 0 else 0
            f[7] = f[1] - f[2]
            f[8] = near_levels[p] if p in near_levels else 0
            f[9] = offset
            f[10] = flows[ni, 0]
            f[11] = flows[ni, 1]
            f[12] = flows[ni, 2]
            f[13] = flows[fi, 0]
            f[14] = flows[fi, 1]
            f[15] = flows[fi, 2]
            f[16] = 0 if last_exec_ts < 0 else (1 if last_exec_side == near else -1)
            f[17] = AGE_NONE_LOG2 if last_exec_ts < 0 else _bit_length(t - last_exec_ts)
            f[18] = (AGE_NONE_LOG2 if touch_change_ts[ni] < 0
                     else _bit_length(t - touch_change_ts[ni]))
            f[19] = (AGE_NONE_LOG2 if touch_change_ts[fi] < 0
                     else _bit_length(t - touch_change_ts[fi]))
        decisions += 1

    # Drop decisions inside the closing exclusion once the close is known.
    keep = decisions
    if close_ts >= 0:
        keep = 0
        for j in range(decisions):
            if ts[d_index[j]] <= close_ts - close_exclusion:
                keep += 1
    return (r_action, r_side, r_price, r_entry, r_shares, r_new_entry, bid0, ask0,
            tradable, anomalies, d_index[:keep].copy(), d_features[:keep].copy(),
            d_price[:keep].copy(), open_ts, close_ts)


@dataclass(frozen=True)
class BookReplay:
    """Arrays produced by :func:`replay_book` (one entry per input event)."""

    timestamp_ns: np.ndarray
    kind: np.ndarray
    action: np.ndarray
    side: np.ndarray
    price: np.ndarray
    entry: np.ndarray
    shares: np.ndarray
    new_entry: np.ndarray
    new_price: np.ndarray
    new_shares: np.ndarray
    best_bid: np.ndarray
    best_ask: np.ndarray
    tradable: np.ndarray
    anomalies: dict
    decision_index: np.ndarray
    decision_features: np.ndarray      # (decisions, 4 candidates, 20) raw int32
    decision_price: np.ndarray         # (decisions, 4) candidate limit prices
    open_ns: int
    close_ns: int

    def state_hash(self):
        """SHA-256 over every replay output; equal hashes mean identical replays."""
        from hashlib import sha256
        digest = sha256()
        for array in (self.action, self.side, self.price, self.entry, self.shares,
                      self.new_entry, self.best_bid, self.best_ask, self.tradable,
                      self.decision_index, self.decision_features, self.decision_price):
            digest.update(np.ascontiguousarray(array).tobytes())
        return digest.hexdigest()


# Candidate order within a decision: (side, offset) for index 0..3.
CANDIDATES = ((1, 0), (1, 1), (-1, 0), (-1, 1))


def replay_book(events, config=BookConfig()):
    """Replay one symbol-day of decoded events (``events_as_columns`` output).

    Events must contain this symbol's messages plus the global system events,
    in file order.
    """
    columns = {name: np.ascontiguousarray(events[name], dtype=np.int64)
               for name in ("timestamp_ns", "kind", "side", "ref", "new_ref", "shares",
                            "price", "aux")}
    if np.any(np.diff(columns["timestamp_ns"]) < 0):
        raise ValueError("ITCH timestamps regress within a symbol stream")
    out = _replay(columns["timestamp_ns"], columns["kind"], columns["side"],
                  columns["ref"], columns["new_ref"], columns["shares"],
                  columns["price"], columns["aux"], config.tick,
                  config.decision_spacing_ns, config.open_exclusion_ns,
                  config.close_exclusion_ns, config.flow_half_life_log2,
                  config.maximum_spread_ticks)
    (action, side, price, entry, shares, new_entry, bid0, ask0, tradable, anomalies,
     decision_index, decision_features, decision_price, open_ns, close_ns) = out
    new_price = np.where(new_entry >= 0, columns["price"], 0)
    new_shares = np.where(new_entry >= 0, columns["shares"], 0)
    return BookReplay(
        timestamp_ns=columns["timestamp_ns"], kind=columns["kind"], action=action,
        side=side, price=price, entry=entry, shares=shares, new_entry=new_entry,
        new_price=new_price, new_shares=new_shares, best_bid=bid0, best_ask=ask0, tradable=tradable,
        anomalies=dict(zip(ANOMALY_NAMES, (int(value) for value in anomalies))),
        decision_index=decision_index, decision_features=decision_features,
        decision_price=decision_price, open_ns=int(open_ns), close_ns=int(close_ns))

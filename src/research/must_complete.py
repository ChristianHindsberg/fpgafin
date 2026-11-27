"""Must-complete parent framing: post passively, then take the rest, against taking now.

A parent order must be done. At each `itch-v1` candidate (same decisions, same
exact-queue fills, same latency grid and race bounds as Gate A) the choice is
to take now at the far touch, or to post the candidate's limit order for its
1 s life and take whatever is unfilled at the deadline. All amounts are half
price(4) units (so the midpoint stays an integer), ``side`` is +1 buy and -1
sell, ``mid2_0 = bid + ask`` after the decision event and ``far0`` the
opposite touch then.

* take now, per share: ``side * (2 * far0 - mid2_0) + 2 * TAKER_FEE``;
* post, per filled share at the limit price ``p``:
  ``side * (2 * p - mid2_0) - 2 * MAKER_REBATE``; per unfilled share at the
  deadline ``arrival + life``: ``side * (2 * far_deadline - mid2_0) +
  2 * TAKER_FEE`` with ``far_deadline`` the opposite touch after the last event
  at or before the deadline;
* saving = ``shares * take - post`` summed over the order (positive: posting
  beat taking). A rejected (would-cross) candidate takes, saving 0.

An order whose deadline is past the close, or whose book is not tradable at
the deadline, or that never arrived, is *uncovered*: its saving is set to 0,
it is excluded from every per-candidate mean, and it is counted. This is a
secondary analysis; it does not change the `itch-v1` labels or dataset files.

Plain values in and out; file I/O lives in ``src/commands/itch_must_complete.py``.
"""

import numpy as np

from ..data.l3_book import replay_book
from ..replay.itch_queue_sim import STATUS_NO_ARRIVAL, STATUS_REJECTED, simulate_orders
from .contract_itch import (
    BOOK_CONFIG,
    FILL_HORIZONS_NS,
    LATENCY_GRID_NS,
    MAKER_REBATE,
    MARKOUTS_NS,
    ORDER_LIFE_INDEX,
    ORDER_SHARES,
    POLICY_MARKOUT_INDEX,
    TAKER_FEE,
)
from .itch_dataset import candidate_grid

SCHEMA = "itch-v1-must-complete"
LIFE_NS = FILL_HORIZONS_NS[ORDER_LIFE_INDEX]


def take_cost_half(side, mid2_0, far0):
    """Cost per share of taking now (half-spread plus taker fee), half price(4) units."""
    side, mid2_0, far0 = (np.asarray(v, dtype=np.int64) for v in (side, mid2_0, far0))
    return side * (2 * far0 - mid2_0) + 2 * TAKER_FEE


def saving_half(side, price, mid2_0, far0, far_deadline, filled, shares=ORDER_SHARES, *,
                take_now_half=None, deadline_take_half=None):
    """Saving of posting over taking now, summed over the order (half price(4) x shares).

    Arrays broadcast: per-candidate values against per-cell ``filled`` and
    ``far_deadline``. ``filled`` shares fill at ``price``; the rest is taken at
    ``far_deadline``. No rejection or coverage handling here.

    ``take_now_half`` and ``deadline_take_half`` (T64 ``take_latency``; default
    None = the frozen touch-priced takes) replace the two take legs by whole-order
    costs in half price(4) x shares, fee included: taking all ``shares`` now and
    taking the unfilled shares at the deadline (``src/research/sim_fidelity.py``
    walks the far-side depth for them).
    """
    side, price, mid2_0, far0, far_deadline, filled = (
        np.asarray(v, dtype=np.int64) for v in (side, price, mid2_0, far0, far_deadline, filled))
    unfilled = shares - filled
    if deadline_take_half is None:
        deadline = unfilled * (side * (2 * far_deadline - mid2_0) + 2 * TAKER_FEE)
    else:
        deadline = np.asarray(deadline_take_half, dtype=np.int64)
    post = filled * (side * (2 * price - mid2_0) - 2 * MAKER_REBATE) + deadline
    if take_now_half is None:
        return shares * take_cost_half(side, mid2_0, far0) - post
    return np.asarray(take_now_half, dtype=np.int64) - post


def build_must_complete_day(events, *, symbol, day, config=BOOK_CONFIG,
                            latencies=LATENCY_GRID_NS):
    """Per candidate and per (latency, bound) cell, the saving of posting then taking.

    Keys (``n`` candidates, ``L`` latencies, 2 bounds):

    * ``saving_half`` ``(n, L, 2)`` int64, 0 where rejected or uncovered;
    * ``filled`` ``(n, L, 2)`` shares filled within the order life;
    * ``uncovered`` and ``rejected`` ``(n, L, 2)`` bool;
    * ``far_deadline`` ``(n, L, 2)`` the opposite touch at the deadline (0 if uncovered);
    * ``gate_a_value_half`` ``(n, L, 2)`` the Gate A realized value of the same order
      (``itch_dataset.realized_value_half``), for side-by-side comparison;
    * ``mid2_0``, ``far0``, ``side``, ``offset``, ``price``, ``decision_ns`` per candidate,
      and ``raw_features`` ``(n, 20)``, identical to ``build_symbol_day``'s.
    """
    replay = replay_book(events, config)
    grid = candidate_grid(replay, latencies)
    n, latency_list = grid["n"], grid["latencies"]
    policy_markout = (MARKOUTS_NS[POLICY_MARKOUT_INDEX],)
    out = simulate_orders(replay, **grid["query"], horizons_ns=FILL_HORIZONS_NS,
                          markouts_ns=policy_markout)
    shape = (n, len(latency_list), 2)
    status = out.status.reshape(shape)
    filled = out.filled[:, ORDER_LIFE_INDEX].reshape(shape)
    gate_a = (2 * MAKER_REBATE * out.covered[:, ORDER_LIFE_INDEX, 0]
              - out.adverse_half[:, ORDER_LIFE_INDEX, 0]).reshape(shape)
    deadline = out.arrival_ns.reshape(shape) + LIFE_NS
    del out

    ts = replay.timestamp_ns
    rows = grid["decision_rows"]
    side = grid["side"]
    bid0, ask0 = replay.best_bid[rows].astype(np.int64), replay.best_ask[rows].astype(np.int64)
    mid2_0 = bid0 + ask0
    far0 = np.where(side > 0, ask0, bid0)
    close = replay.close_ns if replay.close_ns >= 0 else int(ts[-1])
    k = np.searchsorted(ts, deadline, side="right") - 1
    k_safe = np.maximum(k, 0)
    far_deadline = np.where(side[:, None, None] > 0, replay.best_ask[k_safe],
                            replay.best_bid[k_safe]).astype(np.int64)
    rejected = status == STATUS_REJECTED
    uncovered = ~rejected & ((status == STATUS_NO_ARRIVAL) | (deadline > close) | (k < 0)
                             | ~replay.tradable[k_safe])
    far_deadline[uncovered | rejected] = 0
    price = grid["price"].astype(np.int64)
    saving = saving_half(side[:, None, None], price[:, None, None], mid2_0[:, None, None],
                         far0[:, None, None], far_deadline, filled)
    saving[rejected | uncovered] = 0
    return {
        "schema": SCHEMA, "symbol": symbol, "day": day,
        "latencies_ns": np.asarray(latency_list, dtype=np.int64),
        "raw_features": grid["raw"].astype(np.int64),
        "side": side, "offset": grid["offset"], "price": price,
        "decision_ns": ts[rows], "mid2_0": mid2_0, "far0": far0.astype(np.int64),
        "status": status, "filled": filled, "rejected": rejected, "uncovered": uncovered,
        "far_deadline": far_deadline, "saving_half": saving, "gate_a_value_half": gate_a,
    }


def symbol_day_cell(saving, uncovered, mask):
    """Saving per covered candidate of posting ``mask`` (others take): one symbol-day, one cell."""
    covered = ~np.asarray(uncovered, dtype=bool)
    total = int(np.asarray(saving)[np.asarray(mask, dtype=bool) & covered].sum())
    return total / max(int(covered.sum()), 1)

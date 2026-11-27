"""Simulator fidelity and fee regimes (T64): how far do the headline numbers move?

Four audit findings are switched on one at a time, and all together, against
the frozen `itch-v1` behaviour (every option defaults off, so the labels, the
dataset files and every earlier number are unchanged):

* ``sweep_cap`` (F2): an execution on our side at a worse price fills us for
  at most the shares it executed (:func:`simulate_orders`);
* ``move_fix`` (F3): the protection "move" reposts the unfilled shares one
  tick behind the touch at the trigger event (:func:`protection_value`);
* ``take_latency`` (F4): the must-complete take-now reaches the book at
  ``decision + L`` under the same race bounds as the posted order, and both
  takes walk the displayed far-side depth (:func:`walked_takes`);
* fee regimes (F5): (taker fee, maker rebate) pairs applied after the
  simulation, which is exact because every value is linear in the fees
  (:data:`FEE_REGIMES`, :func:`fee_adjusted`).

All amounts are half price(4) units (x shares), as in ``must_complete`` and
``itch_protection``; fees are given in half price(4) units per share so the
$0.00305 top tier stays an integer (61). Plain values in and out; file I/O
lives in ``src/commands/itch_fidelity.py``.
"""

import numpy as np

from ..data.l3_book import replay_book
from ..replay.book_depth import walk_consolidated, walk_far_side
from ..replay.itch_queue_sim import STATUS_NO_ARRIVAL, STATUS_REJECTED, simulate_orders
from .contract_itch import (
    BOOK_CONFIG,
    FILL_HORIZONS_NS,
    MAKER_REBATE,
    MARKOUTS_NS,
    ORDER_LIFE_INDEX,
    ORDER_SHARES,
    POLICY_MARKOUT_INDEX,
    TAKER_FEE,
    TICK,
)
from .itch_dataset import candidate_grid
from .itch_protection import first_trigger, protection_value
from .must_complete import saving_half

SCHEMA = "itch-v1-sim-fidelity"
LIFE_NS = FILL_HORIZONS_NS[ORDER_LIFE_INDEX]
LATENCIES_NS = (100, 1_000, 30_000, 10_000_000)

CONTRACT_TAKER2 = 2 * TAKER_FEE          # 60 half units = $0.0030
CONTRACT_REBATE2 = 2 * MAKER_REBATE      # 40 half units = $0.0020
TAPE_DEFAULT = "tape_default"
# (name, taker fee, maker rebate) in half price(4) units per share; None = per-tape default.
FEE_REGIMES = (
    ("contract", CONTRACT_TAKER2, CONTRACT_REBATE2),       # $0.0030 / $0.0020 (itch-v1)
    (TAPE_DEFAULT, CONTRACT_TAKER2, None),                 # $0.0030 / Nasdaq default by tape
    ("top_tier", CONTRACT_TAKER2, 61),                     # $0.0030 / $0.00305
    ("cap10_rebate8", 20, 16),                             # $0.0010 / $0.0008
    ("cap10_rebate5", 20, 10),                             # $0.0010 / $0.0005
    ("cap10_rebate0", 20, 0),                              # $0.0010 / $0
)
# Nasdaq "All other firms" displayed-add credit (docs/DATA.md): $0.0013 Tape C,
# $0.0018 Tapes A and B.
TAPE_DEFAULT_REBATE2 = {"A": 36, "B": 36, "C": 26}
# ITCH 5.0 Stock Directory Market Category -> consolidated tape (listing market).
MARKET_CATEGORY_TAPE = {"Q": "C", "G": "C", "S": "C",          # Nasdaq tiers
                        "N": "A",                              # NYSE
                        "A": "B", "P": "B", "Z": "B", "V": "B"}  # NYSE American, Arca, Cboe, IEX

# (name, sweep_cap, move_fix, take_latency)
VARIANTS = (
    ("baseline", False, False, False),
    ("f2_sweep_cap", True, False, False),
    ("f3_move_fix", False, True, False),
    ("f4_take_latency", False, False, True),
    ("all", True, True, True),
)
PROTECTION_POLICIES = ("keep_all", "tree_int8_cancel", "tree_int8_move")


def regime_fees(regime, tape=None):
    """(taker2, rebate2) of a :data:`FEE_REGIMES` entry; the tape is needed for the default."""
    name, taker2, rebate2 = regime
    if rebate2 is None:
        if tape not in TAPE_DEFAULT_REBATE2:
            raise ValueError(f"{name} needs the symbol's tape (A, B or C), got {tape!r}")
        rebate2 = TAPE_DEFAULT_REBATE2[tape]
    return taker2, rebate2


def fee_adjusted(saving_sum, filled_sum, taker2, rebate2):
    """Must-complete saving under other fees, from the contract-fee saving.

    The saving depends on the fees only through ``filled * (taker + rebate)``
    (each filled share avoids the taker fee and earns the rebate), so it moves
    by ``filled * ((taker2 + rebate2) - (60 + 40))``. Exact in integers.
    """
    return saving_sum + filled_sum * ((taker2 + rebate2) - (CONTRACT_TAKER2 + CONTRACT_REBATE2))


def value_at_rebate(covered, adverse, rebate2):
    """Gate A or protection value ``rebate2 * covered - adverse`` (half units x shares)."""
    return rebate2 * np.asarray(covered, dtype=np.int64) - np.asarray(adverse, dtype=np.int64)


def arrival_event(timestamps, decision, latency, bound):
    """Index of the last event before our order's arrival, as in :func:`simulate_orders`.

    ``latency`` is the race-shifted query latency. Optimistic (``bound`` 0)
    arrives before same-timestamp events, pessimistic after them, and never
    before the event after the decision. Returns ``(index, arrived)``.
    """
    ts = np.asarray(timestamps)
    t = ts[decision] + latency
    a = np.where(bound == 0, np.searchsorted(ts, t, side="left"),
                 np.searchsorted(ts, t, side="right"))
    a = np.maximum(a, decision + 1)
    arrived = a < ts.size
    return np.minimum(a, ts.size) - 1, arrived


def walked_takes(replay, *, decision_rows, side, mid2_0, query_latency, bound, unfilled,
                 deadline_event, shares=ORDER_SHARES, tick=TICK, shortfall_ticks=0, routes=()):
    """Whole-order take costs (half units x shares, contract taker fee included).

    Take now: ``shares`` walk the far side after the last event before
    ``decision + query_latency`` (race bounds as in :func:`arrival_event`).
    Deadline: the ``unfilled`` shares walk the far side after
    ``deadline_event``. Both are measured against ``mid2_0`` at the decision.
    Arrays broadcast to the ``(n, L, 2)`` cell shape. ``shortfall_ticks`` is
    passed to :func:`walk_far_side` (0, the default, is T64's pricing).
    ``routes`` (T76) are other venues' replays of the same symbol-day: both takes
    then walk the consolidated displayed book (:func:`walk_consolidated`); our
    post and its fills stay on ``replay``. Returns ``(take_now_half,
    deadline_half, diagnostics)``.
    """
    side = np.asarray(side, dtype=np.int64)
    mid2_0 = np.asarray(mid2_0, dtype=np.int64)
    now_event, arrived = arrival_event(replay.timestamp_ns, decision_rows, query_latency, bound)
    now_event = np.where(arrived, now_event, -1)
    def walk(**query):
        if routes:
            return walk_consolidated(replay, routes, tick=tick, shortfall_ticks=shortfall_ticks,
                                     **query)
        return walk_far_side(replay, tick=tick, shortfall_ticks=shortfall_ticks, **query)

    now = walk(event=now_event, side=side, shares=shares)
    unfilled = np.asarray(unfilled, dtype=np.int64)
    deadline_event = np.asarray(deadline_event, dtype=np.int64)
    later = walk(event=np.where(unfilled > 0, deadline_event, -1), side=side, shares=unfilled)
    take_now = side * (2 * now.notional - shares * mid2_0) + shares * CONTRACT_TAKER2
    deadline = side * (2 * later.notional - unfilled * mid2_0) + unfilled * CONTRACT_TAKER2
    deadline = np.where(unfilled > 0, deadline, 0)
    diagnostics = {"take_now_short": now.short & arrived, "take_now_levels": now.levels,
                   "take_now_touch_empty": now.touch_empty & arrived,
                   "deadline_short": later.short & (unfilled > 0),
                   "deadline_touch_empty": later.touch_empty & (unfilled > 0)}
    return take_now, deadline, diagnostics


def build_fidelity_day(events, *, symbol, day, config=BOOK_CONFIG, latencies=LATENCIES_NS,
                       shortfall_ticks=0, routes=()):
    """Gate A and must-complete outcomes of every candidate under each simulator variant.

    Mirrors :func:`must_complete.build_must_complete_day` (same candidate grid,
    same fills, same coverage) once with the frozen simulator and once with
    ``sweep_cap``, and adds the walked-take saving of each. Keys (cells
    ``(n, L, 2)``; ``<s>`` is ``base`` or ``sweep``):

    * ``covered_<s>``, ``adverse_<s>``: Gate A sums at the policy markout
      (value at rebate ``r2`` is ``r2 * covered - adverse``);
    * ``filled_<s>``: shares filled within the life;
    * ``saving_<s>``: must-complete saving at contract fees, touch-priced takes
      (``saving_base`` equals ``build_must_complete_day``'s ``saving_half``);
    * ``saving_walk_<s>``: the same with :func:`walked_takes` (F4);
    * ``rejected``, ``uncovered``; per candidate ``side``, ``offset``,
      ``raw_features``, ``decision_rows`` (replay event index of the decision);
      ``walk`` diagnostic counts; ``_replay``.

    ``shortfall_ticks`` (T68) prices a depth shortfall pessimistically in both
    walked takes; the default 0 keeps T64's pricing. ``routes`` (T76) are other
    venues' replays: the walked takes then use the consolidated book, while the
    post, fills and coverage stay on this venue.
    """
    replay = replay_book(events, config)
    grid = candidate_grid(replay, latencies)
    n, latency_list = grid["n"], grid["latencies"]
    shape = (n, len(latency_list), 2)
    policy_markout = (MARKOUTS_NS[POLICY_MARKOUT_INDEX],)
    ts = replay.timestamp_ns
    rows = grid["decision_rows"]
    side = grid["side"]
    bid0, ask0 = replay.best_bid[rows].astype(np.int64), replay.best_ask[rows].astype(np.int64)
    mid2_0 = bid0 + ask0
    far0 = np.where(side > 0, ask0, bid0)
    price = grid["price"].astype(np.int64)
    close = replay.close_ns if replay.close_ns >= 0 else int(ts[-1])
    query_latency = grid["query"]["latency_ns"].reshape(shape)
    query_bound = grid["query"]["bound"].reshape(shape)
    out = {"schema": SCHEMA, "symbol": symbol, "day": day,
           "latencies_ns": np.asarray(latency_list, dtype=np.int64), "side": side,
           "offset": grid["offset"], "raw_features": grid["raw"].astype(np.int64),
           "decision_rows": rows, "_replay": replay}
    walk = {}
    for label, sweep in (("base", False), ("sweep", True)):
        sim = simulate_orders(replay, **grid["query"], horizons_ns=FILL_HORIZONS_NS,
                              markouts_ns=policy_markout, sweep_cap=sweep)
        status = sim.status.reshape(shape)
        filled = sim.filled[:, ORDER_LIFE_INDEX].reshape(shape)
        deadline = sim.arrival_ns.reshape(shape) + LIFE_NS
        k = np.searchsorted(ts, deadline, side="right") - 1
        k_safe = np.maximum(k, 0)
        far_deadline = np.where(side[:, None, None] > 0, replay.best_ask[k_safe],
                                replay.best_bid[k_safe]).astype(np.int64)
        rejected = status == STATUS_REJECTED
        uncovered = ~rejected & ((status == STATUS_NO_ARRIVAL) | (deadline > close) | (k < 0)
                                 | ~replay.tradable[k_safe])
        if label == "base":
            out["rejected"], out["uncovered"] = rejected, uncovered
        elif not (np.array_equal(rejected, out["rejected"])
                  and np.array_equal(uncovered, out["uncovered"])):
            raise AssertionError("sweep_cap must not change arrival, rejection or coverage")
        far_deadline[uncovered | rejected] = 0
        cell = (side[:, None, None], price[:, None, None], mid2_0[:, None, None],
                far0[:, None, None], far_deadline, filled)
        saving = saving_half(*cell)
        take_now, deadline_take, diagnostics = walked_takes(
            replay, decision_rows=rows[:, None, None], side=side[:, None, None],
            mid2_0=mid2_0[:, None, None], query_latency=query_latency, bound=query_bound,
            unfilled=np.where(rejected | uncovered, 0, ORDER_SHARES - filled),
            deadline_event=k_safe, shortfall_ticks=shortfall_ticks, routes=routes)
        saving_walk = saving_half(*cell, take_now_half=take_now,
                                  deadline_take_half=deadline_take)
        excluded = rejected | uncovered
        saving[excluded] = 0
        saving_walk[excluded] = 0
        out[f"covered_{label}"] = sim.covered[:, ORDER_LIFE_INDEX, 0].reshape(shape)
        out[f"adverse_{label}"] = sim.adverse_half[:, ORDER_LIFE_INDEX, 0].reshape(shape)
        out[f"filled_{label}"] = filled
        out[f"saving_{label}"] = saving
        out[f"saving_walk_{label}"] = saving_walk
        live = ~excluded
        walk[label] = {key: int((value & live).sum()) for key, value in diagnostics.items()
                       if value.dtype == bool}
        walk[label]["take_now_levels_mean"] = float(diagnostics["take_now_levels"][live].mean()) \
            if live.any() else 0.0
        walk[label]["cells"] = int(live.sum())
    out["walk"] = walk
    return out


def protection_sums(data, tree_scores, threshold, *, latencies=LATENCIES_NS):
    """Per policy, protection variant, latency and bound: ``(covered, adverse, orders)`` sums.

    ``data`` is a :func:`build_protection_day` output; the frozen tree's
    triggers are ``first_trigger(data, tree_scores, threshold)``. Variants are
    ``base``, ``sweep`` (F2), ``move_fix`` (F3) and ``sweep_move_fix`` (both);
    keep and cancel do not depend on ``move_fix``, so they are only simulated
    for ``base`` and ``sweep``. Value per order at rebate ``r2`` is
    ``(r2 * covered - adverse) / orders``.
    """
    none = np.full(data["order_decision"].size, -1, dtype=np.int64)
    tree = first_trigger(data, tree_scores, threshold)
    triggers = {"keep_all": none, "tree_int8_cancel": tree, "tree_int8_move": tree}
    out = {}
    for policy in PROTECTION_POLICIES:
        action = "move" if policy.endswith("move") else "cancel"
        variants = (("base", False, False), ("sweep", True, False))
        if action == "move":
            variants += (("move_fix", False, True), ("sweep_move_fix", True, True))
        for variant, sweep, fix in variants:
            cells = np.zeros((len(latencies), 2, 3), dtype=np.int64)
            for li, latency in enumerate(latencies):
                for bound in (0, 1):
                    r = protection_value(data, triggers[policy], latency_ns=latency,
                                         bound=bound, action=action, move_fix=fix,
                                         sweep_cap=sweep)
                    if (CONTRACT_REBATE2 * r["covered"] - r["adverse_half"]) != r["value"]:
                        raise AssertionError("protection value is not linear in the rebate")
                    cells[li, bound] = (r["covered"], r["adverse_half"], r["orders"])
            out[f"{policy}:{variant}"] = cells
    return out


def listing_tapes(directory_rows, symbols):
    """``{symbol: {"market_category": c, "tape": t}}`` from decoded Stock Directory rows.

    ``directory_rows`` are ``(symbol, market category byte)`` pairs (ITCH ``R``
    messages: field ``stock`` and ``aux``). Unknown categories map to tape None.
    """
    found = {}
    for symbol, category in directory_rows:
        if symbol in symbols and symbol not in found:
            letter = chr(int(category))
            found[symbol] = {"market_category": letter,
                             "tape": MARKET_CATEGORY_TAPE.get(letter)}
    return found

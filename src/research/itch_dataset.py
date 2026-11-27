"""Build `itch-v1` examples and latency-grid outcomes for one symbol-day.

Each decision point yields four candidates (BUY/SELL at offset 0/1 ticks).
Every candidate is simulated once per latency-grid cell and race bound (the
nominal latency minus or plus ``RACE_WINDOW_NS``); the
reference cell (``REFERENCE_LATENCY_NS``, pessimistic) supplies training
labels, and the whole grid supplies the latency-to-value curve. Candidate
generation never depends on model output.
"""

from dataclasses import dataclass, replace

import numpy as np

from ..data.l3_book import CANDIDATES, replay_book
from ..replay.itch_queue_sim import STATUS_OK, simulate_orders
from .contract_itch import (
    BOOK_CONFIG,
    FILL_HORIZONS_NS,
    LATENCY_GRID_NS,
    MAKER_REBATE,
    MARKOUTS_NS,
    ORDER_LIFE_INDEX,
    ORDER_SHARES,
    POLICY_MARKOUT_INDEX,
    RACE_WINDOW_NS,
    REFERENCE_BOUND,
    REFERENCE_LATENCY_NS,
)

DATASET_SCHEMA = "itch-v1-examples"


@dataclass(frozen=True)
class OutcomeSpec:
    """The contract constants that set the simulated order and its outcome cells.

    ``ITCH_SPEC`` is itch-v1 and is the default everywhere below.
    """

    order_size: int
    race_window_ns: int
    reference_latency_ns: int
    fill_horizons_ns: tuple
    markouts_ns: tuple
    order_life_index: int
    reference_bound: int


ITCH_SPEC = OutcomeSpec(order_size=ORDER_SHARES, race_window_ns=RACE_WINDOW_NS,
                        reference_latency_ns=REFERENCE_LATENCY_NS,
                        fill_horizons_ns=FILL_HORIZONS_NS, markouts_ns=MARKOUTS_NS,
                        order_life_index=ORDER_LIFE_INDEX, reference_bound=REFERENCE_BOUND)


def candidate_grid(replay, latencies=LATENCY_GRID_NS, spec=ITCH_SPEC):
    """Candidates of one replayed symbol-day and their latency-grid queries.

    Shared by :func:`build_symbol_day` and the secondary studies built from
    events (``must_complete``), so the candidate and feature construction
    exists once. ``query`` holds the :func:`simulate_orders` arguments except
    the horizons and markouts; query rows are candidate-major, then latency,
    then bound (``reshape(n, latencies, 2)``).
    """
    decisions = replay.decision_index
    n_decisions = decisions.size
    n = n_decisions * len(CANDIDATES)
    sides = np.tile([side for side, _ in CANDIDATES], n_decisions).astype(np.int64)
    offsets = np.tile([offset for _, offset in CANDIDATES], n_decisions).astype(np.int64)
    decision_rows = np.repeat(decisions, len(CANDIDATES))
    raw = replay.decision_features.reshape(n, replay.decision_features.shape[-1])
    price = replay.decision_price.reshape(n)
    ahead = raw[:, 8]
    latency_list = tuple(int(value) for value in latencies)
    if spec.reference_latency_ns not in latency_list:
        latency_list = tuple(sorted(latency_list + (spec.reference_latency_ns,)))
    cells = len(latency_list) * 2
    # Optimistic: arrive the race window early (clamped to just after the
    # decision event) and ahead of same-timestamp events; pessimistic: arrive
    # the race window late and behind them.
    window = spec.race_window_ns
    nominal = np.repeat(np.asarray(latency_list, dtype=np.int64), 2)
    shifted = nominal + np.tile(np.asarray([-window, window]), len(latency_list))
    query_latency = np.tile(np.maximum(shifted, 0), n)
    query_bound = np.tile(np.asarray([0, 1], dtype=np.int64), n * len(latency_list))
    repeat = lambda values: np.repeat(values, cells)  # noqa: E731
    query = {"decision": repeat(decision_rows), "side": repeat(sides), "price": repeat(price),
             "size": np.full(n * cells, spec.order_size), "ahead": repeat(ahead),
             "latency_ns": query_latency, "bound": query_bound}
    return {"n": n, "latencies": latency_list, "side": sides, "offset": offsets,
            "decision_rows": decision_rows, "raw": raw, "price": price, "ahead": ahead,
            "query": query}


def select_decisions(replay, keep):
    """The replay with only the decision rows where ``keep`` is true (events unchanged)."""
    keep = np.asarray(keep, dtype=bool)
    if keep.shape != replay.decision_index.shape:
        raise ValueError("decision mask must have one entry per replay decision")
    return replace(replay, decision_index=replay.decision_index[keep],
                   decision_features=replay.decision_features[keep],
                   decision_price=replay.decision_price[keep])


GRID_CANDIDATE_KEYS = ("side", "offset", "decision_rows", "raw", "price", "ahead")


def _select_candidates(grid, keep):
    """Restrict a :func:`candidate_grid` to the candidate rows where ``keep`` is true."""
    rows = np.flatnonzero(keep)
    cells = grid["query"]["decision"].size // max(1, grid["n"])
    query_rows = (rows[:, None] * cells + np.arange(cells)).reshape(-1)
    out = {key: value[rows] if key in GRID_CANDIDATE_KEYS else value
           for key, value in grid.items() if key != "query"}
    out["n"] = int(rows.size)
    out["query"] = {key: value[query_rows] for key, value in grid["query"].items()}
    return out


def build_symbol_day(events, *, symbol, day, config=BOOK_CONFIG,
                     latencies=LATENCY_GRID_NS, decision_mask=None, schema=DATASET_SCHEMA,
                     spec=ITCH_SPEC):
    """Return plain arrays for one symbol-day.

    ``decision_mask`` (default ``None``: every replay decision, the `itch-v1`
    dataset) selects a subset of ``replay.decision_index``: a boolean array of
    shape ``(decisions,)`` (all four candidates of the selected decisions) or
    ``(decisions, 4)`` (only the selected candidates; decisions with none are
    dropped), or a callable that takes the replay and returns one. With a mask,
    ``state_sha256`` hashes the replay restricted to the selected decisions.

    Keys:

    * ``raw_features`` ``(n, 20)`` int64, side-normalized to each candidate;
    * ``side``, ``offset``, ``price``, ``decision_ns`` per example;
    * ``status``/``filled``: ``(n, latencies, 2 bounds)`` and
      ``(n, latencies, 2, horizons)``;
    * ``adverse_half``/``covered``: ``(n, latencies, 2, markouts)`` for fills
      within the order life;
    * ``ref_*``: the reference cell's per-horizon fill and markout arrays.
    """
    replay = replay_book(events, config)
    candidate_keep = None
    if decision_mask is not None:
        mask = np.asarray(decision_mask(replay) if callable(decision_mask) else decision_mask,
                          dtype=bool)
        if mask.ndim == 2:
            if mask.shape[1] != len(CANDIDATES):
                raise ValueError("a candidate mask needs one column per candidate")
            rows = mask.any(axis=1)
            candidate_keep = mask[rows].reshape(-1)
            mask = rows
        replay = select_decisions(replay, mask)
    grid = candidate_grid(replay, latencies, spec)
    if candidate_keep is not None:
        grid = _select_candidates(grid, candidate_keep)
    n, latency_list, raw, price, ahead = (grid["n"], grid["latencies"], grid["raw"],
                                          grid["price"], grid["ahead"])
    out = simulate_orders(replay, **grid["query"], horizons_ns=spec.fill_horizons_ns,
                          markouts_ns=spec.markouts_ns)
    sides, offsets, decision_rows = grid["side"], grid["offset"], grid["decision_rows"]
    shape = (n, len(latency_list), 2)
    filled = out.filled.reshape(shape + (len(spec.fill_horizons_ns),))
    adverse = out.adverse_half.reshape(shape + out.adverse_half.shape[1:])
    covered = out.covered.reshape(shape + out.covered.shape[1:])
    reference = latency_list.index(spec.reference_latency_ns)
    life = spec.order_life_index
    bound = spec.reference_bound
    return {
        "schema": schema,
        "symbol": symbol,
        "day": day,
        "latencies_ns": np.asarray(latency_list, dtype=np.int64),
        "raw_features": raw.astype(np.int64),
        "side": sides,
        "offset": offsets,
        "price": price.astype(np.int64),
        "decision_ns": replay.timestamp_ns[decision_rows],
        "ahead_at_decision": ahead.astype(np.int64),
        "status": out.status.reshape(shape),
        "ahead_at_arrival": out.ahead_at_arrival.reshape(shape),
        "filled": filled,
        "adverse_half": adverse[:, :, :, life, :],
        "covered": covered[:, :, :, life, :],
        "ref_filled": filled[:, reference, bound, :],
        "ref_adverse_half": adverse[:, reference, bound],
        "ref_covered": covered[:, reference, bound],
        "ref_status": out.status.reshape(shape)[:, reference, bound],
        "anomalies": np.asarray([replay.anomalies[name] for name in replay.anomalies],
                                dtype=np.int64),
        "state_sha256": replay.state_hash(),
    }


def training_labels(dataset):
    """Fill and conditional-markout labels at the reference cell.

    Returns ``(filled, fill_observed, markout_per_share, markout_observed)``.
    A fill label is observed when the order rested (not rejected and arrived);
    the markout is the share-weighted adverse move in half price units per
    share at the policy markout, observed only for covered fills.
    """
    status = dataset["ref_status"]
    filled_shares = dataset["ref_filled"][:, ORDER_LIFE_INDEX]
    observed = status == STATUS_OK
    covered = dataset["ref_covered"][:, ORDER_LIFE_INDEX, POLICY_MARKOUT_INDEX] \
        if dataset["ref_covered"].ndim == 3 else dataset["ref_covered"][:, POLICY_MARKOUT_INDEX]
    adverse = dataset["ref_adverse_half"][:, ORDER_LIFE_INDEX, POLICY_MARKOUT_INDEX] \
        if dataset["ref_adverse_half"].ndim == 3 \
        else dataset["ref_adverse_half"][:, POLICY_MARKOUT_INDEX]
    markout_observed = observed & (covered > 0)
    markout = np.zeros(filled_shares.shape, dtype=np.float64)
    markout[markout_observed] = adverse[markout_observed] / covered[markout_observed]
    return filled_shares > 0, observed, markout, markout_observed


def realized_value_half(dataset, latency_index, bound):
    """Value of posting each candidate in one grid cell, in half-unit shares.

    ``sum over covered fills of shares * (2 * rebate - adverse)``; rejected,
    unarrived, and unfilled orders are worth zero. Divide by two for price(4)
    units and by 10_000 for dollars. Outcome arrays stored as int32 (the
    ``itch-v1-event`` narrowing) are widened to int64 first.
    """
    adverse = dataset["adverse_half"][:, latency_index, bound, POLICY_MARKOUT_INDEX]
    covered = dataset["covered"][:, latency_index, bound, POLICY_MARKOUT_INDEX]
    adverse, covered = adverse.astype(np.int64, copy=False), covered.astype(np.int64, copy=False)
    return 2 * MAKER_REBATE * covered - adverse

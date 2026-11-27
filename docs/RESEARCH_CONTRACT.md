# Research contract `itch-v1`

This is the contract for the Nasdaq ITCH study: the definitions of the book,
the decisions, the simulated fills, the labels, the features, the splits and
the metrics that were fixed before the test day was read, and the rules every
result follows.

The executable source of truth is `src/research/contract_itch.py` (constants,
quantizer, contract hash), with the book and features in
`src/data/l3_book.py` and the queue simulation in
`src/replay/itch_queue_sim.py`. Every dataset manifest and the training report
embed `contract()` and its SHA-256.

## Units and clocks

- **Time:** ITCH nanoseconds since midnight, as integers. One clock per
  sample day: the exchange timestamp. ITCH has no receive time, so feed and
  order delay are modeled together as the decision latency.
- **Price:** ITCH `price(4)` integers (1 unit = $0.0001); tick 100 ($0.01).
- **Size:** shares. Each hypothetical order is one round lot (100 shares).

## Book

- Each symbol's book starts empty and is built from A/F, E/C, X, D, and U
  (U loses priority). Hidden executions (P) and crosses (Q) never change the
  displayed book.
- **Tradable:** after system event Q and before M, the symbol's trading
  state is T, and the book is two-sided and not crossed.

## Decisions and candidates

- **Sampling:** at most one decision per second per symbol. A decision is
  taken at the first event that changes the touch (price or size, either
  side). It requires a tradable book, a spread of 1 to 20 ticks, and a time
  at least 5 minutes after the open and at most 5 minutes before the close.
  The rule never looks at model output.
- **Candidates per decision:** BUY and SELL, each at offset 0 (join the
  touch) or offset 1 (one tick behind it).

## Exact-queue outcomes

A candidate decided after event `d` arrives `L` later. It joins the back of
the displayed FIFO at its price; the queue ahead is the displayed size at
that price after `d`, moved by every add and removal before arrival.

After arrival:
- removals of orders ahead shrink the queue;
- executions of orders behind us fill us first;
- an execution through our price fills us completely;
- an opposite add that crosses our price fills us.

The order is rejected if it would cross at arrival (post-only) and cancelled
after 1 s. It never changes other participants' behavior; that is a stated
limitation.

**Race bounds.** Public ITCH shows race winners but not losers, so replay
cannot order our arrival against nearby events. We treat events within
30 µs as unordered; this window is our own conservative choice, motivated by
Noble et al. (arXiv 2603.24137), who find a ~29 µs inter-event mode on
Databento MBP-10 data and interpret it as the exchange round trip. For each
nominal latency `L`:
- the **optimistic** bound arrives at `max(L - 30 µs, just after d)`, ahead
  of same-timestamp events;
- the **pessimistic** bound arrives at `L + 30 µs`, behind them.

## Labels and value

- **Fill:** shares filled within 1, 10, 100 ms, and 1 s of arrival. The
  training label is "any fill within the 1 s order life" at the reference
  cell (1 µs latency, pessimistic bound).
- **Adverse markout:** for each fill, `2 * price - (bid + ask)` for a buy
  (sign flipped for a sell), measured at fill time plus 1 ms, 100 ms, and
  1 s. Units are half price(4) units per share, so the midpoint stays an
  integer. Positive values are adverse. It is defined only when the book is
  tradable at the mark time. The policy markout is 100 ms.
- **Realized value of posting:** the sum over covered fills of
  `shares * (2 * maker_rebate - adverse_markout_100ms)`. Rejected, unarrived,
  and unfilled orders are worth zero, and so is not posting.
- **Economics:** maker rebate $0.0020 and taker fee $0.0030 per share.
  Checked on 2026-10-12 against the Nasdaq "Price List - Trading" captured
  2025-12-10, inside the sample week (sources in
  [DATA.md](DATA.md#fees-and-timestamps-as-documented-by-nasdaq)). The
  $0.0030 taker fee is confirmed: it is the remove fee for shares at or above
  $1.00. The $0.0020 rebate is the "Greater than 0.10% added" volume tier,
  not the default. The default is $0.0013 per share in Tape C and $0.0018 in
  Tapes A and B, and the displayed-add tiers go up to $0.00305. The
  `fees_status` string in `contract_itch.py` stays unchanged, which keeps the
  `itch-v1` hash.

## Features (20, side-normalized, raw integers)

`near` is the candidate's side and `far` the opposite side. The features are,
in order:

| # | Feature |
|---|---|
| 1 | spread in ticks |
| 2–3 | near and far touch shares |
| 4–5 | near and far touch order counts |
| 6–7 | near and far second-level shares |
| 8 | touch imbalance (near minus far shares) |
| 9 | queue ahead at the candidate price |
| 10 | offset in ticks |
| 11–13 | near touch add, cancel, and execution flow |
| 14–16 | far touch add, cancel, and execution flow |
| 17 | sign of the last execution (+1 near, -1 far, 0 none) |
| 18 | bit length of the time since the last execution |
| 19–20 | bit length of the time since each touch price last changed |

The six flows decay by halving every 2^23 ns (about 8.4 ms). Every feature
updates in O(1) per message and is computed bit-exactly by
`rtl/itch_book.sv`.

**INT8 boundary:** `q = sat_int8(round_ties_away(x / 2**shift))`, with one
shift per feature. Each shift is the smallest that keeps the training-day
99.5th percentile of `|x|` within 127.

## Splits (`manifests/itch-split-v1.json`)

- **Universe:** 16 symbols chosen from the 2025-12-08 scan only, recorded in
  `manifests/itch-universe-v1.json`.
- **Held-out symbols:** FULC, RGTI, SOXL, and WVE (every fourth symbol in
  alphabetical order) are never used for fitting, shifts, or thresholds.
- **Days:** train 2025-12-08 to 12-10, validation 12-11, test 12-12.
- **Sealed test:** the test day is read only after every model, export, and
  threshold has been fixed.

## Metrics

- **Prediction:** fill Brier score against climatology; conditional markout
  MAE against the median.
- **Policy:** `post iff fill_q * (rebate_q - markout_q) > threshold` on the
  INT8 head outputs. The threshold maximizes validation value.
- **Ranking:** the value of posting each model's top 1, 5, 10, 25, and 50%
  by score, against the same fraction posted at random. This separates
  ranking skill from abstention.
- **Curve:** value per candidate at each latency grid point (100 ns, 1 µs,
  10 µs, 30 µs, 100 µs, 1 ms, 10 ms), at both race bounds, with 95%
  intervals across symbol-days. Implementations are placed on it by their
  decision-compute latency (`src/commands/itch_curve.py`).
- **Gate A:** the first test of the study, under this name in the results
  and the code: does a posting policy chosen by a model beat always posting
  under the pessimistic race bound, and does its value decay with latency?

## Secondary analyses

These reuse the `itch-v1` candidates, exact-queue fills, latency grid, race
bounds and frozen models, and are built from events or from the stored
outcomes. They do **not** change the labels, the dataset files, the features,
or the contract hash.

- **Must-complete parent framing** (`src/research/must_complete.py`): a
  parent order must be done, so each candidate is either taken now at the far
  touch (half-spread plus taker fee) or posted for its 1 s life with the
  unfilled rest taken at the far touch at the deadline. Filled shares earn the
  half-spread to the decision midpoint plus the rebate; unfilled shares pay the
  far touch at the deadline plus the fee. The saving of posting is take-now
  cost minus post-then-take cost, in half price(4) units times shares. A
  rejected (would-cross) candidate takes, saving 0; an order whose deadline is
  past the close or whose book is untradable at the deadline is uncovered,
  excluded from the per-candidate means, and counted. Adverse selection
  enters as the price drift on unfilled shares rather than as a markout.
- **Must-complete saving model** (T62, `src/research/must_complete_saving.py`):
  a gradient-boosted regressor fitted on the saving at the reference cell
  (1 µs, pessimistic) of covered candidates on the train days, seen symbols
  only, with the frozen `itch-v1` feature shifts, plus a single-head INT8 tree
  student distilled from it. Thresholds are chosen on the validation day; the
  sealed day is read only by `report-saving`. It is a research model next to
  the contract: no new label, dataset field or bundle.

## Rules every result follows

These rules apply to every analysis in the repository, the secondary ones
included.

- Use integer timestamps (ns), prices (ITCH price(4)) and shares until an
  explicit model scale.
- Rebuild each book from an empty start-of-day state and reset feature
  history every day.
- Fit normalization on training data only.
- Generate candidates independently of model output. Keep censored, unfilled
  and filled labels distinct; markout exists only for filled candidates.
- Hidden (non-displayed) executions are never counted as fills of a
  hypothetical displayed order.
- Every latency cell reports optimistic and pessimistic race bounds. A claim
  holds only if it survives the pessimistic bound.
- Use the same candidates, fees/rebates and latency settings for every policy
  comparison.
- Reserve the test day(s) and symbols before fitting or threshold tuning.
- One numerical contract: every implementation reproduces the same golden
  vectors bit-exactly ([DEPLOYMENT_BUNDLE.md](DEPLOYMENT_BUNDLE.md)).
- Measured hardware latency comes from on-chip counters. Vivado reports and
  cycle counts are not latency measurements.
- Make no economic claim until fees, completion, adverse markout and latency
  are measured end to end on held-out data.
- Replay cannot order our arrival against events inside the ±30 µs race
  window ("Race bounds" above), so no result depends on differences inside
  it.

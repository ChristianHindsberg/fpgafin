# Pre-registrations

Each file here was written and committed before its data was read. It states a question, a
decision rule and predictions; the result was added to the same file afterwards, together with
any deviation from the plan and any later correction, so the rule could not be fitted to the
result.

How to read a verdict: "confirmed" and "refuted" mean the card's own rule, as written beforehand,
was met. "Not confirmed" (also "inconclusive" or "partly supported") means neither was met; the
card names the condition that failed. A verdict covers only the days, symbols and pricing scenario
the card names, and results labelled descriptive or exploratory are not part of it. A later card
can correct or supersede an earlier one (T74 corrects numbers in T72; T76 supersedes the reading
of T73); the earlier card keeps its original text and a note pointing to the later one.

This trimmed repository keeps the cards of the saving-model chain that its code reproduces. Four
cards of side studies were removed with their code: T63 (capacity against information, stream
features), T67 (a directional taker; refuted, it lost after spread and fees), T68 (trivial-rule
baselines and stream features for the saving model; its shortfall-pricing scenario `short_k0.5` is
kept and described in [RESULTS_ITCH.md](../RESULTS_ITCH.md)) and T73 (single-venue BX and PSX,
superseded by T76). Kept cards still name them in their text.

The verdicts below are copied from each card; the card has the numbers, intervals and caveats.

| ID | Title | Verdict (from the card) |
|---|---|---|
| [T62](T62-must-complete-saving-model.md) | Must-complete saving model, a post-vs-take rule trained on the saving label | H1 confirmed (provisional). |
| [T64](T64-simulator-fidelity-and-fee-regimes.md) | Simulator fidelity and fee regimes, audit fixes F1-F5 as named options | P1 partly refuted, P2 refuted, P3 refuted; F4 is the largest simulator effect. |
| [T65](T65-saving-model-fidelity.md) | Does the saving model survive simulator fidelity, fee regimes and a second sealed day? | Partly supported. |
| [T66](T66-saving-model-out-of-time.md) | Does the frozen T65 saving model beat always-post out of time? | Confirmed. |
| [T69](T69-saving-tree-rtl.md) | The frozen T65 saving tree as an RTL research core, bit-exact and built out of context | All 2,955 golden vectors exact in iverilog and C++; 20 ns met, 10 ns fails by 1.0 ns. |
| [T70](T70-saving-model-fresh-days.md) | Confirmatory test of the frozen saving model on fresh days | Primary: confirmed. |
| [T71](T71-saving-tree-on-the-board.md) | Measure the saving tree's decision path on the board | P1 holds, P2 holds; P3 as stated is refuted for posts, the sub-prediction holds (`provisional-smoke-hardware`). |
| [T72](T72-saving-model-last-fresh-days.md) | The frozen saving model on the last three fresh days, and a pooled seven-day test | Both pre-registered tests are confirmed. |
| [T74](T74-shortfall-pricing-bug-rerun.md) | Rerun the shortfall-priced saving results after the depth-walk bug fix | T68 verdict (b): "not confirmed" before, now confirmed; T72's verdicts stay confirmed. |
| [T75](T75-saving-model-era-transfer.md) | Is the saving result the method or the fit? Train on 2019-2021, test on 2025-2026 | Confirmed. |
| [T76](T76-saving-model-routed-takes.md) | Does the saving result survive routed takes across Nasdaq, BX and PSX? | (a) Nasdaq confirmed, (b) PSX not confirmed, (c) BX refuted. |
| [T77](T77-saving-model-iex-routing.md) | Does the 2025 saving result survive takes routed to IEX behind its speed bump? | Confirmed. |
| [T78](T78-saving-model-iex-routing-2026.md) | Does the saving gain survive IEX-routed takes on the 2026 days? | (a) confirmed, (b) confirmed. |
| [T79](T79-saving-model-iex-routing-11-28.md) | Do IEX-routed takes keep the saving gain on 2025-11-28, and over five days? | (a) 2025-11-28 not confirmed, (b) five-day pool confirmed. |

In the front matter, `depends:` lists the earlier work a card builds on.

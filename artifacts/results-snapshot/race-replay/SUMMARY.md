# Probabilistic race replay (research result on public sample data, not a policy)

Lab machine, sealed test day 2025-12-12 (12 seen, 4 held-out symbol-days). CSVs sit next to `report.json`; `run_info.json` has the commands.

## Method
- **Population** (`p_win.csv`): excess reaction density after a sweep (80 symbol-days, jitter placebo, cut at 200 us where placebos disagree). `upper_conditional`: given a triggered response; `upper`: per trigger, only triggered excess competes; `lower`: also all background responses within 200 us assumed instant. Bootstrap over symbol-days. These are **estimates, not strict bounds**: negative density bins (placebo noise) are clipped to zero, which biases the excess mass up and `upper` down. The synthetic gate measures it: estimated mass 0.334 vs true 0.3 and 0.518 vs 0.5 (max `upper` error 0.034 / 0.018). `p_win.csv` also carries `excess_mass_unclipped`, `upper_unclipped` and `upper_conditional_unclipped` (negative bins kept; synthetic mass 0.307 / 0.494, max `upper` error 0.007 / 0.006, no bands). On the real pooled data the two agree to 0.0011 or less in `upper` over every race, scope and latency, so the clipping bias is negligible there; it is largest in the sparse per-symbol scopes.
- **Population layer scope.** The P(win) population curves pool all 80 symbol-days, including the sealed test day. Nothing is tuned on them (no parameter is fitted to the test-day value curves), and the dispersion kernel for the replay excludes the test day.
- **Replay** (`value_curve.csv`): INT8 tree cancel (oracle as reference) with post and cancel latency L. Modes: `env_*` old +-30 us bracket (outer envelope); `exact_*` point replay; `disp_0.5/1.0` latency L*Z^s, Z = same-side reaction lag over its median (non-test days, per symbol else pooled).

## Identification
- Identified: with no market impact the observed stream fixes each outcome once our arrival is fixed: a win at exact L is "first fill later than trigger + L". `contested_share` counts races within 30 us.
- Not identified: our own latency spread and invisible losing messages. The dispersion modes assume our relative spread equals the market's (s=1) or its square root; the data give the shape, not the amount.
- MSL = the last grid latency before the curve first leaves a band of p around its L->0 value (scan from the left, log-linear interpolation to the first crossing; faster gains less than p), on benefit over keep and literally on value. It is not the largest L inside the band: a curve that re-enters the band after the first crossing is not counted, which matters for noisy bootstrap curves (their MSL band can be shifted down).

## Validation gate: PASSED (`validation.csv`)
- Injected gamma competitor (2 scenarios) recovered: max error 0.034 / 0.018 (`upper`), 0.09 / 0.04 (conditional); thin margin to tolerances 0.04 / 0.10.
- Replay known answer: races and wins equal the independent gap count (186, 174).
- Placebo: real sweeps carry 0.30 excess at 20-50 us, placebo sweeps 0.005. Shuffled cancel requests (independent of fills) give a flat benefit over 1-30 us (<1%) and the gate requires the real tree benefit to drop more over 1-30 us than the placebo (seen 29.6 vs -0.6, held-out 35.3 vs 0.4; both splits pass). A first placebo shuffling among monitoring rows failed and was replaced (those rows all precede the fill).

## Main numbers
P(win | L), pooled, `upper_conditional` [95% band]:

| L | same-side cancel | other-side cancel | follow-on sweep |
|---|---|---|---|
| 1 us | 0.993 | 0.992 | 1.000 |
| 10 us | 0.921 [0.911, 0.928] | 0.952 | 0.969 |
| 30 us | 0.689 [0.663, 0.707] | 0.847 | 0.706 |
| 100 us | 0.113 | 0.143 | 0.208 |

The `upper` at 30 us is 0.82, 0.92, 0.98; `lower` 0.79, 0.88, 0.97. Held-out agrees within bands. Conditional curves hit 0 at 200 us by the cap.

Benefit of the tree cancel over keep (half price(4) x shares per order, seen): 1134 at L=0, 1133 at 1 us, 1130 at 10 us, 1107 at 30 us, 1080 at 100 us, 994 at 500 us, 945 at 1 ms (`disp_1.0`). Held-out: 1258, 1257, 1247, 1224, 1188, 1076, 1014. Envelope at 30 us: 1090 (pess) to 1132 (opt) seen. Diagnostic (not a gate; `disp_*` use the pessimistic tie bound only): the tree `disp_*` benefit lies between `env_pess` and `env_opt` (1% slack) at all 24 mode-latency points for seen and at 23 of 24 for held-out.

MSL on benefit (disp_1.0, seen / held-out): 5%: 107 us [66, 192] / 80 us [33, 275]; 1%: 13 us [9, 26] / 11 us [7, 26]. Exact point replay: 121 us and 22 us (seen). The oracle (cancels at the last event before each fill): 5% at 2.0 us [1.5, 2.5], 1% below 1 us; its win rate falls from 0.96 at 1 us to 0.61 at 30 us. The literal value-based MSL is about 1 us because the policy's value (about -35) is small against its benefit; it is not informative.

Paired tests (tree, exact_pess, value(La) - value(Lb), seen n=12): 1 vs 10 us +6.1 (p_sign 0.002), 10 vs 50 us +16.7 (0.031), 50 vs 200 us +12.9 (0.018), 200 us vs 1 ms +55 (0.001). Held-out (n=4): the sign-flip p cannot go below 0.125, so only the bootstrap CIs and signs are informative.

**Multiplicity.** `paired_tests.csv` has 48 rows (24 per split: 2 policies x 2 modes x 6 latency pairs) and the p-values are unadjusted. The four rows quoted are 4 of the 6 tree `exact_pess` seen rows. Holm over those six (sign-flip p) keeps 1 vs 10 us (0.0098), 200 us vs 1 ms (0.0059) and 1 us vs 1 ms (0.012) below 0.05, but not 10 vs 50 us (0.0625) or 50 vs 200 us (0.053); over all 24 seen rows 16 of the 18 nominal p < 0.05 survive. Read the middle two as suggestive.

## Limitations
- One test day, 16 symbols; the held-out set is 4.
- The tree policy cancels long before fills, so its gap to the fill is rarely inside 30 us; its latency sensitivity starts near 10-100 us. Policy value reflects an early-cancel strategy, not a race win.
- L is exchange-to-exchange; the on-chip 0.44-0.54 us is computation only and not comparable with these lags or with competitors.
- No claim of a race win or a market policy.

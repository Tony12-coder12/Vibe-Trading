# Forward test plan (written Dec 1, 2026, before any forward data)

The paper account started from cash at the Nov 30, 2026 close; its first orders filled at the Dec 1 open. Everything below is scored only on data from Dec 1, 2026 onward. No rule here may change after the first monthly review; any change is a new, counted version.

## What is tracked

| Name | What it is | How |
|---|---|---|
| F3 paper | The real paper account (Alpaca, $10,000 start) | `research/r4/paper/equity.csv`, written after each daily run |
| F3 simulated | The same rules run through the backtest engine over the same days, starting from cash at the Nov 30 close | Recomputed at each review |
| F3-NT (shadow) | F3 without the ETF trend sleeve (core, rotation, crypto trend; 15% vol). History hinted it might do better, but that hint came from data already seen, so it's only judged forward. No orders. | Simulated at each review |
| SPY | Buy and hold from the Dec 1 open | Simulated at each review |

F3-NT is version 247 in the running count (238 before Round 4, 8 in Round 4, plus this one).

## Monthly review (first calendar day of each month)

1. **Tracking:** F3 paper's return since Nov 30 minus F3 simulated's return over the same days.
   - **Flag** if the gap is wider than 1 point per quarter elapsed (prorated by days, never less than 0.5 point). A flag means checking the setup (orders, fills, prices), not changing the strategy.
   - The simulation charges T-bill + 1.3% on borrowed money; the paper account's margin may charge little or nothing. The report shows the simulation's borrowing cost next to the gap.
2. **Kill switch:** the daily run already stops trading at -25.9% from the account's high. The review repeats that check.
3. **Scoreboard:** return and worst drop since Dec 1, 2026 for F3 paper, F3 simulated, F3-NT and SPY.

## Decisions

- **3 months (early March 2027):** setup check only. Is the tracking gap within tolerance? No strategy decisions.
- **12 months (early December 2027):** score F3 against the main goal on forward data alone: growth at least SPY's minus 1 point, and a worst drop no deeper than half of SPY's over the same months. One year can't prove an edge; it can catch a broken one.
- **F3-NT replaces F3 only if, at 12 months,** it is ahead of F3 by at least 1 point AND its worst drop is no deeper than F3's. Otherwise F3 stays.
- **Real money** is Anthony's decision after the 12-month review, starting small, with the same kill switch.

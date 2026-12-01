# Round 3 pre-registration: run the bot like a small quant fund

Written Oct 7, 2026, before any Round 3 backtest on the bot's data. The session that wrote these rules had no access to the laptop's price data, so no rule below was chosen after seeing a Round 3 result on it. Nothing here may be changed after the first run; any change is a new, counted version.

## 1. Why a different design

Rounds 1 and 2 tested one strategy at a time, and each had to beat SPY on its own. A quant fund works differently:

1. It runs several return streams ("sleeves") that make money for different reasons.
2. It gives each sleeve the same risk budget, so no single sleeve dominates.
3. It scales the whole book to a fixed volatility target: more exposure when markets are calm, less when they are wild.
4. It nets all sleeves into one set of orders, so trades between sleeves cancel instead of paying costs twice.
5. It judges the combined book, not each sleeve. A sleeve earns its place by improving the book, not by beating SPY alone.

The arithmetic behind it: N sleeves with Sharpe S and average pairwise correlation p combine to a Sharpe of about S x sqrt(N / (1 + (N - 1) p)). Four sleeves of Sharpe 0.5 at p = 0.2 give about 0.79. The volatility target then turns that Sharpe into return at the risk level chosen.

What +5 needs. Growth rate is about mean - vol^2/2, so Sharpe = (growth + vol^2/2 - T-bill) / vol. SPY grew about 11% a year from 2006 at about 19.5% vol (Sharpe about 0.58). Growing at SPY + 5 = 16% a year needs a Sharpe of about 1.04 at 15% vol, or about 0.83 at 20% vol. So the fund needs roughly 1.5 to 1.8 times SPY's Sharpe, after costs and margin interest.

Expectation written down before any result: fund Sharpe 0.7 to 0.95; at 15% vol, 0 to +4 pts/yr over SPY on the full window, worst drop -20% to -30%; behind SPY from 2010 to 2024. If that's what comes out, the design worked as expected but the +5 goal still isn't met.

## 2. Data

- Daily prices from Yahoo, adjusted for splits and dividends (open, high, low, close), the same source as Rounds 1 and 2. Opens and highs/lows are adjusted by the same factor as the close.
- T-bill rate: Yahoo ^IRX (13-week yield). If it's missing, BIL's daily total return is used; failing that, 0%.
- Evaluation window: Jan 3, 2006 to the last date in the data (expected Sep 30, 2026). Earlier data (from Jan 2003) is used only to warm up signals.
- An asset can be traded once it has 253 days of history. Before that its weight is 0.

## 3. Universes

| Use | Tickers |
|---|---|
| Benchmark | SPY (buy and hold, adjusted, no costs) |
| S1 core equity | SPY |
| S2 trend (12) | SPY, IWM, EFA, EEM, VNQ, TLT, IEF, TIP, LQD, GLD, DBC, UUP |
| S3 rotation (the bot's 8) | SPY, QQQ, IWM, EFA, EEM, TLT, IEF, GLD |
| S4 dip buying (13) | SPY, QQQ, IWM, DIA, MDY, EFA, EEM, XLK, XLF, XLE, XLV, XLI, XLY |
| S5 stock momentum (optional) | Each month, the 500 stocks with the highest 63-day average dollar volume and price above $5, from the bot's Alpaca stock panel |

S4's list may differ from the bot's swing list, which this session couldn't see.

## 4. Sleeves

Every parameter comes from the cited paper or the bot's existing rules. None was tuned.

**S1 Core equity, volatility-managed** (Moreira and Muir 2017, *Journal of Finance*; Harvey et al. 2018, "The Impact of Volatility Targeting"). Holds SPY with raw weight 1 / vol, where vol is the annualized standard deviation of SPY's last 21 daily returns, floored at 8%. Updated daily.

**S2 Cross-asset trend** (Moskowitz, Ooi and Pedersen 2012, *Journal of Financial Economics*; Hurst, Ooi and Pedersen 2017, "A Century of Evidence on Trend-Following Investing"). For each asset: signal = average of sign(21-day return), sign(63-day return), sign(252-day return). Long-flat (primary): negative signals become 0. Long-short (variant V4): signals kept as they are. Raw weight = signal / (63-day vol, floored at 2%) / N, where N is the number of tradable assets that day. Rebalanced on the last trading day of each month.

**S3 Rotation** (the bot's v1.1 long-mode rule; Faber 2007; Antonacci 2014). On the last trading day of each month: rank the 8 by the average of their 63-, 126- and 252-day returns and take the top 3 at 1/3 each. Any of the 3 that closes below its 200-day average holds cash instead.

**S4 Dip buying** (Connors and Alvarez 2009, *Short Term Trading Strategies That Work*). Daily. Entry: close above the 200-day average and 2-day RSI (Wilder smoothing) below 10. Exit at the first of: close above the 5-day average; 10 trading days held; close below the signal day's close - 3 x ATR(14) on the signal day. ATR uses highs and lows where available, otherwise the absolute close-to-close change. Up to 5 positions at 1/5 of the sleeve each; if more than 5 assets qualify, the lowest RSI wins.

**S5 Stock momentum, volatility-managed** (Jegadeesh and Titman 1993; Barroso and Santa-Clara 2015, "Momentum Has Its Moments"). Optional; it runs only if the stock panel is supplied. On the last trading day of each month, hold the 20 stocks with the best return from 252 to 21 trading days ago, equal weight, from the S5 universe.

## 5. Portfolio layer (the "PM")

1. **Sleeve returns.** Each sleeve's daily return is computed from its raw weights held close to close, before costs. These returns are used only to size the sleeves.
2. **Equal risk budget.** On the last trading day of each month, each sleeve gets scale 1 / (annualized vol of its last 252 daily returns on days it held positions, floored at 2%). A sleeve needs 63 such days to get any allocation. Counting only active days stops a part-time sleeve (dip buying) from looking riskless after a quiet stretch. Scales are held until the next month end.
3. **Combine.** Book = sum over sleeves of scale x raw weights.
4. **Volatility target.** Each day the book is multiplied so its expected vol is the target: target / sqrt(252 x w' C w), where C is the covariance of the last 63 daily asset returns.
5. **Risk limits.** No asset may exceed 100% of capital long or short. Gross exposure (longs plus shorts) may not exceed the cap (2.0 primary). If a limit binds, the whole book is scaled down. Limits beat the target.
6. **No-trade band.** An asset is traded only when its target differs from its current holding by more than 2% of capital and by more than 10% of its own target (amendment A1). Exits to zero always trade. Holdings drift with prices between trades.

## 6. Fills, costs, financing

- Orders are worked out after each close and filled at the next day's open, the bot's long-mode rule. Where opens are missing, the next close is used and the report says so.
- Capital arrives at the first trading day's open; interest starts accruing after that day (amendment A2).
- Costs are 5 basis points (0.05%) of each trade's value, per side.
- Uninvested cash earns the T-bill rate minus 0.10% a year.
- Longs above 100% of capital are financed with margin at the T-bill rate plus 2.5% a year.
- Shorts (V4 only): the proceeds earn nothing, and a 0.5% a year borrow fee is charged.
- The live drawdown kill switch (pause if the fund falls more than its backtest's worst drop) is a live rule, not part of the backtest.

## 7. Versions (all counted)

| ID | Description |
|---|---|
| V1 (primary) | S1 to S4, trend long-flat, 15% vol target, gross cap 2.0 |
| V2 | V1 at a 10% vol target |
| V3 | V1 at a 20% vol target |
| V4 | V1 with S2 long-short |
| V5 | V1 with gross cap 1.0 (no leverage, cash account) |
| V6 | V1 plus S5 (only if the stock panel exists) |
| D1 to D4 | Each of S1 to S4 alone, through the same portfolio layer at 15% |
| D5 to D8 | V1 with one sleeve left out (S1, S2, S3, S4 in turn) |

That makes 14 Round 3 versions (13 without the stock panel). Running total: 225 + 14 = 239. V2 and V3 are the same rules at a different risk level; they're a risk dial, not a search for a better result.

## 8. Pass criteria for the +5 goal (V1)

| # | Test |
|---|---|
| P1 | Full window: yearly growth - SPY's >= +5.0 pts |
| P2 | Full window: worst drop smaller than SPY's |
| P3 | Jan 2010 to Dec 2024 (the stretch that broke Round 2): growth gap >= +5.0 pts and worst drop smaller than SPY's |
| P4 | Ahead of SPY in at least 60% of rolling 36-month windows (monthly steps) |
| P5 | Deflated Sharpe ratio (Bailey and Lopez de Prado 2014) >= 0.95, with 239 trials and the spread of Sharpe ratios across the Round 3 versions |

Also reported, without pass or fail: Sharpe, Sortino, Calmar, beta and correlation to SPY, yearly table, 2006-2009 and 2025-2026 sub-windows, average gross exposure, turnover, cost and margin drag, and each sleeve's marginal effect from D5 to D8. A 60/40 SPY/IEF mix (monthly rebalanced) is shown for context and isn't counted.

If V1 fails but V3 passes, the report says so, and the decision becomes the risk-tolerance question (Anthony's question 2), not a pass.

## 9. After the exam

- Any version Anthony picks goes to Alpaca paper trading for at least 3 months before real money.
- During paper trading, the fund is compared every month with its own backtest; a drop past the backtest's worst triggers the kill switch.
- Day mode stays out of the fund until a day strategy passes on its own. The stocks-in-play tick-data test is still open.

## 10. Amendments made before any run on real data

These changes came from checking the code on a synthetic market, which says nothing about real returns. No real-data result had been seen.

- **A1 (band).** The no-trade band also requires the change to exceed 10% of the asset's own target. A flat 2% band let routine rescaling of large positions trade daily. On the synthetic market this cut the primary's turnover from 29x to 27x capital a year. Most of the remaining turnover is the trend rule's monthly rebalance, which stays as published.
- **A2 (first day).** No interest accrues before the first open, so the fund and SPY start from the same cash-free point.

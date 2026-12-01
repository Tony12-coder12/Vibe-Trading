# Round 4 pre-registration: match SPY with much smaller drops (adds crypto trend)

Written Dec 1, 2026, before any Round 4 backtest. Nothing here may change after the first run; any change is a new, counted version.

## 1. Goal (Anthony, Dec 1, 2026)

- **Main goal:** grow about as fast as SPY, with much smaller drops. Roughly 9 in 10 professional US stock funds trail the S&P 500 over 15 years, so matching it with half the drops would already beat most professionals.
- **Stretch goal:** a small edge over SPY (+1 point a year or more), scored separately.

## 2. What Round 3 taught, and what changes because of it

Round 3's primary fund (V1) grew 9.0% a year against SPY's 11.1%, with a worst drop of -27.9% against -55.2%. Changes for Round 4:

| Change | Why | Informed by Round 3's results? |
|---|---|---|
| Drop dip buying | Sharpe 0.14 alone, 72x turnover. Its edge faded after the rule was published in 2009; the S&P check (1991-2005 Sharpe 1.01 vs 2006-2022 0.15) showed that before Round 3 ran. | Partly |
| Borrow through 2x funds, not margin | Margin cost T-bill + 2.5%. 2x funds cost about T-bill + 1.3% (about 0.9% fund fee plus about 0.4% swap spread). | Yes |
| 12% vol target (was 15%) | Half of SPY's -55% is -27.6%; V1 at 15% fell -27.9%, V2 at 10% fell -22.0%. | Yes |
| Add crypto trend | A return stream that moves differently from stocks; Anthony is fine with crypto. | No |

Because three of the four changes used Round 3's results, **the historical test below is optimistic**. It can rule this design out but can't prove it works. The real exam is forward paper trading (section 8).

## 3. Data

- ETFs and T-bills: same as Round 3 (Yahoo, adjusted, ^IRX).
- Crypto: Yahoo BTC-USD (from Sep 17, 2014) and ETH-USD (from Nov 9, 2017), daily closes at midnight UTC.
- **Crypto timing (no look-ahead).** A crypto day closes at midnight UTC, which is 7-8 pm New York time, after the stock close. So on stock day D the fund only knows crypto closes up to calendar day D-1. Its orders fill at the next midnight-UTC close: crypto trades 24/7, so the bot can trade then.
- Scoring window: Jan 3, 2006 to Nov 30, 2026. The crypto era (Jan 2016 to Nov 2026) is reported separately.

## 4. Sleeves

| Sleeve | Rule | Source |
|---|---|---|
| Core equity | Unchanged from Round 3: SPY at 1/(21-day vol), daily | Moreira and Muir 2017 |
| Trend | Unchanged from Round 3: 12 ETFs, average sign of 1/3/12-month returns, long-flat, monthly | Hurst, Ooi and Pedersen 2017 |
| Rotation | Unchanged: the bot's top 3 of 8, 200-day filter, monthly | Faber 2007 |
| **Crypto trend (new)** | BTC and ETH. Signal = average of sign(7-day), sign(28-day) and sign(91-day) return on crypto's own daily closes. Long-flat (Alpaca can't short crypto). Raw weight = signal / (30-day vol, annualized with 365 days, floored at 20%) / number of coins with a year of history. Rebalanced on the last stock trading day of each week. | Liu and Tsyvinski 2021 (1-4 week momentum in crypto); Hurst, Ooi and Pedersen 2017 (mixing horizons) |
| Stock momentum (optional) | Unchanged from Round 3's S5; needs the bot's Alpaca stock data | Barroso and Santa-Clara 2015 |

## 5. Portfolio layer

Same as Round 3, except:
- Vol target 12% (primary).
- Each coin is capped at 15% of capital; ETFs at 100%. Gross cap 2.0.
- Leverage is financed at T-bill + 1.3% (2x-fund cost). In practice the bot buys crypto with cash and gets ETF leverage from 2x funds (SSO, QLD, UWM, UBT, UST, UGL). Thin 2x funds can cost more; that's a known approximation.
- Costs: ETFs 5 bp per side; crypto 25 bp per side (Alpaca's taker fee for small accounts).
- Crypto returns are measured to midnight UTC, about four hours after the stock close. So the covariance slightly understates how much crypto moves with stocks, and realized vol may run a little above target.

## 6. Versions (all counted)

| ID | Description |
|---|---|
| F1 (primary) | Core, trend, rotation and crypto trend; 12% vol; gross cap 2.0; 2x-fund financing |
| F2 | F1 at 10% vol |
| F3 | F1 at 15% vol |
| F4 | F1 without crypto |
| F5 | F1 without trend |
| F6 | F1 financed by margin (T-bill + 2.5%) |
| F7 | F1 without leverage (gross cap 1.0) |
| F8 | Crypto trend alone (12% vol) |
| F9 | F1 plus stock momentum (only with the stock panel) |

That's 8 versions here (9 with the stock panel). Running total: 238 + 8 = 246.

## 7. Historical screen (F1)

| # | Test |
|---|---|
| P1 | Full window: yearly growth - SPY's >= 0.0 pts |
| P2 | Full window: worst drop no deeper than half of SPY's |
| P3 | 2010-2024: growth gap >= -1.0 pts, and worst drop smaller than SPY's |
| P4 | Ahead of SPY in at least 50% of rolling 36-month windows |
| P5 | Deflated Sharpe ratio >= 0.95 (246 trials) |
| Stretch | Full window: growth gap >= +1.0 pts |

**Expectation written before any result:**
- F1: Sharpe 0.6-0.85, -2 to +1 pts a year against SPY, worst drop -18% to -27%, behind SPY by 1-4 pts a year from 2010 to 2024.
- Crypto trend alone: positive since 2016, with much of its gain from 2016-17 and 2020-21. That boom is unlikely to repeat at the same size.

## 8. Forward exam (the real one)

- Paper trade the chosen version on Alpaca, starting with the first trading day after setup.
- Review at 3, 6 and 12 months. Paper results should track a simulation of the same rules over the same days within about 1 point a quarter; a bigger gap means an implementation bug.
- Kill switch: pause if the paper fund falls further than F1's worst historical drop.
- At 12 months, score P1 and P2 on the forward data alone. One year can't prove an edge, but it can catch a broken one.

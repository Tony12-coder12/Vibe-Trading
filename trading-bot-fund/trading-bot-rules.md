# Trading bot: rules and status

Status (Dec 1, 2026): Round 4 is done. The best version, **F3**, passed all five main tests on history: it grew about as fast as SPY (+0.9 pts/yr) with less than half SPY's worst drop (-25.9% vs -55.2%). History is only a screen, because three of Round 4's design choices used Round 3's results. The real exam is paper trading. The bot itself is still v1.1; the quant-fund layer sits beside it and sends no orders yet.

Waiting on Anthony:
1. Copy `quant-fund-round4.zip` into the bot folder (replace files if asked).
2. Start paper trading F3. This needs the bot's Alpaca paper code wired to the F3 target book. Best done in a Local Claude Code session on the bot folder; the handoff prompt is at the end of this file. Until then, `run_round4_today.bat` prints the target book.
3. Optional: find the Alpaca stock data so the stock-momentum version (F9) can run.
4. Still open from before: the stocks-in-play tick-data test, installing v1.2, and `idle_cash: tbills` for swing.

Research pages: "SPY + 5 Research" artifact (claude.ai/artifact/2GqYwA8AMsteXsjHfiQqNF). Round 3 and 4 results: `research/r3/out/` and `research/r4/out/` (`REPORT.md`, `report.html`).

Install location: `C:\Users\Selec\Downloads\trading-bot\trading-bot` (has `.venv`, `data`, `alpaca_keys.txt`). The Remote Control list also shows a stray `trading-bot-update-1.1` folder; it isn't used. Cloud sessions on the "tonys cloud" environment can reach Yahoo Finance (`query1.finance.yahoo.com` was allowed on Dec 1), so research can run in the cloud. The laptop is only needed for the bot itself and the Alpaca stock data.

## Anthony's goal
- Round 4 (current, Dec 1, 2026): **grow about as fast as SPY with much smaller drops**. Roughly 9 in 10 professional US stock funds trail the S&P 500 over 15 years, so this already beats most of them. Stretch: a small edge (+1 pt/yr or more). Crypto is fine.
- Rounds 2-3: beat SPY by 5+ pts/yr with a smaller worst drop. Not reached in 238 versions.
- Round 1: end with 10% more money than SPY with a smaller drop.

## Round 4 results (Jan 2006 - Nov 2026; 246 versions counted in all)

| Version | Growth/yr | vs SPY | Worst drop | Sharpe | Main tests passed |
|---|---|---|---|---|---|
| SPY | 10.8% | - | -55.2% | 0.54 | - |
| F1 primary (12% vol) | 10.5% | -0.3 | -23.6% | 0.72 | P2, P5 |
| **F3 (15% vol)** | **11.7%** | **+0.9** | **-25.9%** | **0.70** | **all five** |
| F4 = F1 without crypto | 9.4% | -1.4 | -23.6% | 0.64 | P2, P5 |
| F5 = F1 without trend | 12.0% | +1.2 | -27.5% | 0.80 | P1-P3, P5, stretch |
| F7 = F1 without leverage | 8.5% | -2.3 | -14.9% | 0.75 | P2, P5 |

**What helped:**
- **Crypto trend:** correlation with the other sleeves was about 0.0, and it added 1.1 pts/yr on average holdings of only 3.7% of capital. Much of that came in 2017 and 2020.
- **Cheaper leverage:** 2x funds instead of margin added 0.6 pts/yr.

**What didn't:**
- **Trend across ETFs** hurt in both Round 3 and Round 4 on history. It is still the sleeve that protected in 2008.

**Cautions:**
- F3 trailed SPY badly from 2023 to 2026: +51% against SPY's +101%.
- F3 was picked after seeing results.
- Crypto's boom years may not repeat.

**Rule changes since Round 3:** dropped dip buying (its edge faded after 2009); leverage priced as 2x funds (T-bill + 1.3%); vol target 12% (F1) or 15% (F3); added BTC/ETH trend (long-flat, weekly, 25 bp costs, 15% cap per coin).

## Round 3 results (quant-fund design, Jan 2006 - Sep 2026)

- **V1 (15% vol, margin-financed):** 9.0%/yr vs SPY 11.1%, worst drop -27.9% vs -55.2%, Sharpe 0.54. Passed 1 of 5 tests.
- **What dragged it down:** margin interest plus costs (about 4.1%/yr), and dip buying (Sharpe 0.14, 72x turnover).
- **Correlations:** the sleeves moved together more than hoped (0.36-0.66).
- **V5 (no leverage):** 8.0%/yr with a -15.7% worst drop.
- **Crisis years:** 2008 at -8.9% vs SPY -36.8%.

## Rounds 1-2 (single strategies, judged one at a time against SPY)
- **Round 1 (v1.1):** keep the original long rotation (10.9%/yr vs SPY 11.1%, worst drop -20.7% vs -55.2%). Switch swing to T-bill idle cash (not yet applied). No day strategy had an edge after costs.
- **Round 2:** nothing beat SPY by +5 reliably.
  - The 2x rotation made +6.1 pts/yr, but all of it came in 2006-08 and 2025-26.
  - Stock momentum made +14.1 pts/yr with a -67% worst drop.
  - Swing and day modes fell short.
  - The stocks-in-play breakout is undecided until it's tested on tick data.

## Principles agreed
- Judge on expectancy, worst drop and Sharpe, never win rate.
- Fix rules from published sources before seeing data. Count every version tried (deflated Sharpe). Fingerprint the code (`HASHES.txt`).
- Paper trade for months before real money. Live kill switch: pause if the paper fund falls past the backtest's worst drop (F3: -25.9%).

## Data and costs
- **Daily data:** Yahoo, adjusted. Crypto from Yahoo BTC-USD/ETH-USD; each stock day uses the previous UTC day's close.
- **Intraday and stocks:** Alpaca 5-minute SIP bars from 2016, and Alpaca daily stock bars. Alpaca's stock list lacks most delistings, which slightly flatters stock backtests.
- **T-bills:** ^IRX. Cash earns T-bills - 0.10%. Margin costs T-bills + 2.5%; 2x funds about T-bills + 1.3%.
- **Trading costs:** ETFs 5 bp per side, crypto 25 bp (Alpaca taker fee).

## Setup notes
- Windows laptop, Python 3.14.7, pandas 3.0.6 in `.venv`. The `.bat` files check that they're next to `.venv` and `quantfund`.
- Run Python as `.\.venv\Scripts\python.exe ...` from the bot folder. Alpaca keys stay in `alpaca_keys.txt`; never paste them in chat.
- Updates: copy files into the bot folder, keeping keys, data and `.venv`.

## Handoff prompt for a Local Claude Code session (to start paper trading F3)
> Read trading-bot-rules.md and QUANTFUND_README.md. Wire the Round 4 F3 target book (`python -m quantfund.round4 today --version F3`) into the bot's existing Alpaca **paper** trading code. Trade ETFs at the next open and crypto (BTC/USD, ETH/USD) right after midnight UTC. Use the 2% / 10% no-trade band, and use 2x funds (SSO, QLD, UBT, UST, UGL) for any exposure above 100%, never margin. Log every day's targets, orders and fills, and add the kill switch at a -25.9% drop. Don't open or print alpaca_keys.txt. Show me the plan before changing bot code.

# Quant-fund layer (Rounds 3 and 4)

This runs the bot like a small multi-strategy fund. Several strategies ("sleeves") each get the same risk budget. They're combined into one netted book, scaled to a volatility target, held inside risk limits, and filled at the next open. The rules were written down before each test:

- `research/r3/ROUND3_PREREGISTRATION.md`
- `research/r4/ROUND4_PREREGISTRATION.md`

Nothing here changes the bot's existing modes, config, keys or data, and nothing sends orders.

## Install

Copy everything from the zip into the bot folder: the one that holds `.venv`, `data`, `run_backtest.bat` and `alpaca_keys.txt`. Replace files if Windows asks. The `.bat` files check where they are and say so if they're in the wrong folder.

## Round 4: the current design (crypto added)

| File | What it does |
|---|---|
| `run_round4_today.bat` | Prints today's target book for F3 (weights, dollars, quantities; crypto in Alpaca's BTC/USD form). Saves it to `research\r4\out\`. Sends nothing. |
| `run_round4_exam.bat` | Re-runs the Round 4 exam (it already ran once; results are in `research\r4\out\`). |

Change the account size with `--equity`, e.g. `run_round4_today.bat --equity 25000`. Use `--version F1` for the 12% vol version.

**The Round 4 fund:**
- **Sleeves:**
  - SPY sized by its recent volatility
  - trend across 12 ETFs
  - the bot's rotation
  - BTC/ETH trend (long or flat, rebalanced weekly)
- **Each sleeve** gets equal risk.
- **Vol target:** 15% for F3, 12% for F1.
- **Limits:** at most 15% of capital per coin, 200% gross.
- **Leverage:** priced like 2x funds (T-bill + 1.3%).
- **Costs:** ETFs 5 bp per side; crypto 25 bp.

Crypto timing: a crypto day closes at midnight UTC, after the stock close. So each stock day uses the previous UTC day's crypto close, and crypto orders fill at the next midnight-UTC close.

## Round 3

- `run_quantfund_exam.bat`: the Round 3 exam.
- `run_quantfund_today.bat`: V1's target book.
- `run_quantfund_tests.bat`: all 33 tests (Rounds 3 and 4), including look-ahead checks for both stock and crypto timing.

## Optional: stock momentum (V6 / F9)

Add `--stock-panel PATH` to either exam. PATH is the bot's Alpaca daily stock bars: one CSV or Parquet file with date, symbol, close and volume columns, or a folder of per-symbol CSVs.

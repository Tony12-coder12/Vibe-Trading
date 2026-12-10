# Round 4 exam: match SPY with much smaller drops

Data 2003-01-02 to 2026-11-30, scored from 2006-01-03. Fills: next open. Trials counted: 246 (238 before Round 4 + 8 in it).

Data notes: T-bill rate: Yahoo ^IRX; crypto: Yahoo BTC-USD/ETH-USD, each stock day uses the previous UTC day's close

## Verdict for F1 (the pre-registered primary)

| # | Test | Result | Pass |
|---|---|---|---|
| P1 | Full window: growth gap vs SPY >= 0.0 pts/yr | -0.3 pts | no |
| P2 | Full window: worst drop no deeper than half of SPY's | -23.6% vs half of -55.2% | yes |
| P3 | 2010-2024: gap >= -1.0 pts/yr and worst drop smaller than SPY's | -1.8 pts; -23.1% vs -33.7% | no |
| P4 | Ahead of SPY in >= 50% of rolling 36-month windows | 42% of 216 | no |
| P5 | Deflated Sharpe ratio >= 0.95 | 0.99 (246 trials) | yes |
| Stretch | Full window: growth gap >= +1.0 pts/yr | -0.3 pts | no |

**F1 does not meet the main goal on history.** History is only a screen here; forward paper trading is the exam.

- F2: passes P2, P5
- F3: passes P1, P2, P3, P4, P5
- F4: passes P2, P5
- F5: passes P1, P2, P3, P5, Stretch
- F6: passes P2, P5
- F7: passes P2, P5
- F8: passes P2, P5

## All versions (Jan 2006 onward)

| ID | Version | Growth/yr | Gap vs SPY (pts) | Vol | Sharpe | Worst drop | 2010-24 gap (pts) | 2010-24 worst drop | 36-mo windows ahead | Deflated Sharpe |
|---|---|---|---|---|---|---|---|---|---|---|
| F1 | Primary: core, trend, rotation, crypto trend; 12% vol; 2x-fund financing | 10.5% | -0.3 | 12.6% | 0.72 | -23.6% | -1.8 | -23.1% | 42% | 0.99 |
| F2 | Risk dial: F1 at 10% vol | 9.8% | -1.0 | 10.8% | 0.76 | -20.5% | -2.7 | -20.0% | 34% | 1.00 |
| F3 | Risk dial: F1 at 15% vol | 11.7% | +0.9 | 14.9% | 0.70 | -25.9% | -0.7 | -25.9% | 52% | 0.99 |
| F4 | F1 without crypto | 9.4% | -1.4 | 12.6% | 0.64 | -23.6% | -3.8 | -20.7% | 21% | 0.98 |
| F5 | F1 without trend | 12.0% | +1.2 | 13.1% | 0.80 | -27.5% | +0.5 | -20.9% | 48% | 1.00 |
| F6 | F1 financed by margin (T-bill + 2.5%) | 9.9% | -0.9 | 12.6% | 0.67 | -23.9% | -2.5 | -23.4% | 36% | 0.99 |
| F7 | F1 without leverage (gross cap 1.0) | 8.5% | -2.3 | 9.1% | 0.75 | -14.9% | -5.0 | -14.9% | 20% | 1.00 |
| F8 | Crypto trend alone | 6.0% | -4.8 | 6.6% | 0.66 | -13.8% | -6.4 | -13.8% | 34% | 0.99 |
| SPY | Benchmark: buy and hold | 10.8% | +0.0 | 19.2% | 0.54 | -55.2% | +0.0 | -33.7% | 0% | 0.96 |
| 60/40 | Context: 60% SPY / 40% IEF | 8.3% | -2.5 | 11.1% | 0.62 | -31.9% | -4.2 | -21.6% | 17% | 0.98 |

## Crypto era (Jan 2016 onward)

| ID | Growth/yr | Gap vs SPY (pts) | Vol | Sharpe | Worst drop |
|---|---|---|---|---|---|
| F1 | 11.9% | -2.3 | 12.9% | 0.76 | -23.1% |
| F2 | 11.5% | -2.7 | 11.0% | 0.84 | -20.0% |
| F3 | 13.2% | -1.0 | 15.2% | 0.75 | -25.9% |
| F4 | 9.7% | -4.5 | 12.9% | 0.61 | -20.7% |
| F5 | 15.1% | +0.8 | 13.2% | 0.96 | -20.9% |
| F6 | 11.3% | -3.0 | 12.9% | 0.72 | -23.4% |
| F7 | 9.4% | -4.8 | 9.2% | 0.78 | -14.9% |
| F8 | 10.7% | -3.5 | 9.1% | 0.92 | -13.8% |
| SPY | 14.2% | +0.0 | 17.8% | 0.71 | -33.7% |
| 60/40 | 9.3% | -5.0 | 10.8% | 0.67 | -21.6% |

## What each change adds

| Question | Compare | Growth/yr | Sharpe | Worst drop | 2016-now growth/yr |
|---|---|---|---|---|---|
| Does crypto help? | F1 with crypto | 10.5% | 0.72 | -23.6% | 11.9% |
|  | F4 without crypto | 9.4% | 0.64 | -23.6% | 9.7% |
| Does trend help? | F5 without trend | 12.0% | 0.80 | -27.5% | 15.1% |
| Does cheaper leverage help? | F6 with margin instead | 9.9% | 0.67 | -23.9% | 11.3% |
| Does leverage help at all? | F7 without leverage | 8.5% | 0.75 | -14.9% | 9.4% |
| Crypto trend on its own | F8 | 6.0% | 0.66 | -13.8% | 10.7% |

F1's crypto holding since 2016: average 3.7% of capital, peak 22.1%.

Correlation of F1's sleeves (daily returns):

|  | core | trend | rotation | crypto |
|---|---|---|---|---|
| core | 1.00 | 0.46 | 0.66 | 0.01 |
| trend | 0.46 | 1.00 | 0.63 | -0.01 |
| rotation | 0.66 | 0.63 | 1.00 | 0.01 |
| crypto | 0.01 | -0.01 | 0.01 | 1.00 |

## Trading

| ID | Avg gross | Max gross | Turnover/yr (x capital) | Costs/yr | Interest/yr | Days levered |
|---|---|---|---|---|---|---|
| F1 | 1.45 | 2.12 | 11.7 | 0.73% | -1.32% | 85% |
| F2 | 1.26 | 2.12 | 10.2 | 0.63% | -0.77% | 69% |
| F3 | 1.66 | 2.13 | 13.1 | 0.84% | -1.97% | 94% |
| F4 | 1.46 | 2.13 | 10.7 | 0.53% | -1.34% | 85% |
| F5 | 1.02 | 2.04 | 7.8 | 0.58% | -0.14% | 49% |
| F6 | 1.45 | 2.12 | 11.7 | 0.73% | -1.89% | 85% |
| F7 | 0.96 | 1.12 | 6.9 | 0.44% | +0.05% | 34% |
| F8 | 0.06 | 0.31 | 1.9 | 0.47% | +1.50% | 0% |

## Year by year

| Year | F1 | F4 | F8 | SPY | 60/40 |
|---|---|---|---|---|---|
| 2005 | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| 2006 | 15.7% | 15.7% | 4.7% | 15.2% | 10.2% |
| 2007 | 10.0% | 10.0% | 4.3% | 5.1% | 7.3% |
| 2008 | -7.3% | -7.3% | 1.3% | -36.8% | -17.6% |
| 2009 | 13.2% | 13.2% | 0.1% | 26.4% | 14.4% |
| 2010 | 15.8% | 15.8% | 0.0% | 15.1% | 13.1% |
| 2011 | 8.8% | 8.8% | 0.0% | 1.9% | 8.2% |
| 2012 | 11.6% | 11.6% | 0.0% | 16.0% | 11.5% |
| 2013 | 20.8% | 20.8% | 0.0% | 32.3% | 16.2% |
| 2014 | 10.7% | 10.7% | 0.0% | 13.5% | 11.9% |
| 2015 | -6.2% | -6.2% | 0.0% | 1.2% | 1.3% |
| 2016 | 14.3% | 10.4% | 8.7% | 12.0% | 7.9% |
| 2017 | 44.0% | 30.4% | 40.4% | 21.7% | 14.2% |
| 2018 | -13.1% | -10.2% | -6.5% | -4.6% | -2.6% |
| 2019 | 26.5% | 19.1% | 11.4% | 31.2% | 22.3% |
| 2020 | 22.0% | 11.2% | 31.2% | 18.3% | 16.7% |
| 2021 | 21.3% | 19.5% | 19.0% | 28.7% | 15.6% |
| 2022 | -11.6% | -9.6% | -4.6% | -18.2% | -17.1% |
| 2023 | 8.8% | 11.1% | 6.0% | 26.2% | 16.9% |
| 2024 | 19.9% | 13.9% | 16.2% | 24.9% | 14.9% |
| 2025 | 13.1% | 17.1% | 2.9% | 17.7% | 13.9% |
| 2026 | -2.1% | 0.5% | 0.9% | 8.3% | 4.8% |

## Reproducibility

- `quantfund/__init__.py` 7029a030ecc76ecf3a56e12a5c642fdc21da79ed84d0550a6d9430ba9b87a42e
- `quantfund/__main__.py` 1f918bc08b8e47cd5549482ddb97f018ce9be4128a0d48335d253ddb7aa4be2e
- `quantfund/backtest.py` 8f2cd4679c0d21740cb78df6e2b56dcd37200af97683988b5a03f04c3d8721d6
- `quantfund/config.py` dc8e7e6eb13ef997f9f60916f3b5e68f9ade98d613d0078e3b954561c76b17bf
- `quantfund/data.py` 4fe3c84de7cde1be9133376e622a0baa8f44d4d58ebf46419a6fb410e84f4b60
- `quantfund/exam.py` 3a29ae4b51d7fcbc6e09d7c3f38f3fa2ee662034773f2d6b35e068c804a12180
- `quantfund/live.py` 7cf5166faff4e8d3cb4213904d7c610d7a7003d36e33dd50308622d0c903c987
- `quantfund/metrics.py` 59fa64fb397757ecd6666f04aec4bf2efc22c0dfda31a3be9f5d29222fa622e4
- `quantfund/portfolio.py` 7fcae533872145a88703f244b16d94d74619a4fed04fc43305be91271dfc4f76
- `quantfund/report.py` a6cfa8217731b5b85edbf0094f24c583a6be3e78cdba7060e034ef9afd36e9a6
- `quantfund/report4.py` e4f4edd3ed7bcc46fd976e67200ed1676fcc625b7f284f3723d8649f868468e6
- `quantfund/round4.py` ac1cc803932338a3f09a3d50abfabc070a3f7d5e5d09c2ece78fe81288c92840
- `quantfund/sleeves.py` 516799092ffb804789e0f11ae78d993f380de45965f9725d833e2c2903c0e53a
- `quantfund/synthetic.py` f869ce632ec99e045afb50a44c4906aa570ebc397006da0996b431e7393e9aeb
- `research/r3/ROUND3_PREREGISTRATION.md` 3fc4c10344db7f816c75e90af15acaa20709067d914ec677858c371d422af946
- `research/r4/ROUND4_PREREGISTRATION.md` 97e45da99c0a224e659dae73cc8ad7b9ea36d5c88b0feb536574f894ed589570

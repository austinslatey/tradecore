# TradeCore stress-test report

Data: Yahoo Finance adjusted daily bars, 2018-01-02 through 2026-12-22, 15-name default universe. Backtest trading starts 2018-11-14 after a 220-bar warmup. Costs in the baseline: 5 bps slippage and 0.5 bp commission. Signals on close `t`, fills at open `t+1`.

These are research results, not a live track record.

## Full-sample baseline vs SPY buy-and-hold

Default parameters, not walk-forward selected.

| Metric | Strategy | SPY |
| --- | ---: | ---: |
| CAGR | 12.47% | 14.81% |
| Sharpe | 0.81 | 0.81 |
| Sortino | 1.07 | 1.00 |
| Max drawdown | -18.54% | -33.72% |
| Calmar | 0.67 | 0.44 |
| Total return | 158.24% | 204.97% |
| Win rate | 42.98% | — |
| Profit factor | 1.38 | — |
| Trades | 677 | — |
| Turnover | 29.72 | — |
| Slippage drag | $22,012 | — |

Excess CAGR: -2.34%. Correlation to SPY: 0.43.

The baseline matches SPY on Sharpe and cuts the worst drawdown roughly in half. It does not beat SPY on CAGR over this bull-market sample. Average invested capital was about 63%; the book was fully in cash on about 23% of sessions, mostly during risk-off regimes.

### Calendar-year returns

| Year | Strategy | SPY |
| --- | ---: | ---: |
| 2018 (from mid-Nov) | -1.32% | -6.97% |
| 2019 | +20.04% | +31.09% |
| 2020 | +11.58% | +17.24% |
| 2021 | +26.17% | +30.51% |
| 2022 | -7.38% | -18.65% |
| 2023 | +15.64% | +26.71% |
| 2024 | +34.86% | +25.59% |
| 2025 | +6.06% | +18.01% |
| 2026 (through Dec 22) | +0.16% | +7.85% |

The regime filter helped in 2018 and 2022. The strategy lagged in persistent equity advances (2019, 2023, 2025, 2026) and only clearly beat SPY in 2024.

## Walk-forward out-of-sample

Rolling 3-year train / 1-year test, 5 windows. Each window picks the best train Sharpe from a small grid, then trades the next year with those frozen parameters. Stitched OOS path: 2021-11-16 to 2026-11-23.

| Metric | OOS strategy | SPY over same dates |
| --- | ---: | ---: |
| CAGR | 7.30% | 10.48% |
| Sharpe | 0.50 | 0.66 |
| Sortino | 0.68 | 0.91 |
| Max drawdown | -17.80% | -24.50% |
| Total return | 42.18% | 64.56% |
| Win rate | 37.65% | — |
| Profit factor | 1.19 | — |
| Trades | 409 | — |

Excess CAGR: -3.19%. Out-of-sample Sharpe is weaker than the full-sample default-parameter Sharpe. That gap is the honest result.

| Test window | Selected params | OOS CAGR | OOS Sharpe | OOS max DD | SPY CAGR | SPY max DD |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 2021-11-16 to 2022-11-15 | ATR 2.5, breakout 30, risk 2.0% | -10.77% | -0.88 | -13.27% | -13.85% | -24.50% |
| 2022-11-16 to 2023-11-16 | ATR 2.5, breakout 20, risk 1.5% | +11.51% | 0.69 | -15.79% | +15.71% | -9.97% |
| 2023-11-17 to 2024-11-18 | ATR 3.0, breakout 20, risk 1.5% | +35.45% | 1.71 | -11.42% | +32.38% | -8.41% |
| 2024-11-19 to 2025-11-20 | ATR 3.0, breakout 20, risk 1.5% | -2.70% | -0.13 | -11.71% | +11.94% | -18.76% |
| 2025-11-21 to 2026-11-23 | ATR 2.5, breakout 30, risk 2.0% | +8.57% | 0.52 | -17.26% | +10.83% | -11.46% |

The weak OOS year is 2024-11 to 2025-11: SPY rose about 12% while the strategy lost 2.7%. Momentum rotation and the cash filter missed that advance. The 2022 window lost money but less than SPY.

Walk-forward turnover and slippage drag were not stitched into the OOS summary; window-level backtests still applied the 5 bp / 0.5 bp cost model.

## Cost sensitivity

| Slippage | CAGR | Sharpe | Max DD | Slippage drag |
| --- | ---: | ---: | ---: | ---: |
| 0 bp | 13.92% | 0.89 | -18.55% | $0 |
| 5 bp | 12.47% | 0.81 | -18.54% | $22,012 |
| 10 bp | 12.20% | 0.79 | -17.95% | $43,043 |
| 20 bp | 8.58% | 0.59 | -19.03% | $71,874 |

The edge is cost-sensitive. At 20 bp the CAGR falls by more than 5 percentage points versus the frictionless case.

## Parameter sensitivity

27 combinations of ATR stop multiple `{2.0, 2.5, 3.0}`, risk per trade `{1.0%, 1.5%, 2.0%}`, and breakout lookback `{15, 20, 30}`.

- Best full-sample Sharpe: 0.90 at ATR 2.5, risk 1.5%, breakout 15 (CAGR 14.09%, max DD -17.35%).
- Highest CAGR: 14.27% at ATR 2.5, risk 2.0%, breakout 30.
- Worst Sharpe: 0.58 at ATR 2.0, risk 2.0%, breakout 20.
- CAGR range: 8.09% to 14.27%. Median Sharpe: 0.76.

Tighter 2.0 ATR stops were consistently worse. The default 2.5 / 1.5% / 20 sits in the middle of the grid, not at the in-sample peak. Do not treat the best sweep row as an expected live result.

## Monte Carlo trade resampling

1,000 resamples of the 677 baseline trade PnLs, seed 42.

| Statistic | Value |
| --- | ---: |
| Max DD 5th / 50th / 95th percentile | -40.46% / -19.17% / -10.20% |
| Terminal equity 5th / 50th / 95th | $146,475 / $251,540 / $365,502 |
| Probability terminal equity < start | 1.0% |

The median resampled drawdown is close to the realized -18.5%. The left tail is much worse: a reordered trade sequence can produce a drawdown near -40%. Path dependence matters.

## Where the baseline struggles

1. Long equity bull markets. Cash in risk-off and choppy regimes protects drawdowns and gives up upside.
2. 2025-style advances after the walk-forward window that selected parameters on earlier data.
3. Transaction costs. Turnover near 30x average equity makes 10–20 bp slippage expensive.
4. Win rate below 50%. The system needs winners larger than losers; profit factor fell to 1.19 out of sample.
5. Universe survivorship. The default names are today's liquid leaders.

Next iteration candidates: slower exits, a less binary risk-off rule, and a residual benchmark sleeve that actually deploys unused risk budget after ATR sizing.

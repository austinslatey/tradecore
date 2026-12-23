# TradeCore stress-test report (v2)

Data: Yahoo Finance adjusted daily bars, 2018-01-02 through 2026-12-22. Trading starts 2018-11-14 after a 220-bar warmup. Baseline costs: 5 bp slippage and 0.5 bp commission. Signals on close `t`, fills at open `t+1`.

v2 adds a core SPY/QQQ trend-hold floor, wider ATR stops (3.0 initial / 3.5 trailing), and a short-term mean-reversion sleeve. It is tested on the original default universe and on a long-lived ETF-only universe.

These are research results, not a live track record. v2 did not beat v1 or SPY on CAGR.

## Full-sample comparison

| Metric | v1 default | v2 default | v2 ETF | SPY |
| --- | ---: | ---: | ---: | ---: |
| CAGR | 12.47% | 10.60% | 4.99% | 14.81% |
| Sharpe | 0.81 | 0.76 | 0.54 | 0.81 |
| Sortino | 1.07 | 0.92 | 0.63 | 1.00 |
| Max drawdown | -18.54% | -17.52% | -16.32% | -33.72% |
| Calmar | 0.67 | 0.61 | 0.31 | 0.44 |
| Total return | 158.24% | 125.66% | 48.16% | 204.97% |
| Win rate | 42.98% | 41.88% | 43.82% | — |
| Profit factor | 1.38 | 1.36 | 1.21 | — |
| Trades | 677 | 616 | 671 | — |
| Turnover | 29.72 | 22.97 | 24.46 | — |

v2 default reduced turnover and slightly reduced drawdown versus v1, and it gave up CAGR and Sharpe. The ETF-only book, which removes single-stock survivorship from today's mega-cap winners, returned 4.99% CAGR. That gap is the main evidence that part of the default-universe result depended on names such as NVDA and AMD.

## Walk-forward out-of-sample

Rolling 3-year train / 1-year test, five windows, stitched from 2021-11-16 to 2026-11-23.

| Metric | v1 default | v2 default | v2 ETF | SPY |
| --- | ---: | ---: | ---: | ---: |
| CAGR | 7.30% | 7.00% | 2.13% | 10.48% |
| Sharpe | 0.50 | 0.54 | 0.26 | 0.66 |
| Sortino | 0.68 | 0.69 | 0.32 | 0.91 |
| Max drawdown | -17.80% | -18.43% | -17.03% | -24.50% |
| Total return | 42.18% | 40.24% | 11.12% | 64.56% |
| Win rate | 37.65% | 38.16% | 41.47% | — |
| Profit factor | 1.19 | 1.14 | 0.95 | — |
| Trades | 409 | 380 | 422 | — |

v2 default OOS Sharpe is slightly higher than v1, and OOS CAGR is slightly lower. Both still trail SPY. The ETF OOS profit factor is below 1.0, so the long-lived ETF book did not show a durable trading edge after costs.

### v2 default walk-forward windows

| Test window | OOS CAGR | OOS Sharpe | OOS max DD | SPY CAGR | SPY max DD |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2021-11-16 to 2022-11-15 | -14.42% | -1.37 | -15.90% | -13.85% | -24.50% |
| 2022-11-16 to 2023-11-16 | +19.25% | 1.21 | -10.50% | +15.71% | -9.97% |
| 2023-11-17 to 2024-11-18 | +23.94% | 1.43 | -14.60% | +32.38% | -8.41% |
| 2024-11-19 to 2025-11-20 | +4.93% | 0.45 | -9.40% | +11.94% | -18.76% |
| 2025-11-21 to 2026-11-23 | +5.80% | 0.41 | -18.40% | +10.83% | -11.46% |

The v1 weak window from 2024-11 to 2025-11 lost 2.70%. v2 made 4.93% in that window and still lagged SPY by about 7 percentage points.

### v2 ETF walk-forward windows

| Test window | OOS CAGR | OOS Sharpe | OOS max DD | SPY CAGR |
| --- | ---: | ---: | ---: | ---: |
| 2021-11-16 to 2022-11-15 | -9.21% | -1.38 | -10.00% | -13.85% |
| 2022-11-16 to 2023-11-16 | +0.86% | 0.14 | -9.00% | +15.71% |
| 2023-11-17 to 2024-11-18 | +16.36% | 1.48 | -8.90% | +32.38% |
| 2024-11-19 to 2025-11-20 | +2.10% | 0.27 | -8.80% | +11.94% |
| 2025-11-21 to 2026-11-23 | +2.18% | 0.24 | -10.50% | +10.83% |

## Cost sensitivity

### v2 default

| Slippage | CAGR | Sharpe | Max DD |
| --- | ---: | ---: | ---: |
| 0 bp | 12.31% | 0.86 | -16.71% |
| 5 bp | 10.60% | 0.76 | -17.52% |
| 10 bp | 9.23% | 0.67 | -18.04% |
| 20 bp | 7.10% | 0.54 | -19.25% |

### v2 ETF

| Slippage | CAGR | Sharpe | Max DD |
| --- | ---: | ---: | ---: |
| 0 bp | 5.69% | 0.61 | -17.69% |
| 5 bp | 4.99% | 0.54 | -16.32% |
| 10 bp | 3.60% | 0.41 | -17.39% |
| 20 bp | 1.06% | 0.16 | -20.17% |

Both books remain cost-sensitive. At 20 bp the ETF book is close to flat.

## Parameter sensitivity

27 combinations of ATR stop, risk per trade, and breakout lookback.

- v2 default best Sharpe: 0.85 at ATR 3.5, risk 1.0%, breakout 30. CAGR range 10.34% to 11.09%. Median Sharpe 0.78.
- v2 ETF best Sharpe: 0.62 at ATR 3.5, risk 1.0%, breakout 15. CAGR range 4.90% to 5.80%. Median Sharpe 0.55.

The default-parameter results sit inside those ranges. The best sweep row is not an expected live result.

## Monte Carlo trade resampling

1,000 resamples, seed 42.

| Statistic | v2 default | v2 ETF |
| --- | ---: | ---: |
| Max DD 5th / 50th / 95th | -36.21% / -18.25% / -9.42% | -28.10% / -13.13% / -7.09% |
| Terminal equity 5th / 50th / 95th | $119,295 / $208,114 / $297,969 | $95,040 / $131,674 / $175,737 |
| P(terminal < start) | 2.0% | 8.0% |

## What v2 changed, and what it did not fix

1. Bull-market drag is still present. The core floor keeps SPY and QQQ in the book on most non-risk-off days, but full-sample CAGR fell versus v1 and versus SPY.
2. The 2024-2025 OOS window improved versus v1 and still lagged SPY.
3. Wider stops reduced some whipsaw and did not create a new return edge.
4. The ETF-only test shows little standalone edge once single-stock survivorship is removed.
5. Drawdown control versus SPY remains the most consistent result.

Raw JSON: `reports/v2_default_stress.json`, `reports/v2_etf_stress.json`. v1 JSON remains in `reports/latest_stress_test.json` from the previous run; this markdown is the current comparison.

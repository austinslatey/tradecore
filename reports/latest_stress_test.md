# TradeCore stress-test report (v3)

Research results, not a live track record. v3 did not beat SPY on CAGR in the full sample or in walk-forward out-of-sample testing.

## Runtime

The previous v2 ETF stress suite took about 70 minutes because each sweep reran indicator windows on every bar and every job ran sequentially. After indicator precompute and process-pool sweeps, the same v2 ETF suite (baseline, walk-forward, cost sweep, 27-row parameter sweep, Monte Carlo) finished in **145.1 seconds**. The v3 suite finished in **25.1 seconds**. Both are under the 5-minute target.

## Windows

v1 and v2 full-sample tests trade from 2018-11-14 through 2026-12-22 after a 220-bar warmup. Their walk-forward stitch is 2021-11-16 through 2026-11-23.

v3 needs a 252-day momentum lookback, so history starts in 2017. Full-sample trading runs from 2018-01-16 through 2026-12-21. The five walk-forward windows stitch from 2021-01-15 through 2026-01-22. SPY figures below are the buy-and-hold benchmark on each strategy's own window. Costs are 5 bp slippage and 0.5 bp commission. Signals use the close of `t` and fill at the open of `t+1`.

## Full-sample comparison

| Metric | v1 default | v2 default | v2 ETF | v3 ETF | SPY (v1/v2 window) | SPY (v3 window) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CAGR | 12.47% | 10.60% | 4.99% | 8.10% | 14.81% | 13.23% |
| Sharpe | 0.81 | 0.76 | 0.54 | 0.63 | 0.81 | 0.75 |
| Sortino | 1.07 | 0.92 | 0.63 | 0.78 | 1.00 | 0.92 |
| Max drawdown | -18.54% | -17.52% | -16.32% | -16.63% | -33.72% | -33.72% |
| Calmar | 0.67 | 0.61 | 0.31 | 0.49 | 0.44 | — |
| Total return | 158.24% | 125.66% | 48.16% | 100.09% | 204.97% | 202.56% |
| Win rate | 42.98% | 41.88% | 43.82% | 54.61% | — | — |
| Profit factor | 1.38 | 1.36 | 1.21 | 1.78 | — | — |
| Trades | 677 | 616 | 671 | 152 | — | — |
| Turnover | 29.72 | 22.97 | 24.46 | 10.96 | — | — |

v3 on the unbiased ETF universe earned more than v2 ETF and turned over less. It still trailed SPY by about 5.1 percentage points of CAGR on its own window, with a smaller drawdown.

## Walk-forward out-of-sample

| Metric | v1 default | v2 default | v2 ETF | v3 ETF | SPY (v1/v2 window) | SPY (v3 window) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CAGR | 7.30% | 7.00% | 2.13% | 9.11% | 10.48% | 14.47% |
| Sharpe | 0.50 | 0.54 | 0.26 | 0.72 | 0.66 | 0.88 |
| Sortino | 0.68 | 0.69 | 0.32 | 0.94 | 0.91 | — |
| Max drawdown | -17.80% | -18.43% | -17.03% | -13.98% | -24.50% | -24.50% |
| Total return | 42.18% | 40.24% | 11.12% | 54.61% | 64.56% | 96.45% |
| Win rate | 37.65% | 38.16% | 41.47% | 61.80% | — | — |
| Profit factor | 1.19 | 1.14 | 0.95 | 2.15 | — | — |
| Trades | 409 | 380 | 422 | 89 | — | — |

v3 OOS CAGR is higher than v1, v2 default, and v2 ETF. It is still below SPY on the v3 walk-forward window (9.11% vs 14.47%). The OOS profit factor is above 1, unlike v2 ETF.

### v3 walk-forward windows

Monthly rebalance. Train selection chose top 3 in the first window and top 4 afterward.

| Test window | Params | OOS CAGR | OOS Sharpe | OOS max DD | SPY CAGR |
| --- | --- | ---: | ---: | ---: | ---: |
| 2021-01-15 to 2022-01-13 | top 3, monthly | +8.51% | 0.58 | -8.62% | +25.40% |
| 2022-01-14 to 2023-01-17 | top 4, monthly | -1.79% | -0.05 | -13.98% | -13.07% |
| 2023-01-18 to 2024-01-18 | top 4, monthly | +11.37% | 1.01 | -11.22% | +23.67% |
| 2024-01-19 to 2025-01-21 | top 4, monthly | +16.53% | 1.38 | -8.06% | +26.73% |
| 2025-01-22 to 2026-01-22 | top 4, monthly | +11.99% | 0.95 | -12.67% | +15.01% |

The 2022 window lost less than SPY. The other four windows were positive and still lagged SPY.

## Cost sensitivity, v3 ETF

| Slippage | CAGR | Sharpe | Max DD |
| --- | ---: | ---: | ---: |
| 0 bp | 9.18% | 0.70 | -15.78% |
| 5 bp | 8.10% | 0.63 | -16.63% |
| 10 bp | 7.62% | 0.60 | -16.91% |
| 20 bp | 6.98% | 0.55 | -16.16% |

Lower turnover makes v3 less sensitive to slippage than v2. At 20 bp, CAGR is still 6.98%.

## Parameter sensitivity, v3

| Top K | Rebalance | CAGR | Sharpe | Max DD |
| --- | --- | ---: | ---: | ---: |
| 3 | monthly | 7.50% | 0.58 | -23.01% |
| 3 | weekly | 6.63% | 0.52 | -25.19% |
| 4 | monthly | 8.10% | 0.63 | -16.63% |
| 4 | weekly | 7.34% | 0.59 | -17.61% |

The default top-4 monthly book is the best of these four rows. Weekly rebalance and a 3-name book were weaker, and the 3-name books had deeper drawdowns.

## Monte Carlo trade resampling, v3

1,000 resamples, seed 42, 152 trades.

| Statistic | v3 ETF |
| --- | ---: |
| Max DD 5th / 50th / 95th | -27.41% / -13.06% / -7.22% |
| Terminal equity 5th / 50th / 95th | $131,569 / $196,840 / $263,644 |
| P(terminal < start) | 0.6% |

## What v3 changed

1. The book rebalances monthly, holds inverse-volatility weights, and stays nearly fully invested. Average cash weight on the v3 full-sample baseline was 0.34%.
2. Failed absolute-momentum slots rotate into IEF, TLT, or GLD when that sleeve beats SHY, otherwise into SHY.
3. The rotation sleeve does not use daily ATR stops. The 15% drawdown circuit breaker moves the book to SHY.
4. v3 improved the unbiased ETF result versus v2 and did not close the CAGR gap versus SPY.

Raw JSON: `reports/v3_stress.json`. Prior v1 JSON remains `reports/latest_stress_test.json`. Prior v2 JSON remains `reports/v2_default_stress.json` and `reports/v2_etf_stress.json`.

# TradeCore stress-test report (v4)

Research results, not a live track record. Neither v4 mode beat SPY on both CAGR and Sharpe on the walk-forward out-of-sample window. Defaults were fixed before these runs and were not retuned after seeing the results.

## Runtime

The previous v2 ETF stress suite took about 70 minutes. After indicator precompute and process-pool sweeps, that suite finished in **145.1 seconds**. The v3 suite finished in **25.1 seconds**. The v4 unlevered suite finished in **20.1 seconds**. The v4 vol-targeted suite finished in **22.9 seconds**.

## Windows

v1 and v2 full-sample tests trade from 2018-11-14 through 2026-12-22 after a 220-bar warmup. Their walk-forward stitch is 2021-11-16 through 2026-11-23.

v3 and both v4 modes need a 252-day momentum lookback, so history starts in 2017. The v4 universe inner-joins to the same 2,506-session calendar as v3 (2017-01-03 through 2026-12-21). Full-sample trading runs from **2018-01-16 through 2026-12-21**. The five walk-forward windows stitch from **2021-01-15 through 2026-01-22**. Those dates match the v3 windows exactly.

SPY figures in the v3/v4 columns are buy-and-hold on that identical window:

| Window | SPY CAGR | SPY Sharpe | SPY max DD | SPY total return |
| --- | ---: | ---: | ---: | ---: |
| Full sample 2018-01-16 to 2026-12-21 | 13.23% | 0.75 | -33.72% | 202.56% |
| Walk-forward 2021-01-15 to 2026-01-22 | 14.47% | 0.88 | -24.50% | 96.45% |

Costs are 5 bp slippage and 0.5 bp commission. Signals use the close of `t` and fill at the open of `t+1`. The vol-targeted mode also charges margin interest on any borrowed balance above 1.0x: SHY's trailing 63-day annualized return, floored at zero, plus 1.5%.

## Full-sample comparison

v1 and v2 used a different calendar. Compare those rows with SPY on the v1/v2 window. Compare v3, v4, and v4-vol with SPY on the v3/v4 window.

| Metric | v1 default | v2 default | v2 ETF | v3 ETF | v4 unlevered | v4 vol-targeted | SPY (v1/v2 window) | SPY (v3/v4 window) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| CAGR | 12.47% | 10.60% | 4.99% | 8.10% | 11.98% | 8.55% | 14.81% | 13.23% |
| Sharpe | 0.81 | 0.76 | 0.54 | 0.63 | 0.80 | 0.59 | 0.81 | 0.75 |
| Sortino | 1.07 | 0.92 | 0.63 | 0.78 | 1.03 | 0.73 | 1.00 | 0.92 |
| Max drawdown | -18.54% | -17.52% | -16.32% | -16.63% | -23.09% | -23.87% | -33.72% | -33.72% |
| Calmar | 0.67 | 0.61 | 0.31 | 0.49 | 0.52 | 0.36 | 0.44 | — |
| Total return | 158.24% | 125.66% | 48.16% | 100.09% | 174.02% | 107.64% | 204.97% | 202.56% |
| Win rate | 42.98% | 41.88% | 43.82% | 54.61% | 51.34% | 51.08% | — | — |
| Profit factor | 1.38 | 1.36 | 1.21 | 1.78 | 2.07 | 1.85 | — | — |
| Trades | 677 | 616 | 671 | 152 | 187 | 186 | — | — |
| Turnover | 29.72 | 22.97 | 24.46 | 10.96 | 15.12 | 17.07 | — | — |

On the shared 2018-01-16 to 2026-12-21 window, v4 unlevered CAGR was 11.98% versus SPY 13.23%. Sharpe was 0.80 versus SPY 0.75. Max drawdown was -23.09% versus SPY -33.72%. Full-sample Sharpe beat SPY. Full-sample CAGR did not.

v4 vol-targeted CAGR was 8.55% and Sharpe was 0.59 on the same window. Margin interest on the levered balance totaled $8,498.53. Realized volatility was 16.24%, close to the 15.5% target, but financing cost and levered drawdowns left the mode behind the unlevered book.

v4 unlevered realized volatility was 15.61%. SPY realized volatility on the same window was 19.14%. v3 realized volatility was 13.96%. Average cash weight on the v4 unlevered baseline was 0.22%.

## Walk-forward out-of-sample

| Metric | v1 default | v2 default | v2 ETF | v3 ETF | v4 unlevered | v4 vol-targeted | SPY (v1/v2 window) | SPY (v3/v4 window) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| CAGR | 7.30% | 7.00% | 2.13% | 9.11% | 9.98% | 8.69% | 10.48% | 14.47% |
| Sharpe | 0.50 | 0.54 | 0.26 | 0.72 | 0.70 | 0.61 | 0.66 | 0.88 |
| Sortino | 0.68 | 0.69 | 0.32 | 0.94 | 0.94 | 0.80 | 0.91 | — |
| Max drawdown | -17.80% | -18.43% | -17.03% | -13.98% | -23.53% | -18.36% | -24.50% | -24.50% |
| Total return | 42.18% | 40.24% | 11.12% | 54.61% | 60.81% | 51.67% | 64.56% | 96.45% |
| Win rate | 37.65% | 38.16% | 41.47% | 61.80% | 52.35% | 50.85% | — | — |
| Profit factor | 1.19 | 1.14 | 0.95 | 2.15 | 2.00 | 1.51 | — | — |
| Trades | 409 | 380 | 422 | 89 | 149 | 234 | — | — |

On the shared walk-forward window 2021-01-15 to 2026-01-22, v4 unlevered CAGR was 9.98% versus SPY 14.47%. Sharpe was 0.70 versus SPY 0.88. Max drawdown was -23.53% versus SPY -24.50%. v4 vol-targeted CAGR was 8.69% and Sharpe was 0.61 on that same window.

v4 unlevered OOS CAGR is higher than v3 (9.98% vs 9.11%). OOS Sharpe is slightly lower than v3 (0.70 vs 0.72). Neither v4 mode beat SPY on OOS CAGR or OOS Sharpe.

### v4 unlevered walk-forward windows

Train selection chose top 3 monthly in the first three windows, top 3 weekly in 2024, and top 2 monthly in 2025.

| Test window | Params | OOS CAGR | OOS Sharpe | OOS max DD | SPY CAGR | SPY Sharpe | SPY max DD |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2021-01-15 to 2022-01-13 | top 3, monthly | +10.22% | 0.74 | -9.00% | +25.40% | 1.80 | -5.11% |
| 2022-01-14 to 2023-01-17 | top 3, monthly | -12.56% | -1.02 | -18.47% | -13.07% | -0.46 | -22.39% |
| 2023-01-18 to 2024-01-18 | top 3, monthly | +10.19% | 0.79 | -8.98% | +23.67% | 1.73 | -9.97% |
| 2024-01-19 to 2025-01-21 | top 3, weekly | +5.99% | 0.45 | -15.70% | +26.73% | 1.92 | -8.41% |
| 2025-01-22 to 2026-01-22 | top 2, monthly | +43.15% | 1.95 | -12.10% | +15.01% | 0.82 | -18.76% |

The 2022 window lost about as much as SPY. The 2025 window beat SPY. The other three windows were positive and still lagged SPY.

### v4 vol-targeted walk-forward windows

| Test window | Params | OOS CAGR | OOS Sharpe | OOS max DD | SPY CAGR |
| --- | --- | ---: | ---: | ---: | ---: |
| 2021-01-15 to 2022-01-13 | top 3, weekly | +4.22% | 0.35 | -8.31% | +25.40% |
| 2022-01-14 to 2023-01-17 | top 3, weekly | -6.11% | -0.41 | -16.25% | -13.07% |
| 2023-01-18 to 2024-01-18 | top 3, weekly | +15.11% | 1.10 | -13.88% | +23.67% |
| 2024-01-19 to 2025-01-21 | top 3, weekly | +7.30% | 0.50 | -15.42% | +26.73% |
| 2025-01-22 to 2026-01-22 | top 2, monthly | +25.70% | 1.30 | -12.24% | +15.01% |

Train Sharpe often selected weekly rebalance for the vol-targeted book. The full-sample sweep below shows weekly was not the stronger default.

## Cost sensitivity

### v4 unlevered

| Slippage | CAGR | Sharpe | Max DD |
| --- | ---: | ---: | ---: |
| 0 bp | 12.69% | 0.84 | -22.27% |
| 5 bp | 11.98% | 0.80 | -23.09% |
| 10 bp | 11.24% | 0.76 | -23.92% |
| 20 bp | 10.22% | 0.71 | -22.58% |

### v4 vol-targeted

| Slippage | CAGR | Sharpe | Max DD |
| --- | ---: | ---: | ---: |
| 0 bp | 9.17% | 0.62 | -22.87% |
| 5 bp | 8.55% | 0.59 | -23.87% |
| 10 bp | 7.08% | 0.50 | -24.69% |
| 20 bp | 5.13% | 0.39 | -28.28% |

At 20 bp, unlevered CAGR is still 10.22%. The vol-targeted book is more sensitive because leverage raises traded notional.

## Parameter sensitivity

### v4 unlevered

| Top K | Rebalance | CAGR | Sharpe | Max DD |
| --- | --- | ---: | ---: | ---: |
| 2 | monthly | 11.78% | 0.75 | -21.42% |
| 2 | weekly | 4.80% | 0.36 | -34.74% |
| 3 | monthly | 11.98% | 0.80 | -23.09% |
| 3 | weekly | 8.61% | 0.59 | -21.85% |

The default top-3 monthly book is the best of these four rows on CAGR and Sharpe. Weekly rebalance was weaker, especially with two names.

### v4 vol-targeted

| Top K | Rebalance | CAGR | Sharpe | Max DD |
| --- | --- | ---: | ---: | ---: |
| 2 | monthly | 5.18% | 0.39 | -26.27% |
| 2 | weekly | 3.86% | 0.32 | -27.78% |
| 3 | monthly | 8.55% | 0.59 | -23.87% |
| 3 | weekly | 8.12% | 0.57 | -22.05% |

The default top-3 monthly vol-targeted book is the best of these four rows on CAGR and Sharpe.

## Monte Carlo trade resampling

1,000 resamples, seed 42.

| Statistic | v4 unlevered | v4 vol-targeted |
| --- | ---: | ---: |
| Trades | 187 | 186 |
| Max DD 5th / 50th / 95th | -44.69% / -18.54% / -8.51% | -34.93% / -15.62% / -7.49% |
| Terminal equity 5th / 50th / 95th | $155,110 / $305,662 / $467,344 | $123,394 / $226,313 / $345,023 |
| P(terminal < start) | 0.9% | 1.6% |

The unlevered 5th-percentile drawdown is deeper than the realized full-sample drawdown. Trade-order resampling can stack the concentrated losses.

## What v4 changed

1. Offensive slots are SPY, QQQ, IWM, XLK, SMH, XLF, XLE, XLY, XLI, XLV, GLD, EFA, and EEM. XLP and XLU are out of the offensive sleeve. Defensive slots are SHY, IEF, TLT, and GLD.
2. Ranking uses 13612W momentum: `12*r21 + 4*r63 + 2*r126 + 1*r252`, measured as excess versus SHY.
3. Canary breadth across SPY, QQQ, EFA, EEM, and IEF sets the offensive fraction. The rest goes to the strongest defensive fund with positive 13612W momentum, otherwise SHY.
4. The unlevered book holds the top 3 offensive leaders at equal weight and stays near 100% invested. It does not use inverse-volatility dilution. Gross exposure is capped at 1.0x.
5. The vol-targeted book uses the same selection rules, then scales exposure toward 15.5% annualized volatility, capped at 1.50x. Borrowed cash pays SHY plus 1.5%.
6. Both modes rebalance monthly by default, skip daily ATR stops, and move to SHY after an 18% unlevered or 22% vol-targeted peak-to-trough drawdown.
7. v4 unlevered raised CAGR versus v3 and beat SPY on full-sample Sharpe. It did not beat SPY on full-sample CAGR or on walk-forward CAGR and Sharpe. The vol-targeted mode did not improve on the unlevered book after margin costs.

Raw JSON: `reports/v4_stress.json` and `reports/v4_vol_stress.json`. Prior v3 JSON remains `reports/v3_stress.json`. Prior v1 JSON remains `reports/latest_stress_test.json`. Prior v2 JSON remains `reports/v2_default_stress.json` and `reports/v2_etf_stress.json`.

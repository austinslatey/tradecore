# TradeCore

TradeCore is a local Python trading engine and walk-forward stress-testing suite for liquid US equities and ETFs. It is built for **Alpaca Paper Trading first**. Live order routing stays blocked unless paper mode is explicitly disabled and acknowledged.

This is research and paper-trading software. It is not investment advice. Historical results do not guarantee future returns.

## Architecture

```mermaid
flowchart LR
  U[Universe YAML] --> D[Data providers]
  D --> Y[Yahoo cache]
  D --> A[Alpaca market data]
  Y --> S[Signal modules]
  A --> S
  S --> M[Momentum / breakout]
  S --> R[Mean reversion]
  S --> G[Volatility / regime]
  S --> D[Dual momentum]
  S --> V[Adaptive 13612W]
  M --> RT[Signal router]
  R --> RT
  G --> RT
  D --> RT
  V --> RT
  RT --> K[Risk engine]
  K --> B[Broker interface]
  B --> SIM[SimulatedBroker]
  B --> ALP[AlpacaBroker paper]
  B --> SCH[SchwabBroker scaffold]
  SIM --> BT[Backtest and stress tests]
  ALP --> P[Paper loop]
  BT --> UI[Local dashboard]
  P --> UI
```

| Layer | Role |
| --- | --- |
| `tradecore.data` | Historical Yahoo bars with parquet/CSV cache, plus Alpaca market data |
| `tradecore.signals` | Momentum, mean reversion, regime, dual-momentum, and v4 13612W modules behind a registry |
| `tradecore.router` | Ranks sleeves, applies the regime filter, and holds a core index floor. v3 and v4 use tactical rotation routers |
| `tradecore.risk` | ATR sizing, exposure caps, trailing stops, and the drawdown kill-switch. v3 sizes to inverse-vol weights. v4 sizes to concentrated rotation weights and skips daily ATR stops |
| `tradecore.brokers` | `BrokerInterface`, paper-first Alpaca adapter, Schwab scaffold, simulator |
| `tradecore.backtest` | No-lookahead engine, precomputed indicators, parallel walk-forward, cost and parameter sweeps, Monte Carlo |

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
pytest
python -m tradecore backtest
python -m tradecore dashboard
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) after a backtest or paper run. The dashboard is local only.

### Alpaca Paper Trading

Create paper keys at [Alpaca Paper Trading](https://app.alpaca.markets/paper/dashboard/overview) and put them in `.env`:

```bash
ALPACA_API_KEY=...
ALPACA_SECRET_KEY=...
ALPACA_PAPER=true
ALPACA_DATA_FEED=iex
```

Then run one dry cycle or a paper cycle:

```bash
python -m tradecore paper-run --dry-run
python -m tradecore paper-run
```

`--dry-run` always uses `SimulatedBroker`, even if Alpaca keys are present.

## Safety guardrails

- `AlpacaBroker` defaults to `paper=True`.
- Live trading raises `LiveTradingBlocked` unless **both** of these are set:

```bash
ALPACA_PAPER=false
ALPACA_LIVE_ACK=I_UNDERSTAND_LIVE_TRADING
```

- `SchwabBroker` fails closed with `SchwabNotConfigured` on every account, data, and order call.
- Backtests never send orders. Paper runs write telemetry under `runs/`.

Do not set the live flags unless you intend to trade real capital.

## CLI

```bash
# Default universe backtest
python -m tradecore backtest

# Survivorship-light ETF universe
python -m tradecore backtest --universe etf --name v2_etf

# Strategy v3: cross-asset dual momentum on the v3 ETF universe
python -m tradecore backtest --strategy v3 --name v3_dual_momentum

# Strategy v4: adaptive rotation, unlevered and vol-targeted
python -m tradecore backtest --strategy v4 --name v4_adaptive
python -m tradecore backtest --strategy v4-vol --name v4_vol

# Full stress suite: walk-forward, costs, parameter sweep, Monte Carlo
python -m tradecore stress-test
python -m tradecore stress-test --universe etf --report-stem v2_etf_stress
python -m tradecore stress-test --strategy v3 --report-stem v3_stress
python -m tradecore stress-test --strategy v4 --report-stem v4_stress
python -m tradecore stress-test --strategy v4-vol --report-stem v4_vol_stress

# Paper / dry-run
python -m tradecore paper-run --dry-run
python -m tradecore paper-run --universe etf --dry-run
python -m tradecore paper-run --strategy v3 --dry-run
python -m tradecore paper-run --strategy v4 --dry-run

# Local dashboard
python -m tradecore dashboard --host 127.0.0.1 --port 8000
```

Useful flags: `--config`, `--universe`, `--strategy`, `--start`, `--end`, `--slippage-bps`, `--skip-sweep`, `--report-stem`, `--workers`.

Stress sweeps precompute indicator matrices once per backtest and run walk-forward, cost, and parameter jobs in a process pool. `--workers 0` or omitting `--workers` uses every CPU.

## Strategy and risk

v4 is the adaptive rotation. `--strategy v4` loads `config/v4.yaml` and stays unlevered. `--strategy v4-vol` loads `config/v4_vol.yaml` and may borrow up to 1.50x.

1. **Universe.** Offensive sleeves are SPY, QQQ, IWM, XLK, SMH, XLF, XLE, XLY, XLI, XLV, GLD, EFA, and EEM. Defensive sleeves are SHY, IEF, TLT, and GLD. XLP and XLU are not offensive candidates.
2. **Score.** Each fund gets a 13612W score: `12*r21 + 4*r63 + 2*r126 + 1*r252`. Ranking and the absolute gate use excess momentum versus SHY.
3. **Canary gate.** SPY, QQQ, EFA, EEM, and IEF set breadth. The offensive budget equals the fraction of those canaries with positive excess momentum. The rest goes to the strongest defensive fund, or to SHY if none have positive momentum.
4. **Concentration.** The unlevered book holds the top 3 offensive leaders at equal weight and stays near 100% invested. Gross exposure is capped at 1.0x.
5. **Vol target.** The optional mode scales the same book toward 15.5% annualized volatility, capped at 1.50x. Borrowed cash pays SHY's trailing cash rate, floored at zero, plus 1.5%.
6. **Rebalance.** Default cadence is monthly. Weekly is available in the parameter grid. Fills still occur at the next open. An 18% unlevered or 22% vol-targeted drawdown moves the book to SHY.

v3 is the cross-asset dual-momentum rotation. `--strategy v3` loads `config/v3.yaml`.

1. **Universe.** Risk-on sleeves are SPY, QQQ, IWM, DIA, XLK, XLF, XLE, XLV, XLI, XLY, XLP, XLU, GLD, EFA, and EEM. Defensive sleeves are IEF, TLT, and GLD. SHY is the T-bill cash proxy.
2. **Score.** On each rebalance close, each fund gets a composite of 63-, 126-, and 252-day returns divided by 63-day realized volatility.
3. **Relative momentum.** The top 4 risk-on funds by that score are selected.
4. **Absolute gate.** A selected slot stays in the risk-on fund only when its average horizon return beats SHY. Otherwise the slot rotates into the defensive fund with the strongest raw momentum above SHY, or into SHY if none qualify.
5. **Weights.** Active slots are weighted inversely to realized volatility and scaled to about 100% of equity. There are no daily ATR stop-outs on this sleeve. A 15% peak-to-trough drawdown moves the book to SHY.
6. **Rebalance.** Default cadence is monthly. Weekly is available in the parameter grid. Fills still occur at the next open.

v2 combines three sleeves:

1. **Momentum / breakout.** Multi-horizon trend, prior-high breakout, relative strength versus SPY, and volume confirmation.
2. **Mean reversion.** Short-horizon RSI(2) pullbacks only when price is still above the 100-day average. The router can take a long from either sleeve.
3. **Regime filter.** SPY trend and realized volatility classify risk-on, choppy, and risk-off. Risk-off moves the book to cash.

When the regime is risk-on or choppy and SPY or QQQ is above its 200-day average, the router keeps a configurable core floor (`core_floor_risk_on: 0.40`, `core_floor_choppy: 0.25`) instead of leaving unused satellite budget in cash.

Risk controls:

- Satellite names size to a 1.5% equity risk budget using a 3.0 ATR stop.
- Core index names size to the target weight, capped at 35% each.
- Trailing stops use 3.5 ATR and only ratchet in the favorable direction.
- Hard limits: 8 positions, 20% satellite cap, 100% gross exposure.
- Kill-switch: halt new entries after a 3% daily loss or a 15% peak-to-trough drawdown. A drawdown halt rebases after 21 sessions so a cash book cannot stay frozen at the halt threshold.

Execution is no-lookahead: indicators at close `t` may use bars through `t`, and orders fill at the next open. Stops use the next session range; a gap through the stop fills at the open.

## Universes

- Default (`config/universe.yaml`): SPY, QQQ, IWM, TLT, GLD, XLE, XLF, XLK, SMH, NVDA, AAPL, MSFT, META, AMZN, AMD.
- ETF-only (`config/universe_etf.yaml`): SPY, QQQ, IWM, DIA, XLK, XLF, XLE, XLV, XLI, XLP, XLU, XLY, TLT, IEF, GLD, EFA, EEM.
- v3 (`config/universe_v3.yaml`): the ETF-only set plus SHY.
- v4 (`config/universe_v4.yaml`): SPY, QQQ, IWM, XLK, SMH, XLF, XLE, XLY, XLI, XLV, GLD, EFA, EEM, SHY, IEF, TLT.

The ETF universes use long-lived funds so the test does not depend on today's single-stock winners.

## Results: v1 vs v2 vs v3 vs v4 vs SPY

Yahoo adjusted daily bars. v1 and v2 full-sample tests run from 2018-11-14 through 2026-12-22, with walk-forward stitched from 2021-11-16 to 2026-11-23. v3 and v4 start history in 2017 so the 252-day lookback is warm; full-sample trading runs from 2018-01-16 through 2026-12-21, and walk-forward stitches from 2021-01-15 to 2026-01-22. Those v3 and v4 dates are identical. Costs are 5 bp slippage and 0.5 bp commission. Full detail is in [`reports/latest_stress_test.md`](reports/latest_stress_test.md).

The v2 ETF stress suite previously took about 70 minutes. After indicator precompute and parallel sweeps it finished in 145 seconds. The v4 unlevered suite finished in 20.1 seconds.

### Full sample

v1 and v2 rows use the v1/v2 window. v3 and v4 rows use the shared 2018-01-16 to 2026-12-21 window. SPY on that shared window: CAGR 13.23%, Sharpe 0.75, max drawdown -33.72%, total return 202.56%.

| Metric | v1 default | v2 default | v2 ETF | v3 ETF | v4 unlevered | v4 vol-targeted | SPY (v1/v2) | SPY (v3/v4) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| CAGR | 12.47% | 10.60% | 4.99% | 8.10% | 11.98% | 8.55% | 14.81% | 13.23% |
| Sharpe | 0.81 | 0.76 | 0.54 | 0.63 | 0.80 | 0.59 | 0.81 | 0.75 |
| Max drawdown | -18.54% | -17.52% | -16.32% | -16.63% | -23.09% | -23.87% | -33.72% | -33.72% |
| Total return | 158.24% | 125.66% | 48.16% | 100.09% | 174.02% | 107.64% | 204.97% | 202.56% |

### Walk-forward out of sample

v3 and v4 rows use the shared stitch 2021-01-15 to 2026-01-22. SPY on that shared window: CAGR 14.47%, Sharpe 0.88, max drawdown -24.50%, total return 96.45%.

| Metric | v1 default | v2 default | v2 ETF | v3 ETF | v4 unlevered | v4 vol-targeted | SPY (v1/v2) | SPY (v3/v4) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| CAGR | 7.30% | 7.00% | 2.13% | 9.11% | 9.98% | 8.69% | 10.48% | 14.47% |
| Sharpe | 0.50 | 0.54 | 0.26 | 0.72 | 0.70 | 0.61 | 0.66 | 0.88 |
| Max drawdown | -17.80% | -18.43% | -17.03% | -13.98% | -23.53% | -18.36% | -24.50% | -24.50% |
| Total return | 42.18% | 40.24% | 11.12% | 54.61% | 60.81% | 51.67% | 64.56% | 96.45% |

v4 unlevered beat SPY on full-sample Sharpe (0.80 vs 0.75) and kept a smaller drawdown. It did not beat SPY on full-sample CAGR (11.98% vs 13.23%) or on walk-forward CAGR and Sharpe (9.98% vs 14.47%, 0.70 vs 0.88). The vol-targeted mode trailed the unlevered book after margin costs. v3 beat SPY on walk-forward Sharpe and still trailed SPY on CAGR. v2 did not beat v1 or SPY on CAGR.

## Schwab migration notes

`SchwabBroker` already implements `BrokerInterface`, so signals, routing, and risk do not need a rewrite. To enable it later:

1. Create an app at [Schwab Developer](https://developer.schwab.com) and set `SCHWAB_CLIENT_ID`, `SCHWAB_CLIENT_SECRET`, and `SCHWAB_REDIRECT_URI`.
2. Complete the authorization-code flow and store the refresh token in `SCHWAB_REFRESH_TOKEN`. Do not commit tokens.
3. Call the account-numbers endpoint and store `SCHWAB_ACCOUNT_HASH`.
4. Implement token refresh, then map account, position, quote, bar, submit, and cancel calls onto the Schwab Trader API.
5. Keep a paper or sandbox check in front of live order routing, the same way Alpaca live trading is gated.

Until those steps are done, every Schwab trading method raises `SchwabNotConfigured`.

## Tests

```bash
pytest
```

The suite covers signal generation, mean reversion, dual momentum, v4 canary rotation, margin financing, defensive rotation, the core trend floor, the ETF universes, indicator-cache equivalence, parallel sweep jobs, no-lookahead guarantees, risk limits, kill-switch behavior, router logic, simulated execution, and the live-trading safety guard.

## Caveats

- The default universe is today's liquid winners. That is survivorship bias. Use `--universe etf` for the long-lived fund book, `--strategy v3` for the dual-momentum ETF book, or `--strategy v4` for the adaptive rotation book.
- Yahoo adjusted prices are used for research continuity. Live Alpaca fills will differ.
- Walk-forward selects parameters on each train window. Full-sample default-parameter metrics are not out-of-sample.
- Costs, gaps, and borrow are simplified. The v4 vol-targeted mode models margin interest; paper fills are not live fills.
- A smaller drawdown than SPY, or a higher full-sample Sharpe than SPY, is not the same as beating SPY on both CAGR and Sharpe out of sample.

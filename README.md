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
  M --> RT[Signal router]
  R --> RT
  G --> RT
  D --> RT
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
| `tradecore.signals` | Momentum, mean reversion, regime, and dual-momentum modules behind a registry |
| `tradecore.router` | Ranks sleeves, applies the regime filter, and holds a core index floor. v3 uses the tactical rotation router |
| `tradecore.risk` | ATR sizing, exposure caps, trailing stops, and the drawdown kill-switch. v3 sizes to inverse-vol weights and skips daily ATR stops |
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

# Full stress suite: walk-forward, costs, parameter sweep, Monte Carlo
python -m tradecore stress-test
python -m tradecore stress-test --universe etf --report-stem v2_etf_stress
python -m tradecore stress-test --strategy v3 --report-stem v3_stress

# Paper / dry-run
python -m tradecore paper-run --dry-run
python -m tradecore paper-run --universe etf --dry-run
python -m tradecore paper-run --strategy v3 --dry-run

# Local dashboard
python -m tradecore dashboard --host 127.0.0.1 --port 8000
```

Useful flags: `--config`, `--universe`, `--strategy`, `--start`, `--end`, `--slippage-bps`, `--skip-sweep`, `--report-stem`, `--workers`.

Stress sweeps precompute indicator matrices once per backtest and run walk-forward, cost, and parameter jobs in a process pool. `--workers 0` or omitting `--workers` uses every CPU.

## Strategy and risk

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

The ETF universes use long-lived funds so the test does not depend on today's single-stock winners.

## Results: v1 vs v2 vs v3 vs SPY

Yahoo adjusted daily bars. v1 and v2 full-sample tests run from 2018-11-14 through 2026-12-22, with walk-forward stitched from 2021-11-16 to 2026-11-23. v3 starts history in 2017 so the 252-day lookback is warm; full-sample trading runs from 2018-01-16 through 2026-12-21, and walk-forward stitches from 2021-01-15 to 2026-01-22. Costs are 5 bp slippage and 0.5 bp commission. Full detail is in [`reports/latest_stress_test.md`](reports/latest_stress_test.md).

The v2 ETF stress suite previously took about 70 minutes. After indicator precompute and parallel sweeps it finished in 145 seconds.

### Full sample

| Metric | v1 default | v2 default | v2 ETF | v3 ETF | SPY |
| --- | ---: | ---: | ---: | ---: | ---: |
| CAGR | 12.47% | 10.60% | 4.99% | 8.10% | 14.81% |
| Sharpe | 0.81 | 0.76 | 0.54 | 0.63 | 0.81 |
| Max drawdown | -18.54% | -17.52% | -16.32% | -16.63% | -33.72% |
| Total return | 158.24% | 125.66% | 48.16% | 100.09% | 204.97% |

SPY in this table is the v1/v2 window. On the v3 window, SPY CAGR was 13.23%.

### Walk-forward out of sample

| Metric | v1 default | v2 default | v2 ETF | v3 ETF | SPY |
| --- | ---: | ---: | ---: | ---: | ---: |
| CAGR | 7.30% | 7.00% | 2.13% | 9.11% | 10.48% |
| Sharpe | 0.50 | 0.54 | 0.26 | 0.72 | 0.66 |
| Max drawdown | -17.80% | -18.43% | -17.03% | -13.98% | -24.50% |
| Total return | 42.18% | 40.24% | 11.12% | 54.61% | 64.56% |

SPY in this table is the v1/v2 walk-forward window. On the v3 walk-forward window, SPY CAGR was 14.47%.

v3 beat v2 ETF on the unbiased fund universe and still trailed SPY on CAGR in both the full sample and the walk-forward stitch. Drawdown stayed smaller than SPY. v2 did not beat v1 or SPY on CAGR.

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

The suite covers signal generation, mean reversion, dual momentum, defensive rotation, the core trend floor, the ETF universes, indicator-cache equivalence, parallel sweep jobs, no-lookahead guarantees, risk limits, kill-switch behavior, router logic, simulated execution, and the live-trading safety guard.

## Caveats

- The default universe is today's liquid winners. That is survivorship bias. Use `--universe etf` for the long-lived fund book, or `--strategy v3` for the dual-momentum ETF book that includes SHY.
- Yahoo adjusted prices are used for research continuity. Live Alpaca fills will differ.
- Walk-forward selects parameters on each train window. Full-sample default-parameter metrics are not out-of-sample.
- Costs, gaps, and borrow are simplified. Paper fills are not live fills.
- A smaller drawdown than SPY is not the same as a higher CAGR than SPY.

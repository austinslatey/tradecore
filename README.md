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
  M --> RT[Signal router]
  R --> RT
  G --> RT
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
| `tradecore.signals` | Momentum, mean reversion, and regime modules behind a registry |
| `tradecore.router` | Ranks sleeves, applies the regime filter, and holds a core index floor |
| `tradecore.risk` | ATR sizing, exposure caps, trailing stops, and the drawdown kill-switch |
| `tradecore.brokers` | `BrokerInterface`, paper-first Alpaca adapter, Schwab scaffold, simulator |
| `tradecore.backtest` | No-lookahead engine, walk-forward, cost and parameter sweeps, Monte Carlo |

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

# Full stress suite: walk-forward, costs, parameter sweep, Monte Carlo
python -m tradecore stress-test
python -m tradecore stress-test --universe etf --report-stem v2_etf_stress

# Paper / dry-run
python -m tradecore paper-run --dry-run
python -m tradecore paper-run --universe etf --dry-run

# Local dashboard
python -m tradecore dashboard --host 127.0.0.1 --port 8000
```

Useful flags: `--config`, `--universe`, `--start`, `--end`, `--slippage-bps`, `--skip-sweep`, `--report-stem`.

## Strategy and risk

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

The ETF universe uses long-lived funds so the test does not depend on today's single-stock winners.

## Results: v1 vs v2 vs SPY

Yahoo adjusted daily bars, 2018-11-14 through 2026-12-22 for full-sample tests. Walk-forward is five windows stitched from 2021-11-16 to 2026-11-23. Costs are 5 bp slippage and 0.5 bp commission. Full detail is in [`reports/latest_stress_test.md`](reports/latest_stress_test.md).

### Full sample

| Metric | v1 default | v2 default | v2 ETF | SPY |
| --- | ---: | ---: | ---: | ---: |
| CAGR | 12.47% | 10.60% | 4.99% | 14.81% |
| Sharpe | 0.81 | 0.76 | 0.54 | 0.81 |
| Max drawdown | -18.54% | -17.52% | -16.32% | -33.72% |
| Total return | 158.24% | 125.66% | 48.16% | 204.97% |

### Walk-forward out of sample

| Metric | v1 default | v2 default | v2 ETF | SPY |
| --- | ---: | ---: | ---: | ---: |
| CAGR | 7.30% | 7.00% | 2.13% | 10.48% |
| Sharpe | 0.50 | 0.54 | 0.26 | 0.66 |
| Max drawdown | -17.80% | -18.43% | -17.03% | -24.50% |
| Total return | 42.18% | 40.24% | 11.12% | 64.56% |

v2 did not beat v1 or SPY on CAGR. It kept a smaller drawdown than SPY. The ETF-only book shows that much of the default-universe result depended on single-stock survivors. The v1 weak window from 2024-11 to 2025-11 improved from -2.70% to +4.93% in v2 default, and still lagged SPY.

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

The suite covers signal generation, mean reversion, the core trend floor, the ETF universe, no-lookahead guarantees, risk limits, kill-switch behavior, router logic, simulated execution, and the live-trading safety guard.

## Caveats

- The default universe is today's liquid winners. That is survivorship bias. Use `--universe etf` for the long-lived fund book.
- Yahoo adjusted prices are used for research continuity. Live Alpaca fills will differ.
- Walk-forward selects parameters on each train window. Full-sample default-parameter metrics are not out-of-sample.
- Costs, gaps, and borrow are simplified. Paper fills are not live fills.
- A smaller drawdown than SPY is not the same as a higher CAGR than SPY.

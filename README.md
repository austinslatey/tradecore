# TradeCore

Lean automated trading engine and walk-forward stress-testing suite for liquid US equities and ETFs.

TradeCore is built for **Alpaca Paper Trading first**. Live order routing is blocked unless you explicitly disable paper mode and acknowledge live trading. A Schwab adapter is scaffolded behind the same broker interface and fails closed until OAuth credentials are wired.

This is research and paper-trading software. It is not investment advice, and historical results do not guarantee future returns.

## What it does

- Configurable universe of ultra-liquid US names (default: SPY, QQQ, IWM, TLT, GLD, XLE, XLF, XLK, SMH, NVDA, AAPL, MSFT, META, AMZN, AMD).
- Offline historical data via `yfinance` with local parquet/CSV cache. No paid API key is required for backtests.
- Alpaca market data and paper brokerage via `alpaca-py`.
- Two evidence-backed signal modules:
  - **Momentum / breakout**: multi-horizon trend, prior-high breakout, relative strength vs SPY, volume confirmation.
  - **Volatility / regime**: SPY trend plus realized volatility / ATR state. Risk-off moves the book to cash; choppy regimes cut exposure.
- Central router, ATR position sizing, hard portfolio limits, trailing stops, and a drawdown kill-switch.
- Honest backtests: signals on bar `t` close, fills at bar `t+1` open, configurable slippage and commissions.
- Walk-forward out-of-sample validation, parameter sweep, cost sensitivity, and Monte Carlo trade resampling.
- Local FastAPI dashboard. Nothing is published as a hosted app.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

Edit `.env` with Alpaca **paper** keys from [Alpaca Paper Trading](https://app.alpaca.markets/paper/dashboard/overview).

```bash
ALPACA_API_KEY=...
ALPACA_SECRET_KEY=...
ALPACA_PAPER=true
```

Live trading stays blocked unless both of these are set:

```bash
ALPACA_PAPER=false
ALPACA_LIVE_ACK=I_UNDERSTAND_LIVE_TRADING
```

Do not set those unless you intend to trade real capital.

## CLI

```bash
# Historical backtest vs SPY buy-and-hold
python -m tradecore backtest

# Walk-forward, cost sensitivity, parameter sweep, Monte Carlo
python -m tradecore stress-test

# One paper/dry-run cycle. Uses SimulatedBroker if keys are missing or --dry-run is set.
python -m tradecore paper-run --dry-run

# Local dashboard (reads runs/)
python -m tradecore dashboard
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) after a backtest or paper run.

## Design notes

| Layer | Role |
| --- | --- |
| `tradecore.data` | `DataProvider` with Yahoo cache and Alpaca market data |
| `tradecore.signals` | Registry of signal modules (`momentum`, `regime`) |
| `tradecore.router` | Rank, regime filter, conflict resolution, target weights |
| `tradecore.risk` | ATR sizing, max positions / allocation / gross exposure, stops, kill-switch |
| `tradecore.brokers` | `BrokerInterface`, `AlpacaBroker`, `SchwabBroker` scaffold, `SimulatedBroker` |
| `tradecore.backtest` | No-lookahead engine, metrics, walk-forward, sweeps, Monte Carlo |

Execution telemetry records order latency, fill slippage versus the decision price, fees, and structured trade logs.

### No-lookahead rule

Indicators at the close of session `t` may use bars through `t`. Breakout highs use the prior window and exclude the current bar. Orders generated at `t` close fill at the next session open. Stops use the next session range; a gap through the stop fills at the open.

### Kill-switch

New entries halt when the daily loss or peak-to-trough drawdown breaches the configured thresholds. A drawdown halt that leaves the book in cash would otherwise never recover, because equity stays flat at the halt level. After `drawdown_cooldown_bars` sessions the engine rebases the peak and resumes. Daily-loss halts expire on the next session.

### Schwab

`SchwabBroker` implements `BrokerInterface` and raises `SchwabNotConfigured` on every trading call. See the module docstring for the OAuth and account-hash steps required before that adapter can be enabled.

## Tests

```bash
pytest
```

The suite covers signal generation, no-lookahead guarantees, risk limits, kill-switch behavior, router logic, simulated execution, and the live-trading safety guard.

## Latest research results

The unvarnished full-sample, walk-forward, cost, sensitivity, and Monte Carlo numbers are in [`reports/latest_stress_test.md`](reports/latest_stress_test.md). On 2018-11-14 through 2026-12-22 the default strategy returned 12.47% CAGR versus 14.81% for SPY, with a -18.54% max drawdown versus -33.72% for SPY. Walk-forward out-of-sample CAGR was 7.30% versus 10.48% for SPY over the same dates.

## Caveats

- The default universe is today's liquid winners. That is survivorship bias.
- Yahoo adjusted prices are used for research continuity; live Alpaca fills will differ.
- Walk-forward selects parameters on each train window. Full-sample metrics with default parameters are not out-of-sample.
- Costs, gaps, and borrow are simplified. Paper fills are not live fills.
- A strategy can beat SPY on drawdown and still lag SPY on CAGR in a long equity bull market.

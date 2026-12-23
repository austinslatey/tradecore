from __future__ import annotations

import pandas as pd

from tradecore.backtest.metrics import compute_metrics, max_drawdown
from tradecore.backtest.montecarlo import monte_carlo_trades
from tradecore.types import TradeRecord
from datetime import datetime


def test_max_drawdown_and_metrics():
    idx = pd.bdate_range("2022-01-03", periods=6)
    equity = pd.Series([100, 110, 105, 90, 95, 120], index=idx, dtype=float)
    bench = pd.Series([100, 101, 102, 103, 104, 105], index=idx, dtype=float)
    assert max_drawdown(equity) == (90 / 110) - 1
    trades = [
        TradeRecord("SPY", datetime(2022, 1, 3), datetime(2022, 1, 5), 1, 100, 110, 10, 0.10, 2, "exit"),
        TradeRecord("SPY", datetime(2022, 1, 6), datetime(2022, 1, 10), 1, 110, 100, -10, -0.09, 2, "stop"),
    ]
    m = compute_metrics(equity, bench, trades, traded_notional=200, slippage_drag=1.5)
    assert m["n_trades"] == 2
    assert m["win_rate"] == 0.5
    assert m["profit_factor"] == 1.0
    assert "benchmark_cagr" in m


def test_monte_carlo_reproducible():
    trades = [
        TradeRecord("SPY", datetime(2022, 1, 3), datetime(2022, 1, 5), 1, 100, 110, 50, 0.10, 2, "exit"),
        TradeRecord("QQQ", datetime(2022, 1, 6), datetime(2022, 1, 10), 1, 110, 100, -40, -0.09, 2, "stop"),
        TradeRecord("IWM", datetime(2022, 1, 11), datetime(2022, 1, 14), 1, 50, 55, 20, 0.10, 3, "exit"),
    ]
    a = monte_carlo_trades(trades, 10_000, n_sims=200, seed=1)
    b = monte_carlo_trades(trades, 10_000, n_sims=200, seed=1)
    assert a == b
    assert a["n_trades"] == 3
    assert a["max_drawdown_p05"] <= a["max_drawdown_p50"] <= a["max_drawdown_p95"]

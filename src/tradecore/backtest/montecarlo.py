"""Monte Carlo trade-return resampling and drawdown distribution."""

from __future__ import annotations

from typing import Any

import numpy as np

from tradecore.types import TradeRecord


def monte_carlo_trades(
    trades: list[TradeRecord],
    initial_cash: float,
    n_sims: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    if not trades:
        return {
            "n_sims": n_sims,
            "n_trades": 0,
            "max_drawdown_p05": 0.0,
            "max_drawdown_p50": 0.0,
            "max_drawdown_p95": 0.0,
            "terminal_p05": initial_cash,
            "terminal_p50": initial_cash,
            "terminal_p95": initial_cash,
            "prob_loss": 0.0,
        }

    rng = np.random.default_rng(seed)
    rets = np.array([t.return_pct for t in trades], dtype=float)
    # Convert per-trade returns into an equity path assuming sequential
    # full-capital compounding of trade returns is too aggressive; instead
    # apply each trade's PnL scaled to the original capital fraction implied
    # by pnl / initial_cash. This preserves the realized dollar risk.
    pnls = np.array([t.pnl for t in trades], dtype=float)

    max_dds = np.empty(n_sims)
    terminals = np.empty(n_sims)
    for i in range(n_sims):
        sample = rng.choice(pnls, size=len(pnls), replace=True)
        equity = initial_cash + np.cumsum(sample)
        equity = np.concatenate([[initial_cash], equity])
        peak = np.maximum.accumulate(equity)
        dd = equity / np.maximum(peak, 1e-9) - 1.0
        max_dds[i] = dd.min()
        terminals[i] = equity[-1]

    return {
        "n_sims": n_sims,
        "n_trades": len(trades),
        "max_drawdown_p05": float(np.quantile(max_dds, 0.05)),
        "max_drawdown_p50": float(np.quantile(max_dds, 0.50)),
        "max_drawdown_p95": float(np.quantile(max_dds, 0.95)),
        "terminal_p05": float(np.quantile(terminals, 0.05)),
        "terminal_p50": float(np.quantile(terminals, 0.50)),
        "terminal_p95": float(np.quantile(terminals, 0.95)),
        "prob_loss": float(np.mean(terminals < initial_cash)),
        "mean_trade_return": float(rets.mean()),
        "note": "Trades resampled with replacement; path uses realized dollar PnL.",
    }

"""Performance metrics versus a buy-and-hold benchmark."""

from __future__ import annotations

from typing import Any, Optional

import numpy as np
import pandas as pd

from tradecore.types import TradeRecord


def _ann_factor(timeframe: str) -> float:
    return {"1d": 252.0, "1h": 252.0 * 6.5, "1wk": 52.0}.get(timeframe, 252.0)


def max_drawdown(equity: pd.Series) -> float:
    if equity.empty:
        return 0.0
    peak = equity.cummax()
    dd = equity / peak - 1.0
    return float(dd.min())


def cagr(equity: pd.Series, timeframe: str = "1d") -> float:
    if len(equity) < 2 or equity.iloc[0] <= 0:
        return 0.0
    n = len(equity) - 1
    years = n / _ann_factor(timeframe)
    if years <= 0:
        return 0.0
    return float((equity.iloc[-1] / equity.iloc[0]) ** (1.0 / years) - 1.0)


def sharpe(returns: pd.Series, timeframe: str = "1d") -> float:
    if returns.std(ddof=0) == 0 or returns.empty:
        return 0.0
    return float(np.sqrt(_ann_factor(timeframe)) * returns.mean() / returns.std(ddof=0))


def sortino(returns: pd.Series, timeframe: str = "1d") -> float:
    downside = returns[returns < 0]
    if downside.empty or downside.std(ddof=0) == 0:
        return 0.0
    return float(np.sqrt(_ann_factor(timeframe)) * returns.mean() / downside.std(ddof=0))


def calmar(equity: pd.Series, timeframe: str = "1d") -> float:
    dd = abs(max_drawdown(equity))
    if dd == 0:
        return 0.0
    return float(cagr(equity, timeframe) / dd)


def win_rate(trades: list[TradeRecord]) -> float:
    if not trades:
        return 0.0
    wins = sum(1 for t in trades if t.pnl > 0)
    return wins / len(trades)


def profit_factor(trades: list[TradeRecord]) -> float:
    gains = sum(t.pnl for t in trades if t.pnl > 0)
    losses = -sum(t.pnl for t in trades if t.pnl < 0)
    if losses == 0:
        return float("inf") if gains > 0 else 0.0
    return float(gains / losses)


def turnover(equity: pd.Series, traded_notional: float) -> float:
    if equity.empty or equity.mean() == 0:
        return 0.0
    # Two-sided turnover relative to average equity, annualized approximately
    # by the sample length in years.
    years = max((len(equity) - 1) / 252.0, 1e-9)
    return float((traded_notional / equity.mean()) / years)


def compute_metrics(
    equity: pd.Series,
    benchmark: pd.Series,
    trades: list[TradeRecord],
    traded_notional: float,
    slippage_drag: float,
    timeframe: str = "1d",
    extra: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    equity = equity.dropna()
    benchmark = benchmark.reindex(equity.index).ffill().dropna()
    rets = equity.pct_change().dropna()
    b_rets = benchmark.pct_change().dropna()
    aligned = pd.concat([rets, b_rets], axis=1, join="inner")
    aligned.columns = ["strategy", "benchmark"]

    metrics = {
        "start": str(equity.index[0].date()) if len(equity) else None,
        "end": str(equity.index[-1].date()) if len(equity) else None,
        "final_equity": float(equity.iloc[-1]) if len(equity) else 0.0,
        "cagr": cagr(equity, timeframe),
        "sharpe": sharpe(rets, timeframe),
        "sortino": sortino(rets, timeframe),
        "max_drawdown": max_drawdown(equity),
        "calmar": calmar(equity, timeframe),
        "win_rate": win_rate(trades),
        "profit_factor": profit_factor(trades),
        "n_trades": len(trades),
        "turnover": turnover(equity, traded_notional),
        "slippage_drag": float(slippage_drag),
        "total_return": float(equity.iloc[-1] / equity.iloc[0] - 1.0) if len(equity) else 0.0,
        "benchmark_cagr": cagr(benchmark, timeframe) if len(benchmark) else 0.0,
        "benchmark_sharpe": sharpe(b_rets, timeframe) if len(b_rets) else 0.0,
        "benchmark_sortino": sortino(b_rets, timeframe) if len(b_rets) else 0.0,
        "benchmark_max_drawdown": max_drawdown(benchmark) if len(benchmark) else 0.0,
        "benchmark_calmar": calmar(benchmark, timeframe) if len(benchmark) else 0.0,
        "benchmark_total_return": float(benchmark.iloc[-1] / benchmark.iloc[0] - 1.0) if len(benchmark) else 0.0,
        "excess_cagr": 0.0,
        "correlation_to_benchmark": float(aligned["strategy"].corr(aligned["benchmark"])) if len(aligned) > 2 else 0.0,
    }
    metrics["excess_cagr"] = metrics["cagr"] - metrics["benchmark_cagr"]
    if extra:
        metrics.update(extra)
    return metrics

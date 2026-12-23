"""Walk-forward out-of-sample validation."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pandas as pd

from tradecore.backtest.engine import BacktestEngine, BacktestResult
from tradecore.backtest.metrics import compute_metrics
from tradecore.config import EngineConfig


PARAM_GRID = [
    {"atr_stop_mult": 2.5, "breakout_lookback": 20, "risk_per_trade": 0.015},
    {"atr_stop_mult": 3.0, "breakout_lookback": 20, "risk_per_trade": 0.015},
    {"atr_stop_mult": 3.5, "breakout_lookback": 20, "risk_per_trade": 0.015},
    {"atr_stop_mult": 3.0, "breakout_lookback": 15, "risk_per_trade": 0.010},
    {"atr_stop_mult": 3.0, "breakout_lookback": 30, "risk_per_trade": 0.020},
]


def _apply_params(cfg: EngineConfig, params: dict[str, Any]) -> EngineConfig:
    out = deepcopy(cfg)
    if "atr_stop_mult" in params:
        out.risk.atr_stop_mult = float(params["atr_stop_mult"])
        # Keep the trail at least as wide as the initial stop, and preserve the
        # configured extra trail width so winners are not clipped by the grid.
        extra = max(out.risk.trail_atr_mult - out.risk.atr_stop_mult, 0.5)
        out.risk.trail_atr_mult = float(params["atr_stop_mult"]) + extra
    if "risk_per_trade" in params:
        out.risk.risk_per_trade = float(params["risk_per_trade"])
    if "breakout_lookback" in params:
        out.signals.momentum.breakout_lookback = int(params["breakout_lookback"])
    if "slippage_bps" in params:
        out.costs.slippage_bps = float(params["slippage_bps"])
    return out


def walk_forward(cfg: EngineConfig, bars: dict[str, pd.DataFrame]) -> dict[str, Any]:
    wf = cfg.walk_forward
    # Use the benchmark calendar as the master clock.
    bench = cfg.universe.benchmark if cfg.universe else "SPY"
    calendar = bars[bench].index.sort_values()
    warmup = cfg.backtest.warmup_bars
    windows = []
    oos_equity_parts: list[pd.Series] = []
    oos_trades = []

    start_i = warmup
    while True:
        train_start = 0 if wf.expanding else start_i
        train_end = start_i + wf.train_bars
        test_end = train_end + wf.test_bars
        if test_end > len(calendar):
            break
        train_slice_start = calendar[train_start]
        train_slice_end = calendar[train_end - 1]
        test_slice_start = calendar[train_end]
        test_slice_end = calendar[min(test_end, len(calendar)) - 1]

        best_params = PARAM_GRID[0]
        best_score = float("-inf")
        train_scores = []
        for params in PARAM_GRID:
            trial_cfg = _apply_params(cfg, params)
            engine = BacktestEngine(trial_cfg)
            # Include warmup history before the train window so indicators exist.
            result = engine.run(
                bars,
                start=str(calendar[max(train_start, 0)].date()),
                end=str(train_slice_end.date()),
                record_signals=False,
            )
            score = float(result.metrics.get(wf.metric, result.metrics["sharpe"]))
            train_scores.append({"params": params, "score": score, "metrics": result.metrics})
            if score > best_score:
                best_score = score
                best_params = params

        test_cfg = _apply_params(cfg, best_params)
        test_engine = BacktestEngine(test_cfg)
        oos = test_engine.run(
            bars,
            start=str(test_slice_start.date()),
            end=str(test_slice_end.date()),
            record_signals=False,
        )
        windows.append(
            {
                "train_start": str(pd.Timestamp(train_slice_start).date()),
                "train_end": str(pd.Timestamp(train_slice_end).date()),
                "test_start": str(pd.Timestamp(test_slice_start).date()),
                "test_end": str(pd.Timestamp(test_slice_end).date()),
                "best_params": best_params,
                "train_score": best_score,
                "train_grid": train_scores,
                "oos_metrics": oos.metrics,
            }
        )
        oos_equity_parts.append(oos.equity)
        oos_trades.extend(oos.trades)
        start_i += wf.step_bars

    if not oos_equity_parts:
        raise ValueError("Walk-forward produced no windows; extend history or shrink train/test sizes")

    # Stitch OOS equity by chaining window returns onto the initial cash.
    stitched = []
    level = cfg.initial_cash
    for part in oos_equity_parts:
        rets = part.pct_change().fillna(0.0)
        path = level * (1.0 + rets).cumprod()
        stitched.append(path)
        level = float(path.iloc[-1])
    equity = pd.concat(stitched)
    equity = equity[~equity.index.duplicated(keep="last")].sort_index()

    bench_px = bars[bench]["close"].reindex(equity.index).ffill()
    benchmark = cfg.initial_cash * (bench_px / bench_px.iloc[0])
    metrics = compute_metrics(
        equity=equity,
        benchmark=benchmark,
        trades=oos_trades,
        traded_notional=0.0,
        slippage_drag=0.0,
        timeframe=cfg.timeframe,
        extra={"windows": len(windows), "kind": "walk_forward_oos"},
    )
    return {
        "windows": windows,
        "equity": equity,
        "benchmark": benchmark,
        "metrics": metrics,
        "n_trades": len(oos_trades),
    }

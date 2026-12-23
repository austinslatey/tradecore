"""Walk-forward out-of-sample validation."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Optional

import pandas as pd

from tradecore.backtest.metrics import compute_metrics
from tradecore.backtest.parallel import default_workers, make_job, map_backtests
from tradecore.config import EngineConfig, is_v4_strategy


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
    if "top_k" in params:
        if is_v4_strategy(out.strategy):
            out.signals.adaptive.top_k = int(params["top_k"])
        else:
            out.signals.dual_momentum.top_k = int(params["top_k"])
        out.router.max_candidates = int(params["top_k"])
    if "rebalance" in params:
        if is_v4_strategy(out.strategy):
            out.signals.adaptive.rebalance = str(params["rebalance"])
        else:
            out.signals.dual_momentum.rebalance = str(params["rebalance"])
    return out


V3_PARAM_GRID = [
    {"top_k": 3, "rebalance": "monthly"},
    {"top_k": 4, "rebalance": "monthly"},
    {"top_k": 3, "rebalance": "weekly"},
    {"top_k": 4, "rebalance": "weekly"},
]

V4_PARAM_GRID = [
    {"top_k": 2, "rebalance": "monthly"},
    {"top_k": 3, "rebalance": "monthly"},
    {"top_k": 2, "rebalance": "weekly"},
    {"top_k": 3, "rebalance": "weekly"},
]


def param_grid_for(cfg: EngineConfig) -> list[dict[str, Any]]:
    if is_v4_strategy(cfg.strategy):
        return V4_PARAM_GRID
    if str(cfg.strategy).lower() == "v3":
        return V3_PARAM_GRID
    return PARAM_GRID


def _window_specs(cfg: EngineConfig, bars: dict[str, pd.DataFrame]) -> list[dict[str, Any]]:
    wf = cfg.walk_forward
    bench = cfg.universe.benchmark if cfg.universe else "SPY"
    calendar = bars[bench].index.sort_values()
    warmup = cfg.backtest.warmup_bars
    windows = []
    start_i = warmup
    while True:
        train_start = 0 if wf.expanding else start_i
        train_end = start_i + wf.train_bars
        test_end = train_end + wf.test_bars
        if test_end > len(calendar):
            break
        windows.append(
            {
                "train_start": calendar[train_start],
                "train_end": calendar[train_end - 1],
                "test_start": calendar[train_end],
                "test_end": calendar[min(test_end, len(calendar)) - 1],
                "train_start_i": train_start,
            }
        )
        start_i += wf.step_bars
    return windows


def walk_forward(
    cfg: EngineConfig,
    bars: dict[str, pd.DataFrame],
    workers: Optional[int] = None,
    param_grid: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    wf = cfg.walk_forward
    bench = cfg.universe.benchmark if cfg.universe else "SPY"
    grid = param_grid or param_grid_for(cfg)
    n_workers = default_workers(workers if workers is not None else cfg.backtest.workers)
    specs = _window_specs(cfg, bars)
    if not specs:
        raise ValueError("Walk-forward produced no windows; extend history or shrink train/test sizes")

    train_jobs = []
    for w_i, spec in enumerate(specs):
        for p_i, params in enumerate(grid):
            trial_cfg = _apply_params(cfg, params)
            train_jobs.append(
                make_job(
                    trial_cfg,
                    bars,
                    job_id=(w_i, p_i),
                    start=str(pd.Timestamp(spec["train_start"]).date()),
                    end=str(pd.Timestamp(spec["train_end"]).date()),
                    params=params,
                    return_path=False,
                )
            )
    train_results = map_backtests(train_jobs, workers=n_workers)
    by_window: dict[int, list[dict[str, Any]]] = {i: [] for i in range(len(specs))}
    for row in train_results:
        w_i, _p_i = row["id"]
        by_window[w_i].append(row)

    test_jobs = []
    chosen: list[dict[str, Any]] = []
    for w_i, spec in enumerate(specs):
        scored = []
        best_params = grid[0]
        best_score = float("-inf")
        # Preserve grid order so ties keep the first listed parameter set.
        ordered = sorted(by_window[w_i], key=lambda r: r["id"][1])
        for row in ordered:
            score = float(row["metrics"].get(wf.metric, row["metrics"]["sharpe"]))
            scored.append({"params": row["params"], "score": score, "metrics": row["metrics"]})
            if score > best_score:
                best_score = score
                best_params = row["params"]
        chosen.append({"best_params": best_params, "best_score": best_score, "train_grid": scored})
        test_cfg = _apply_params(cfg, best_params)
        test_jobs.append(
            make_job(
                test_cfg,
                bars,
                job_id=w_i,
                start=str(pd.Timestamp(spec["test_start"]).date()),
                end=str(pd.Timestamp(spec["test_end"]).date()),
                params=best_params,
                return_path=True,
            )
        )
    test_results = {row["id"]: row for row in map_backtests(test_jobs, workers=n_workers)}

    windows = []
    oos_equity_parts: list[pd.Series] = []
    oos_trades = []
    for w_i, spec in enumerate(specs):
        oos = test_results[w_i]
        windows.append(
            {
                "train_start": str(pd.Timestamp(spec["train_start"]).date()),
                "train_end": str(pd.Timestamp(spec["train_end"]).date()),
                "test_start": str(pd.Timestamp(spec["test_start"]).date()),
                "test_end": str(pd.Timestamp(spec["test_end"]).date()),
                "best_params": chosen[w_i]["best_params"],
                "train_score": chosen[w_i]["best_score"],
                "train_grid": chosen[w_i]["train_grid"],
                "oos_metrics": oos["metrics"],
            }
        )
        oos_equity_parts.append(oos["equity"])
        oos_trades.extend(oos["trades"])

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

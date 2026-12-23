"""Parameter sensitivity and transaction-cost sweeps."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Optional

import pandas as pd

from tradecore.backtest.parallel import default_workers, make_job, map_backtests
from tradecore.backtest.walkforward import _apply_params
from tradecore.config import EngineConfig, is_v4_strategy


def parameter_sweep(
    cfg: EngineConfig,
    bars: dict[str, pd.DataFrame],
    workers: Optional[int] = None,
) -> list[dict[str, Any]]:
    jobs = []
    order = []
    if str(cfg.strategy).lower() == "v3" or is_v4_strategy(cfg.strategy):
        combos = [{"top_k": k, "rebalance": freq} for k in cfg.sensitivity.top_k for freq in cfg.sensitivity.rebalance]
    else:
        combos = []
        for atr_mult in cfg.sensitivity.atr_stop_mult:
            for risk in cfg.sensitivity.risk_per_trade:
                for brk in cfg.sensitivity.breakout_lookback:
                    combos.append(
                        {
                            "atr_stop_mult": atr_mult,
                            "risk_per_trade": risk,
                            "breakout_lookback": brk,
                        }
                    )
    for params in combos:
        trial = _apply_params(cfg, params)
        jobs.append(make_job(trial, bars, job_id=len(jobs), params=params))
        order.append(params)
    n_workers = default_workers(workers if workers is not None else cfg.backtest.workers)
    results = {row["id"]: row for row in map_backtests(jobs, workers=n_workers)}
    return [{"params": order[i], "metrics": results[i]["metrics"]} for i in range(len(order))]


def cost_sensitivity(
    cfg: EngineConfig,
    bars: dict[str, pd.DataFrame],
    workers: Optional[int] = None,
) -> list[dict[str, Any]]:
    jobs = []
    for i, bps in enumerate(cfg.sensitivity.slippage_bps):
        trial = deepcopy(cfg)
        trial.costs.slippage_bps = float(bps)
        jobs.append(make_job(trial, bars, job_id=i, params={"slippage_bps": bps}))
    n_workers = default_workers(workers if workers is not None else cfg.backtest.workers)
    results = {row["id"]: row for row in map_backtests(jobs, workers=n_workers)}
    rows: list[dict[str, Any]] = []
    for i, bps in enumerate(cfg.sensitivity.slippage_bps):
        metrics = results[i]["metrics"]
        rows.append(
            {
                "slippage_bps": bps,
                "metrics": metrics,
                "slippage_drag": metrics.get("slippage_drag"),
            }
        )
    return rows

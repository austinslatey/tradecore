"""Parameter sensitivity and transaction-cost sweeps."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pandas as pd

from tradecore.backtest.engine import BacktestEngine
from tradecore.backtest.walkforward import _apply_params
from tradecore.config import EngineConfig


def parameter_sweep(cfg: EngineConfig, bars: dict[str, pd.DataFrame]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for atr_mult in cfg.sensitivity.atr_stop_mult:
        for risk in cfg.sensitivity.risk_per_trade:
            for brk in cfg.sensitivity.breakout_lookback:
                params = {
                    "atr_stop_mult": atr_mult,
                    "risk_per_trade": risk,
                    "breakout_lookback": brk,
                }
                trial = _apply_params(cfg, params)
                result = BacktestEngine(trial).run(bars, record_signals=False)
                rows.append({"params": params, "metrics": result.metrics})
    return rows


def cost_sensitivity(cfg: EngineConfig, bars: dict[str, pd.DataFrame]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for bps in cfg.sensitivity.slippage_bps:
        trial = deepcopy(cfg)
        trial.costs.slippage_bps = float(bps)
        result = BacktestEngine(trial).run(bars, record_signals=False)
        rows.append(
            {
                "slippage_bps": bps,
                "metrics": result.metrics,
                "slippage_drag": result.metrics.get("slippage_drag"),
            }
        )
    return rows

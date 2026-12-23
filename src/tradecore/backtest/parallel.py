"""Parallel backtest jobs for walk-forward, cost, and parameter sweeps."""

from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor
from typing import Any, Optional

import pandas as pd

from tradecore.backtest.engine import BacktestEngine
from tradecore.config import EngineConfig


def default_workers(requested: Optional[int] = None) -> int:
    if requested is not None and requested > 0:
        return int(requested)
    return max(1, os.cpu_count() or 1)


def execute_backtest_job(job: dict[str, Any]) -> dict[str, Any]:
    """Run one backtest. Top-level so ProcessPoolExecutor can pickle it."""
    cfg = EngineConfig.model_validate(job["cfg"])
    result = BacktestEngine(cfg).run(
        job["bars"],
        start=job.get("start"),
        end=job.get("end"),
        record_signals=bool(job.get("record_signals", False)),
    )
    payload: dict[str, Any] = {
        "id": job.get("id"),
        "metrics": result.metrics,
        "params": job.get("params"),
    }
    if job.get("return_path", False):
        payload["equity"] = result.equity
        payload["benchmark"] = result.benchmark
        payload["trades"] = result.trades
    return payload


def map_backtests(
    jobs: list[dict[str, Any]],
    workers: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Run independent backtests, in parallel when more than one worker is available."""
    if not jobs:
        return []
    n_workers = default_workers(workers)
    if n_workers <= 1 or len(jobs) == 1:
        return [execute_backtest_job(job) for job in jobs]
    with ProcessPoolExecutor(max_workers=min(n_workers, len(jobs))) as pool:
        return list(pool.map(execute_backtest_job, jobs, chunksize=1))


def make_job(
    cfg: EngineConfig,
    bars: dict[str, pd.DataFrame],
    *,
    job_id: Any = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    params: Optional[dict[str, Any]] = None,
    return_path: bool = False,
    record_signals: bool = False,
) -> dict[str, Any]:
    return {
        "id": job_id,
        "cfg": cfg.model_dump(),
        "bars": bars,
        "start": start,
        "end": end,
        "params": params,
        "return_path": return_path,
        "record_signals": record_signals,
    }

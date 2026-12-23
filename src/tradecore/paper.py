"""Paper-trading / dry-run loop using the same signal, router, and risk path."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from tradecore.artifacts import write_json
from tradecore.brokers.alpaca import AlpacaBroker
from tradecore.brokers.base import BrokerInterface
from tradecore.brokers.simulated import SimulatedBroker
from tradecore.brokers.telemetry import ExecutionTelemetry
from tradecore.config import EngineConfig, is_rotation_strategy, is_v4_strategy, resolve_path
from tradecore.data.yahoo import YahooDataProvider
from tradecore.features import FeatureCache, attach_features
from tradecore.risk import RiskEngine
from tradecore.router import build_router, collect_signals
from tradecore.signals.dual_momentum import latest_bar_is_rebalance
from tradecore.signals.registry import build_modules
from tradecore.types import OrderRequest, Side


def _select_broker(cfg: EngineConfig, bars: dict[str, pd.DataFrame], telemetry: ExecutionTelemetry) -> BrokerInterface:
    want = cfg.paper.broker.lower()
    key = os.getenv("ALPACA_API_KEY", "")
    secret = os.getenv("ALPACA_SECRET_KEY", "")
    if want == "alpaca" and key and secret:
        return AlpacaBroker(telemetry=telemetry, paper=True)
    broker = SimulatedBroker(
        cash=cfg.initial_cash,
        costs=cfg.costs,
        telemetry=telemetry,
        bars=bars,
        allow_margin=cfg.risk.allow_margin,
        max_gross=cfg.risk.max_gross_exposure,
    )
    last_marks = {s: float(df["close"].iloc[-1]) for s, df in bars.items() if not df.empty}
    broker.set_marks(last_marks)
    return broker


def run_paper_once(cfg: EngineConfig, dry_run: bool = False) -> dict[str, Any]:
    if cfg.universe is None:
        raise RuntimeError("Universe is not loaded")
    symbols = cfg.universe.symbols
    provider = YahooDataProvider(cache_dir=str(resolve_path(cfg.data.cache_dir)), auto_adjust=cfg.data.auto_adjust)
    bars = provider.get_latest_bars(symbols, timeframe=cfg.timeframe, lookback_bars=max(cfg.backtest.warmup_bars + 40, 280))

    runs_dir = resolve_path(cfg.dashboard.runs_dir) / "paper"
    runs_dir.mkdir(parents=True, exist_ok=True)
    telemetry = ExecutionTelemetry(runs_dir / "telemetry.jsonl")
    broker = _select_broker(cfg, bars, telemetry)
    if dry_run and not isinstance(broker, SimulatedBroker):
        # Dry-run never submits to Alpaca even if keys are present.
        broker = SimulatedBroker(
            cash=cfg.initial_cash,
            costs=cfg.costs,
            telemetry=telemetry,
            bars=bars,
            allow_margin=cfg.risk.allow_margin,
            max_gross=cfg.risk.max_gross_exposure,
        )
        broker.set_marks({s: float(df["close"].iloc[-1]) for s, df in bars.items()})

    modules = build_modules(cfg)
    router = build_router(cfg)
    account = broker.get_account()
    risk = RiskEngine(cfg.risk, initial_equity=account.equity)
    attach_features(modules, router, risk, FeatureCache(bars, cfg))

    asof = max(df.index[-1] for df in bars.values()).to_pydatetime()
    signals, regime = collect_signals(modules, bars, asof)
    positions = broker.get_positions()
    held = {p.symbol: p.qty for p in positions}
    prices = {s: float(bars[s]["close"].iloc[-1]) for s in bars}
    risk.update_equity(asof, account.equity)
    if cfg.risk.use_stops:
        risk.update_trailing_stops(bars, asof, held, prices)

    rotation = is_rotation_strategy(cfg.strategy)
    frequency = cfg.signals.adaptive.rebalance if is_v4_strategy(cfg.strategy) else cfg.signals.dual_momentum.rebalance
    calendar = bars[cfg.universe.benchmark].index
    hold_v3 = (
        rotation
        and bool(held)
        and not risk.state.halted
        and not latest_bar_is_rebalance(calendar, frequency)
    )
    if hold_v3:
        sized = []
        targets = []
    elif rotation and risk.state.halted and hasattr(router, "defensive_target"):
        targets = router.defensive_target(bars, asof)
        sized = risk.size_targets(targets, account.equity, prices, current_positions=held)
    else:
        targets = router.route(signals, bars, asof, regime=regime, current_holdings=set(held))
        sized = risk.size_targets(targets, account.equity, prices, current_positions=held)

    orders = []
    target_syms = {s.symbol for s in sized}
    # Exits first. A v3 hold day leaves the book unchanged until the next rebalance.
    if not hold_v3:
        for sym, qty in held.items():
            if qty > 0 and sym not in target_syms:
                order = broker.submit_order(
                    OrderRequest(symbol=sym, side=Side.SELL, qty=qty, decision_price=prices.get(sym), metadata={"reason": "paper_exit"})
                )
                orders.append(order)
    # Entries / adds.
    refreshed = {p.symbol: p.qty for p in broker.get_positions()}
    for tgt in sized:
        delta = tgt.target_qty - refreshed.get(tgt.symbol, 0.0)
        if abs(delta) < 1e-4:
            continue
        side = Side.BUY if delta > 0 else Side.SELL
        order = broker.submit_order(
            OrderRequest(
                symbol=tgt.symbol,
                side=side,
                qty=abs(delta),
                decision_price=prices.get(tgt.symbol),
                metadata={"reason": "paper_rebalance", "stop": tgt.stop_price},
            )
        )
        orders.append(order)

    snapshot = {
        "timestamp": datetime.utcnow().isoformat(),
        "broker": broker.name,
        "paper": broker.paper,
        "dry_run": dry_run or isinstance(broker, SimulatedBroker),
        "account": account.__dict__,
        "regime": None
        if regime is None
        else {
            "state": regime.state.value,
            "exposure_scale": regime.exposure_scale,
            "realized_vol": regime.realized_vol,
            "spy_close": regime.spy_close,
        },
        "signals": [
            {
                "timestamp": s.timestamp.isoformat(),
                "symbol": s.symbol,
                "module": s.module,
                "score": s.score,
                "direction": s.direction,
                "metadata": s.metadata,
            }
            for s in signals
        ],
        "targets": [t.__dict__ for t in sized],
        "orders": [
            {
                "id": o.id,
                "symbol": o.symbol,
                "side": o.side.value,
                "qty": o.qty,
                "status": o.status.value,
                "filled_avg_price": o.filled_avg_price,
            }
            for o in orders
        ],
        "positions": [p.__dict__ for p in broker.get_positions()],
        "telemetry": telemetry.summary(),
        "halted": risk.state.halted,
        "halt_reason": risk.state.halt_reason,
    }
    write_json(runs_dir / "latest.json", snapshot)
    write_json(
        resolve_path(cfg.dashboard.runs_dir) / "latest.json",
        {"path": str(runs_dir), "name": "paper"},
    )
    # Dashboard loader expects equity/metrics for backtests; paper snapshot is
    # also stored under extras-like files.
    write_json(runs_dir / "manifest.json", {"name": "paper", "kind": "paper", "created_at": snapshot["timestamp"]})
    write_json(runs_dir / "signals.json", snapshot["signals"])
    write_json(runs_dir / "regimes.json", [snapshot["regime"]] if snapshot["regime"] else [])
    write_json(runs_dir / "telemetry.json", snapshot["telemetry"] | {"events": telemetry.to_records()})
    write_json(runs_dir / "metrics.json", {"kind": "paper", "equity": account.equity, "cash": account.cash})
    write_json(runs_dir / "extras.json", snapshot)
    return snapshot


def run_paper_loop(cfg: EngineConfig, dry_run: bool = False, once: bool = True) -> dict[str, Any]:
    snapshot = run_paper_once(cfg, dry_run=dry_run)
    if once:
        return snapshot
    while True:
        time.sleep(max(cfg.paper.poll_seconds, 5))
        snapshot = run_paper_once(cfg, dry_run=dry_run)
    return snapshot

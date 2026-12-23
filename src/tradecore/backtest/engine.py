"""Event-driven daily backtester with strict no-lookahead execution.

Timeline for each session t:
1. Execute pending rebalance orders at the open of t (signals from t-1 close).
2. Evaluate resting ATR / trailing stops against t's range; gap-through fills
   at the open.
3. Mark the book at the close of t, update kill-switch state.
4. Compute signals using bars through t close and queue orders for t+1 open.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

import pandas as pd

from tradecore.backtest.metrics import compute_metrics
from tradecore.brokers.simulated import SimulatedBroker
from tradecore.brokers.telemetry import ExecutionTelemetry
from tradecore.config import EngineConfig, is_rotation_strategy, is_v4_strategy
from tradecore.margin import annual_borrow_rate, borrowed_amount, daily_margin_cost
from tradecore.data.base import align_panel
from tradecore.features import FeatureCache, attach_features
from tradecore.risk import RiskEngine, SizedOrder
from tradecore.router import SignalRouter, build_router, collect_signals
from tradecore.signals.dual_momentum import is_rebalance_session
from tradecore.signals.registry import build_modules
from tradecore.types import OrderRequest, RegimeSnapshot, Side, Signal, TradeRecord


@dataclass
class BacktestResult:
    equity: pd.Series
    benchmark: pd.Series
    drawdown: pd.Series
    positions: pd.DataFrame
    trades: list[TradeRecord]
    signals: list[dict[str, Any]]
    regimes: list[dict[str, Any]]
    metrics: dict[str, Any]
    telemetry: dict[str, Any]
    orders: list[dict[str, Any]] = field(default_factory=list)


class BacktestEngine:
    def __init__(self, config: EngineConfig):
        self.config = config
        self.modules = build_modules(config)
        self.router: SignalRouter = build_router(config)

    def run(
        self,
        bars: dict[str, pd.DataFrame],
        start: Optional[str] = None,
        end: Optional[str] = None,
        record_signals: bool = True,
        use_feature_cache: bool = True,
    ) -> BacktestResult:
        cfg = self.config
        panel = align_panel(bars)
        symbols = list(panel)
        full_index = panel[symbols[0]].index.sort_values()
        warmup = cfg.backtest.warmup_bars
        if len(full_index) < warmup + 5:
            raise ValueError("Not enough bars for warmup plus a test window")
        # Warmup is measured on the full history so walk-forward windows can
        # start after indicators are already valid. Signals still see every bar
        # with timestamp <= asof, including pre-window history.
        trade_index = full_index[warmup:]
        if start:
            trade_index = trade_index[trade_index >= pd.Timestamp(start)]
        if end:
            trade_index = trade_index[trade_index <= pd.Timestamp(end)]
        if len(trade_index) < 5:
            raise ValueError("Not enough bars in the requested backtest window")

        telemetry = ExecutionTelemetry()
        broker = SimulatedBroker(
            cash=cfg.initial_cash,
            costs=cfg.costs,
            telemetry=telemetry,
            bars=panel,
            allow_margin=cfg.risk.allow_margin,
            max_gross=cfg.risk.max_gross_exposure,
        )
        risk = RiskEngine(cfg.risk, initial_equity=cfg.initial_cash)
        # Precompute causal indicator matrices once for this universe and config.
        if use_feature_cache:
            cache = FeatureCache(panel, cfg)
            attach_features(self.modules, self.router, risk, cache)

        pending: list[SizedOrder] = []
        pending_exits: set[str] = set()
        equity_points: list[tuple[pd.Timestamp, float]] = []
        pos_rows: list[dict[str, Any]] = []
        signal_rows: list[dict[str, Any]] = []
        regime_rows: list[dict[str, Any]] = []
        trades: list[TradeRecord] = []
        open_lots: dict[str, dict[str, Any]] = {}
        traded_notional = 0.0
        slip_cost = 0.0

        for i, ts in enumerate(trade_index):
            ts_dt = pd.Timestamp(ts).to_pydatetime()
            broker.set_clock(ts_dt)
            opens = {s: float(panel[s].loc[ts, "open"]) for s in symbols}
            highs = {s: float(panel[s].loc[ts, "high"]) for s in symbols}
            lows = {s: float(panel[s].loc[ts, "low"]) for s in symbols}
            closes = {s: float(panel[s].loc[ts, "close"]) for s in symbols}

            # 1) Next-open execution of yesterday's decisions.
            broker.set_marks(opens)
            traded_notional += self._execute_exits(broker, pending_exits, opens, open_lots, trades, ts_dt, "signal_exit")
            pending_exits = set()
            traded_notional += self._rebalance(broker, pending, opens, open_lots, trades, ts_dt, risk)
            pending = []

            # 2) Intrabar stop checks using the session range.
            stop_hits = risk.stops_hit(
                {p.symbol: p.qty for p in broker.get_positions()},
                lows=lows,
                opens=opens,
            )
            if stop_hits:
                broker.set_marks(stop_hits)
                for sym, fill_px in stop_hits.items():
                    before = broker.equity()
                    order = broker.flatten(sym, decision_price=fill_px)
                    if order and order.filled_avg_price:
                        traded_notional += abs(order.filled_qty * order.filled_avg_price)
                        self._close_lot(open_lots, trades, sym, ts_dt, order.filled_avg_price, order.commission, "atr_stop")
                    _ = before

            # 3) Mark to close, charge margin financing, update risk state.
            broker.set_marks(closes)
            self._charge_margin(broker, panel, ts_dt)
            equity = broker.equity()
            risk.update_equity(ts_dt, equity)
            held_qty = {p.symbol: p.qty for p in broker.get_positions()}
            if cfg.risk.use_stops:
                risk.update_trailing_stops(panel, ts_dt, held_qty, closes)

            equity_points.append((pd.Timestamp(ts), equity))
            pos_rows.append({"timestamp": pd.Timestamp(ts), **{s: held_qty.get(s, 0.0) for s in symbols}, "equity": equity, "cash": broker.cash})

            # 4) Signals on close t, orders queued for t+1 open. Skip the last
            # bar because there is no next open to fill against.
            if i == len(trade_index) - 1:
                continue

            if is_rotation_strategy(cfg.strategy):
                pending, pending_exits = self._v3_decision(
                    panel,
                    trade_index,
                    i,
                    ts_dt,
                    equity,
                    closes,
                    held_qty,
                    risk,
                    record_signals,
                    signal_rows,
                    regime_rows,
                )
                continue

            signals, regime = collect_signals(self.modules, panel, ts_dt)
            if record_signals:
                for sig in signals:
                    signal_rows.append(_signal_row(sig, regime))
                if regime is not None:
                    regime_rows.append(_regime_row(regime))

            holdings = {p.symbol for p in broker.get_positions()}
            targets = self.router.route(signals, panel, ts_dt, regime=regime, current_holdings=holdings)
            sized = risk.size_targets(targets, equity, closes, current_positions=held_qty)

            target_syms = {s.symbol for s in sized}
            regime_flat = regime is not None and (regime.state.value == "risk_off" or regime.exposure_scale <= 0)
            kept: list[SizedOrder] = list(sized)
            for sym in sorted(holdings):
                if sym in target_syms:
                    continue
                lot = open_lots.get(sym)
                held_bars = 0
                if lot is not None:
                    held_bars = max(int((pd.Timestamp(ts) - pd.Timestamp(lot["entry_time"])).days), 0)
                # Soft exits wait out a minimum hold unless the regime is risk-off.
                if (not regime_flat) and held_bars < self.config.router.min_hold_bars:
                    px = closes[sym]
                    qty = held_qty.get(sym, 0.0)
                    kept.append(
                        SizedOrder(
                            symbol=sym,
                            target_qty=qty,
                            target_weight=(qty * px / equity) if equity else 0.0,
                            stop_price=risk.state.stops.get(sym, px),
                            atr=0.0,
                            reason="min_hold",
                        )
                    )
                    continue
                pending_exits.add(sym)
            pending = kept

            # Seed stops for names we intend to hold.
            for s in sized:
                risk.seed_stop(s.symbol, s.stop_price, closes[s.symbol])

        # Liquidate remaining positions at the last close for trade accounting.
        last_ts = pd.Timestamp(trade_index[-1]).to_pydatetime()
        broker.set_clock(last_ts)
        last_closes = {s: float(panel[s].loc[trade_index[-1], "close"]) for s in symbols}
        broker.set_marks(last_closes)
        for pos in list(broker.get_positions()):
            order = broker.flatten(pos.symbol, decision_price=pos.current_price)
            if order and order.filled_avg_price:
                traded_notional += abs(order.filled_qty * order.filled_avg_price)
                self._close_lot(open_lots, trades, pos.symbol, last_ts, order.filled_avg_price, order.commission, "eod_flatten")

        equity = pd.Series({ts: val for ts, val in equity_points}, name="equity").sort_index()
        bench_sym = cfg.universe.benchmark if cfg.universe else "SPY"
        bench_px = panel[bench_sym]["close"].reindex(equity.index).ffill()
        benchmark = cfg.initial_cash * (bench_px / bench_px.iloc[0])
        benchmark.name = "benchmark"
        drawdown = equity / equity.cummax() - 1.0
        drawdown.name = "drawdown"

        for fill in broker.fills:
            if fill.decision_price:
                slip_cost += abs(fill.price - fill.decision_price) * fill.qty

        metrics = compute_metrics(
            equity=equity,
            benchmark=benchmark,
            trades=trades,
            traded_notional=traded_notional,
            slippage_drag=slip_cost,
            timeframe=cfg.timeframe,
            extra={
                "initial_cash": cfg.initial_cash,
                "slippage_bps": cfg.costs.slippage_bps,
                "commission_bps": cfg.costs.commission_bps,
                "margin_paid": broker.margin_paid,
            },
        )
        return BacktestResult(
            equity=equity,
            benchmark=benchmark,
            drawdown=drawdown,
            positions=pd.DataFrame(pos_rows).set_index("timestamp") if pos_rows else pd.DataFrame(),
            trades=trades,
            signals=signal_rows,
            regimes=regime_rows,
            metrics=metrics,
            telemetry=telemetry.summary() | {"events": telemetry.to_records()},
        )

    def _v3_decision(
        self,
        panel,
        trade_index,
        i: int,
        ts_dt,
        equity: float,
        closes: dict[str, float],
        held_qty: dict[str, float],
        risk: RiskEngine,
        record_signals: bool,
        signal_rows: list,
        regime_rows: list,
    ) -> tuple[list[SizedOrder], set[str]]:
        cfg = self.config
        frequency = (
            cfg.signals.adaptive.rebalance if is_v4_strategy(cfg.strategy) else cfg.signals.dual_momentum.rebalance
        )
        rebalance = is_rebalance_session(trade_index, i, frequency)
        halted = risk.state.halted
        if not rebalance and not halted:
            held = []
            for sym, qty in sorted(held_qty.items()):
                if qty <= 0:
                    continue
                px = closes[sym]
                held.append(
                    SizedOrder(
                        symbol=sym,
                        target_qty=float(qty),
                        target_weight=(qty * px / equity) if equity else 0.0,
                        stop_price=0.0,
                        atr=0.0,
                        reason="hold",
                    )
                )
            return held, set()

        signals, regime = collect_signals(self.modules, panel, ts_dt)
        if record_signals:
            for sig in signals:
                signal_rows.append(_signal_row(sig, regime))
            if regime is not None:
                regime_rows.append(_regime_row(regime))

        if halted and hasattr(self.router, "defensive_target"):
            targets = self.router.defensive_target(panel, ts_dt)
        else:
            targets = self.router.route(
                signals,
                panel,
                ts_dt,
                regime=regime,
                current_holdings=set(held_qty),
            )
        sized = risk.size_targets(targets, equity, closes, current_positions=held_qty)
        target_syms = {s.symbol for s in sized}
        exits = {sym for sym, qty in held_qty.items() if qty > 0 and sym not in target_syms}
        return sized, exits

    def _charge_margin(self, broker: SimulatedBroker, panel: dict[str, pd.DataFrame], ts_dt: datetime) -> None:
        cfg = self.config
        if not cfg.risk.allow_margin:
            return
        borrowed = borrowed_amount(broker.cash)
        if borrowed <= 0:
            return
        cash_proxy = cfg.signals.adaptive.cash_proxy.upper()
        shy = panel.get(cash_proxy)
        if shy is None or shy.empty:
            rate = float(cfg.risk.margin_spread)
        else:
            rate = annual_borrow_rate(
                shy["close"],
                ts_dt,
                spread=cfg.risk.margin_spread,
                lookback=cfg.signals.adaptive.vol_lookback,
            )
        broker.charge_financing(daily_margin_cost(borrowed, rate))

    def _rebalance(
        self,
        broker: SimulatedBroker,
        targets: list[SizedOrder],
        opens: dict[str, float],
        open_lots: dict[str, dict[str, Any]],
        trades: list[TradeRecord],
        ts: datetime,
        risk: RiskEngine,
    ) -> float:
        notional = 0.0
        target_map = {t.symbol: t for t in targets}
        current = {p.symbol: p for p in broker.get_positions()}

        # Reduce or exit names that are oversized versus the new target.
        for sym, pos in current.items():
            tgt_qty = target_map[sym].target_qty if sym in target_map else 0.0
            delta = tgt_qty - pos.qty
            band = self.config.router.rebalance_band
            if tgt_qty > 0 and abs(delta) / max(tgt_qty, 1e-9) < band:
                continue
            if delta < -1e-6:
                qty = abs(delta)
                order = broker.submit_order(
                    OrderRequest(symbol=sym, side=Side.SELL, qty=qty, decision_price=opens[sym], metadata={"reason": "rebalance_reduce"})
                )
                if order.filled_avg_price:
                    notional += abs(order.filled_qty * order.filled_avg_price)
                    if tgt_qty <= 1e-8:
                        self._close_lot(open_lots, trades, sym, ts, order.filled_avg_price, order.commission, "rebalance_exit")

        # Increase / enter.
        current = {p.symbol: p for p in broker.get_positions()}
        for tgt in targets:
            pos_qty = current[tgt.symbol].qty if tgt.symbol in current else 0.0
            delta = tgt.target_qty - pos_qty
            band = self.config.router.rebalance_band
            if pos_qty > 0 and tgt.target_qty > 0 and abs(delta) / tgt.target_qty < band:
                continue
            if delta > 1e-6:
                order = broker.submit_order(
                    OrderRequest(symbol=tgt.symbol, side=Side.BUY, qty=delta, decision_price=opens[tgt.symbol], metadata={"reason": "rebalance_add"})
                )
                if order.filled_avg_price:
                    notional += abs(order.filled_qty * order.filled_avg_price)
                    lot = open_lots.get(tgt.symbol)
                    if lot is None:
                        open_lots[tgt.symbol] = {
                            "entry_time": ts,
                            "qty": order.filled_qty,
                            "entry_price": order.filled_avg_price,
                            "commission": order.commission,
                            "bars": 0,
                        }
                    else:
                        new_qty = lot["qty"] + order.filled_qty
                        lot["entry_price"] = (lot["entry_price"] * lot["qty"] + order.filled_avg_price * order.filled_qty) / new_qty
                        lot["qty"] = new_qty
                        lot["commission"] += order.commission
                    risk.seed_stop(tgt.symbol, tgt.stop_price, order.filled_avg_price)
        return notional

    def _execute_exits(
        self,
        broker: SimulatedBroker,
        exits: set[str],
        opens: dict[str, float],
        open_lots: dict[str, dict[str, Any]],
        trades: list[TradeRecord],
        ts: datetime,
        reason: str,
    ) -> float:
        notional = 0.0
        for sym in sorted(exits):
            order = broker.flatten(sym, decision_price=opens.get(sym))
            if order and order.filled_avg_price:
                notional += abs(order.filled_qty * order.filled_avg_price)
                self._close_lot(open_lots, trades, sym, ts, order.filled_avg_price, order.commission, reason)
        return notional

    def _close_lot(
        self,
        open_lots: dict[str, dict[str, Any]],
        trades: list[TradeRecord],
        symbol: str,
        ts: datetime,
        exit_price: float,
        commission: float,
        reason: str,
    ) -> None:
        lot = open_lots.pop(symbol, None)
        if lot is None:
            return
        qty = float(lot["qty"])
        entry = float(lot["entry_price"])
        pnl = (exit_price - entry) * qty - float(lot["commission"]) - commission
        ret = (exit_price / entry - 1.0) if entry else 0.0
        bars_held = max(int((pd.Timestamp(ts) - pd.Timestamp(lot["entry_time"])).days), 0)
        trades.append(
            TradeRecord(
                symbol=symbol,
                entry_time=lot["entry_time"],
                exit_time=ts,
                qty=qty,
                entry_price=entry,
                exit_price=exit_price,
                pnl=float(pnl),
                return_pct=float(ret),
                bars_held=bars_held,
                exit_reason=reason,
                commission=float(lot["commission"]) + commission,
            )
        )


def _signal_row(sig: Signal, regime: Optional[RegimeSnapshot]) -> dict[str, Any]:
    return {
        "timestamp": sig.timestamp.isoformat(),
        "symbol": sig.symbol,
        "module": sig.module,
        "score": sig.score,
        "direction": sig.direction,
        "confidence": sig.confidence,
        "regime": None if regime is None else regime.state.value,
        "metadata": sig.metadata,
    }


def _regime_row(regime: RegimeSnapshot) -> dict[str, Any]:
    return {
        "timestamp": regime.timestamp.isoformat(),
        "state": regime.state.value,
        "exposure_scale": regime.exposure_scale,
        "spy_close": regime.spy_close,
        "spy_sma_trend": regime.spy_sma_trend,
        "realized_vol": regime.realized_vol,
        "atr_pct": regime.atr_pct,
        "metadata": regime.metadata,
    }

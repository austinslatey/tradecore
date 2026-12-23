"""Risk management: ATR sizing, hard limits, trailing stops, kill-switch."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import pandas as pd

from tradecore.config import RiskConfig
from tradecore.indicators import atr
from tradecore.types import TargetPosition


@dataclass
class SizedOrder:
    symbol: str
    target_qty: float
    target_weight: float
    stop_price: float
    atr: float
    reason: str


@dataclass
class RiskState:
    peak_equity: float
    day_start_equity: float
    last_date: Optional[pd.Timestamp] = None
    last_equity: Optional[float] = None
    halted: bool = False
    halt_reason: str = ""
    halt_bars: int = 0
    daily_halt: bool = False
    stops: dict[str, float] = field(default_factory=dict)
    high_water: dict[str, float] = field(default_factory=dict)


class RiskEngine:
    def __init__(self, config: Optional[RiskConfig] = None, initial_equity: float = 100_000.0):
        self.config = config or RiskConfig()
        self.state = RiskState(peak_equity=initial_equity, day_start_equity=initial_equity)
        self.features = None

    def reset(self, equity: float) -> None:
        self.state = RiskState(peak_equity=equity, day_start_equity=equity)

    def update_equity(self, timestamp: datetime, equity: float) -> None:
        ts = pd.Timestamp(timestamp).normalize()
        if self.state.last_date is None:
            self.state.day_start_equity = equity
            self.state.last_date = ts
        elif ts != self.state.last_date:
            # New session starts from the prior close. Daily-loss halts expire here.
            if self.state.last_equity is not None:
                self.state.day_start_equity = self.state.last_equity
            self.state.last_date = ts
            if self.state.daily_halt:
                self.state.daily_halt = False
                if not self.state.halt_reason.startswith("max_drawdown_halt"):
                    self.state.halted = False
                    self.state.halt_reason = ""

        self.state.peak_equity = max(self.state.peak_equity, equity)

        daily_loss = 0.0
        if self.state.day_start_equity > 0:
            daily_loss = (self.state.day_start_equity - equity) / self.state.day_start_equity
        dd = 0.0
        if self.state.peak_equity > 0:
            dd = (self.state.peak_equity - equity) / self.state.peak_equity

        # Daily-loss halts expire on the next session; drawdown halts persist
        # until equity recovers or the cooldown rebases the peak. Without a
        # cooldown, a flat cash book can sit exactly at the halt threshold and
        # never resume.
        if daily_loss >= self.config.daily_loss_halt:
            self.state.halted = True
            self.state.daily_halt = True
            self.state.halt_reason = f"daily_loss_halt:{daily_loss:.4f}"
        elif dd >= self.config.max_drawdown_halt:
            self.state.halted = True
            self.state.halt_reason = f"max_drawdown_halt:{dd:.4f}"
            self.state.halt_bars += 1
            if self.state.halt_bars >= self.config.drawdown_cooldown_bars:
                # Rebase the peak so a completed circuit-breaker can trade again.
                self.state.peak_equity = equity
                self.state.halted = False
                self.state.halt_reason = ""
                self.state.halt_bars = 0
        else:
            if not self.state.daily_halt:
                self.state.halted = False
                self.state.halt_reason = ""
                self.state.halt_bars = 0

        self.state.last_equity = equity

    def allow_new_entries(self) -> bool:
        return not self.state.halted

    def update_trailing_stops(
        self,
        bars: dict[str, pd.DataFrame],
        asof: datetime,
        positions: dict[str, float],
        prices: dict[str, float],
    ) -> dict[str, float]:
        """Raise trailing stops using the high-water close and current ATR."""
        cfg = self.config
        for sym, qty in positions.items():
            if qty == 0 or sym not in bars:
                continue
            cache = getattr(self, "features", None)
            if cache is not None:
                if cache.history_len(sym, asof) < cfg.atr_lookback + 1:
                    continue
                row = cache.row(sym, asof)
                if row is None:
                    continue
                atr_val = float(row.get(f"atr_{cfg.atr_lookback}", row.get("atr")))
                last_close = float(row["close"])
            else:
                df = bars[sym].loc[bars[sym].index <= pd.Timestamp(asof)]
                if len(df) < cfg.atr_lookback + 1:
                    continue
                atr_val = float(atr(df["high"], df["low"], df["close"], cfg.atr_lookback).iloc[-1])
                last_close = float(df["close"].iloc[-1])
            px = float(prices.get(sym, last_close))
            hw = max(self.state.high_water.get(sym, px), px)
            self.state.high_water[sym] = hw
            trail = hw - cfg.trail_atr_mult * atr_val
            prev = self.state.stops.get(sym)
            self.state.stops[sym] = trail if prev is None else max(prev, trail)
        # Drop stops for names no longer held.
        for sym in list(self.state.stops):
            if positions.get(sym, 0.0) == 0:
                self.state.stops.pop(sym, None)
                self.state.high_water.pop(sym, None)
        return dict(self.state.stops)

    def stops_hit(
        self,
        positions: dict[str, float],
        lows: dict[str, float],
        opens: Optional[dict[str, float]] = None,
    ) -> dict[str, float]:
        """Return stop fill prices for positions whose bar low breached the stop.

        If the session opens through the stop, the fill is the open (gap risk).
        Otherwise the fill is the stop price.
        """
        if not self.config.use_stops:
            return {}
        hits: dict[str, float] = {}
        for sym, qty in positions.items():
            if qty <= 0:
                continue
            stop = self.state.stops.get(sym)
            if stop is None:
                continue
            low = lows.get(sym)
            if low is None:
                continue
            if low <= stop:
                open_px = None if opens is None else opens.get(sym)
                if open_px is not None and open_px <= stop:
                    hits[sym] = float(open_px)
                else:
                    hits[sym] = float(stop)
        return hits

    def size_targets(
        self,
        targets: list[TargetPosition],
        equity: float,
        prices: dict[str, float],
        current_positions: Optional[dict[str, float]] = None,
    ) -> list[SizedOrder]:
        cfg = self.config
        current_positions = current_positions or {}
        if equity <= 0:
            return []

        sized: list[SizedOrder] = []
        for tgt in targets:
            px = prices.get(tgt.symbol)
            if px is None or px <= 0:
                continue
            weight_sized = (not cfg.use_stops) or bool(
                tgt.metadata.get("core") or tgt.metadata.get("size_mode") == "weight" or tgt.reason == "core_trend_floor"
            )
            if cfg.use_stops and tgt.atr <= 0 and not weight_sized:
                continue
            stop_dist = cfg.atr_stop_mult * tgt.atr if tgt.atr > 0 else 0.0
            if cfg.use_stops and stop_dist <= 0 and not weight_sized:
                continue
            risk_dollars = equity * cfg.risk_per_trade
            qty_risk = risk_dollars / stop_dist if stop_dist > 0 else 0.0
            qty_weight = (equity * tgt.target_weight) / px
            is_core = weight_sized
            cap_pct = cfg.core_max_position_pct if is_core else cfg.max_position_pct
            qty_cap = (equity * cap_pct) / px
            # Weight-sized sleeves, including the v3 rotation book, allocate to
            # the target weight. Satellite names still use the ATR risk budget.
            qty = min(qty_weight, qty_cap) if is_core else min(qty_risk, qty_weight, qty_cap)
            if not cfg.allow_shorts:
                qty = max(qty, 0.0)
            if qty <= 0:
                continue
            stop = (px - stop_dist) if cfg.use_stops and stop_dist > 0 else 0.0
            sized.append(
                SizedOrder(
                    symbol=tgt.symbol,
                    target_qty=float(qty),
                    target_weight=float(qty * px / equity),
                    stop_price=float(stop),
                    atr=float(tgt.atr),
                    reason=tgt.reason,
                )
            )

        sized.sort(key=lambda s: s.target_weight, reverse=True)
        sized = sized[: cfg.max_positions]

        gross = sum(s.target_qty * prices[s.symbol] for s in sized)
        max_gross = equity * cfg.max_gross_exposure
        if gross > max_gross and gross > 0:
            scale = max_gross / gross
            for s in sized:
                s.target_qty *= scale
                s.target_weight *= scale

        # Kill-switch: keep existing names only if they remain in the target
        # set; block brand-new entries while halted.
        if self.state.halted:
            defensive = bool(targets) and all(t.reason == "drawdown_circuit_breaker" for t in targets)
            if not defensive:
                held = {sym for sym, qty in current_positions.items() if qty != 0}
                sized = [s for s in sized if s.symbol in held]

        for s in sized:
            self.state.stops.setdefault(s.symbol, s.stop_price)
            self.state.high_water.setdefault(s.symbol, prices[s.symbol])
        return sized

    def seed_stop(self, symbol: str, stop_price: float, price: float) -> None:
        # Only initialize. Overwriting every bar would erase the trailing ratchet.
        if symbol not in self.state.stops:
            self.state.stops[symbol] = stop_price
            self.state.high_water[symbol] = price

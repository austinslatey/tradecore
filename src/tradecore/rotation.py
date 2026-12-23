"""Tactical rotation router for dual-momentum strategy v3."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import pandas as pd

from tradecore.config import DualMomentumConfig, EngineConfig
from tradecore.types import RegimeSnapshot, Signal, TargetPosition


class DualMomentumRouter:
    """Select top-K risk-on ETFs, apply the SHY absolute gate, and inverse-vol weight."""

    def __init__(self, config: DualMomentumConfig, atr_lookback: int = 14):
        self.config = config
        self.atr_lookback = atr_lookback
        self.features = None

    def route(
        self,
        signals: list[Signal],
        bars: dict[str, pd.DataFrame],
        asof: datetime,
        regime: Optional[RegimeSnapshot] = None,
        current_holdings: Optional[set[str]] = None,
    ) -> list[TargetPosition]:
        cfg = self.config
        by_sym = {s.symbol: s for s in signals if s.module == "dual_momentum"}
        if not by_sym:
            return []

        cash = cfg.cash_proxy.upper()
        risk_on = [s.upper() for s in cfg.risk_on]
        defensive = [s.upper() for s in cfg.defensive]

        ranked = []
        for sym in risk_on:
            sig = by_sym.get(sym)
            if sig is None:
                continue
            ranked.append(sig)
        ranked.sort(key=lambda s: (s.score, s.symbol), reverse=True)
        selected = ranked[: max(int(cfg.top_k), 1)]

        defensive_pick = self._defensive_pick(by_sym, defensive, cash)
        slots: list[str] = []
        reasons: dict[str, str] = {}
        for sig in selected:
            if bool(sig.metadata.get("abs_gate")):
                slots.append(sig.symbol)
                reasons[sig.symbol] = "relative_momentum"
            else:
                slots.append(defensive_pick)
                reasons[defensive_pick] = "absolute_gate_defensive"

        if not slots:
            slots = [cash]
            reasons[cash] = "cash_proxy"

        # Count slots so two failed gates that rotate into the same sleeve
        # receive two shares of the inverse-vol budget.
        slot_count: dict[str, int] = {}
        for sym in slots:
            slot_count[sym] = slot_count.get(sym, 0) + 1

        raw: dict[str, float] = {}
        for sym, count in slot_count.items():
            vol = self._vol(sym, by_sym, bars, asof)
            raw[sym] = count / max(vol, 1e-6)
        total = sum(raw.values())
        if total <= 0:
            return []

        targets: list[TargetPosition] = []
        for sym, value in sorted(raw.items(), key=lambda kv: kv[1], reverse=True):
            sig = by_sym.get(sym)
            vol = self._vol(sym, by_sym, bars, asof)
            weight = value / total
            targets.append(
                TargetPosition(
                    symbol=sym,
                    target_weight=float(weight),
                    score=float(sig.score) if sig is not None else 0.0,
                    atr=float(vol),
                    stop_price=None,
                    reason=reasons.get(sym, "dual_momentum"),
                    metadata={
                        "size_mode": "weight",
                        "module": "dual_momentum",
                        "realized_vol": vol,
                        "slots": slot_count[sym],
                        "cash_proxy": cash,
                    },
                )
            )
        return targets

    def defensive_target(self, bars: dict[str, pd.DataFrame], asof: datetime) -> list[TargetPosition]:
        cash = self.config.cash_proxy.upper()
        return [
            TargetPosition(
                symbol=cash,
                target_weight=1.0,
                score=0.0,
                atr=0.01,
                stop_price=None,
                reason="drawdown_circuit_breaker",
                metadata={"size_mode": "weight", "module": "dual_momentum"},
            )
        ]

    def _defensive_pick(self, by_sym: dict[str, Signal], defensive: list[str], cash: str) -> str:
        cash_sig = by_sym.get(cash)
        cash_abs = float(cash_sig.metadata.get("abs_mom", 0.0)) if cash_sig is not None else 0.0
        best_sym = cash
        best_abs = cash_abs
        for sym in defensive:
            sig = by_sym.get(sym)
            if sig is None:
                continue
            abs_mom = float(sig.metadata.get("abs_mom", sig.score))
            if abs_mom > best_abs and bool(sig.metadata.get("abs_gate")):
                best_abs = abs_mom
                best_sym = sym
        return best_sym

    def _vol(
        self,
        sym: str,
        by_sym: dict[str, Signal],
        bars: dict[str, pd.DataFrame],
        asof: datetime,
    ) -> float:
        sig = by_sym.get(sym)
        if sig is not None and sig.metadata.get("realized_vol"):
            return float(sig.metadata["realized_vol"])
        cache = getattr(self, "features", None)
        if cache is not None:
            row = cache.row(sym, asof)
            if row is not None:
                vol = row.get(f"vol_{self.config.vol_lookback}")
                if pd.notna(vol) and float(vol) > 0:
                    return float(vol)
        df = bars.get(sym)
        if df is None or df.empty:
            return 0.15
        close = df.loc[df.index <= pd.Timestamp(asof), "close"]
        if len(close) < self.config.vol_lookback + 1:
            return 0.15
        vol = float(close.pct_change().tail(self.config.vol_lookback).std() * (252 ** 0.5))
        return vol if vol > 0 else 0.15


def build_dual_momentum_router(cfg: EngineConfig) -> DualMomentumRouter:
    return DualMomentumRouter(cfg.signals.dual_momentum, atr_lookback=cfg.risk.atr_lookback)

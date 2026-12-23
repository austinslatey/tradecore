"""v4 adaptive rotation: canary breadth, concentrated leaders, optional vol target."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd

from tradecore.config import AdaptiveConfig, EngineConfig
from tradecore.signals.adaptive import canary_breadth
from tradecore.types import RegimeSnapshot, Signal, TargetPosition


class AdaptiveRotationRouter:
    def __init__(self, config: AdaptiveConfig):
        self.config = config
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
        by_sym = {s.symbol: s for s in signals if s.module == "adaptive_momentum"}
        if not by_sym:
            return []

        breadth = canary_breadth(signals, cfg.canaries)
        offensive_budget = float(breadth)
        defensive_budget = float(1.0 - breadth)

        leaders = self._offensive_leaders(by_sym)
        defensive = self._defensive_pick(by_sym)

        weights: dict[str, float] = {}
        reasons: dict[str, str] = {}
        if leaders and offensive_budget > 0:
            raw = self._offensive_weights(leaders)
            for sym, w in raw.items():
                weights[sym] = weights.get(sym, 0.0) + offensive_budget * w
                reasons[sym] = "offensive_leader"
        else:
            defensive_budget = 1.0
            offensive_budget = 0.0

        if defensive_budget > 0:
            weights[defensive] = weights.get(defensive, 0.0) + defensive_budget
            reasons.setdefault(defensive, "defensive_canary")

        total = sum(weights.values())
        if total <= 0:
            weights = {cfg.cash_proxy.upper(): 1.0}
            reasons = {cfg.cash_proxy.upper(): "cash_proxy"}
            total = 1.0
        weights = {sym: w / total for sym, w in weights.items()}

        leverage = 1.0
        port_vol = self._portfolio_vol(weights, bars, asof)
        if cfg.vol_target and port_vol > 0:
            leverage = float(np.clip(cfg.target_vol / port_vol, cfg.min_leverage, cfg.max_leverage))
        weights = {sym: w * leverage for sym, w in weights.items()}

        targets: list[TargetPosition] = []
        for sym, weight in sorted(weights.items(), key=lambda kv: kv[1], reverse=True):
            sig = by_sym.get(sym)
            vol = float(sig.metadata.get("realized_vol", 0.15)) if sig is not None else 0.15
            targets.append(
                TargetPosition(
                    symbol=sym,
                    target_weight=float(weight),
                    score=float(sig.score) if sig is not None else 0.0,
                    atr=max(vol, 1e-4),
                    stop_price=None,
                    reason=reasons.get(sym, "adaptive_rotation"),
                    metadata={
                        "size_mode": "weight",
                        "module": "adaptive_momentum",
                        "breadth": breadth,
                        "offensive_budget": offensive_budget,
                        "defensive_budget": defensive_budget,
                        "leverage": leverage,
                        "portfolio_vol": port_vol,
                        "realized_vol": vol,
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
                metadata={"size_mode": "weight", "module": "adaptive_momentum", "leverage": 1.0},
            )
        ]

    def _offensive_leaders(self, by_sym: dict[str, Signal]) -> list[Signal]:
        ranked = []
        for sym in self.config.offensive:
            sig = by_sym.get(sym.upper())
            if sig is None or not bool(sig.metadata.get("abs_gate")):
                continue
            ranked.append(sig)
        ranked.sort(key=lambda s: (float(s.metadata.get("excess_momentum", s.score)), s.symbol), reverse=True)
        return ranked[: max(int(self.config.top_k), 1)]

    def _offensive_weights(self, leaders: list[Signal]) -> dict[str, float]:
        if self.config.weighting == "score":
            raw = {s.symbol: max(float(s.metadata.get("excess_momentum", 0.0)), 0.0) for s in leaders}
            total = sum(raw.values())
            if total > 0:
                return {sym: val / total for sym, val in raw.items()}
        n = len(leaders)
        return {s.symbol: 1.0 / n for s in leaders}

    def _defensive_pick(self, by_sym: dict[str, Signal]) -> str:
        cash = self.config.cash_proxy.upper()
        best_sym = cash
        best_score = float("-inf")
        for sym in self.config.defensive:
            sig = by_sym.get(sym.upper())
            if sig is None:
                continue
            if float(sig.score) > best_score:
                best_score = float(sig.score)
                best_sym = sig.symbol
        # If every defensive trend is non-positive, keep the T-bill proxy.
        if best_score <= 0:
            return cash
        return best_sym

    def _portfolio_vol(self, weights: dict[str, float], bars: dict[str, pd.DataFrame], asof: datetime) -> float:
        lookback = int(self.config.vol_lookback)
        series = []
        used = []
        for sym, weight in weights.items():
            df = bars.get(sym)
            if df is None:
                continue
            close = df.loc[df.index <= pd.Timestamp(asof), "close"]
            if len(close) < lookback + 1:
                continue
            series.append(close.pct_change().iloc[-lookback:] * weight)
            used.append(sym)
        if not series:
            return 0.0
        port = pd.concat(series, axis=1).sum(axis=1).dropna()
        if len(port) < max(lookback // 2, 10):
            return 0.0
        return float(port.std(ddof=0) * np.sqrt(252.0))


def build_adaptive_router(cfg: EngineConfig) -> AdaptiveRotationRouter:
    return AdaptiveRotationRouter(cfg.signals.adaptive)

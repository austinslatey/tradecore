"""Central signal router: aggregate, regime-filter, rank, resolve conflicts."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import pandas as pd

from tradecore.config import EngineConfig, RouterConfig, is_v4_strategy
from tradecore.indicators import atr, sma
from tradecore.signals.base import SignalModule
from tradecore.types import RegimeSnapshot, RegimeState, Signal, TargetPosition


class SignalRouter:
    def __init__(
        self,
        config: Optional[RouterConfig] = None,
        atr_lookback: int = 14,
        atr_stop_mult: float = 3.0,
        benchmark: str = "SPY",
    ):
        self.config = config or RouterConfig()
        self.atr_lookback = atr_lookback
        self.atr_stop_mult = atr_stop_mult
        self.benchmark = benchmark.upper()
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
        current_holdings = current_holdings or set()

        if regime is not None and (regime.state == RegimeState.RISK_OFF or regime.exposure_scale <= 0):
            return []

        by_symbol: dict[str, list[Signal]] = {}
        for sig in signals:
            if sig.module == "regime":
                continue
            by_symbol.setdefault(sig.symbol, []).append(sig)

        ranked: list[tuple[str, float, Signal]] = []
        holdable: dict[str, Signal] = {}
        for sym, group in by_symbol.items():
            chosen = self._resolve(group)
            if chosen is None:
                continue
            hold_ok = bool(chosen.metadata.get("hold_ok", chosen.direction > 0 and chosen.score >= cfg.exit_score))
            if hold_ok:
                holdable[sym] = chosen
            if chosen.direction <= 0 or chosen.score < cfg.min_score:
                continue
            ranked.append((sym, chosen.score, chosen))

        ranked.sort(key=lambda x: x[1], reverse=True)
        rank_of = {sym: i for i, (sym, _, _) in enumerate(ranked)}
        hold_rank = list(ranked)
        for sym, sig in sorted(holdable.items(), key=lambda kv: kv[1].score, reverse=True):
            if sym not in rank_of:
                hold_rank.append((sym, sig.score, sig))
        hold_rank_of = {sym: i for i, (sym, _, _) in enumerate(hold_rank)}

        selected_syms: list[str] = []
        buffer_cut = cfg.max_candidates + cfg.hold_buffer
        for sym in sorted(current_holdings):
            sig = holdable.get(sym)
            if sig is None or sig.score < cfg.exit_score:
                continue
            if hold_rank_of.get(sym, 10**9) < buffer_cut:
                selected_syms.append(sym)
        for sym, _, _ in ranked:
            if len(selected_syms) >= cfg.max_candidates:
                break
            if sym not in selected_syms:
                selected_syms.append(sym)

        selected = []
        for sym in selected_syms:
            sig = holdable.get(sym)
            if sig is None:
                continue
            selected.append((sym, sig.score, sig))
        selected.sort(key=lambda x: x[1], reverse=True)
        selected = selected[: cfg.max_candidates]

        scale = 1.0 if regime is None else float(regime.exposure_scale)
        if scale <= 0:
            return []

        core = self._eligible_core(bars, asof, regime)
        floor = self._core_floor(regime, scale) if core else 0.0
        satellite_budget = max(scale - floor, 0.0)

        targets: list[TargetPosition] = []
        satellite_names = [sym for sym, _, _ in selected if sym not in set(core)]
        if satellite_names and satellite_budget > 0:
            raw_weight = satellite_budget / len(satellite_names)
            for sym, score, sig in selected:
                if sym not in satellite_names:
                    continue
                target = self._make_target(
                    sym,
                    bars,
                    asof,
                    weight=raw_weight,
                    score=score,
                    reason=f"{sig.module}_rank",
                    regime=regime,
                    held=sym in current_holdings,
                    extra=sig.metadata,
                    size_mode="risk",
                )
                if target is not None:
                    targets.append(target)

        if core and floor > 0:
            # If no satellite cleared the hurdle, deploy the full regime scale
            # into the core sleeve instead of leaving the book in cash.
            core_budget = scale if not targets else floor
            core_weight = core_budget / len(core)
            existing = {t.symbol: t for t in targets}
            for sym in core:
                if sym in existing:
                    existing[sym].target_weight = max(existing[sym].target_weight, core_weight)
                    existing[sym].reason = "core_trend_floor"
                    existing[sym].metadata["size_mode"] = "weight"
                    existing[sym].metadata["core"] = True
                    continue
                score = next((s for n, s, _ in selected if n == sym), 0.0)
                target = self._make_target(
                    sym,
                    bars,
                    asof,
                    weight=core_weight,
                    score=score,
                    reason="core_trend_floor",
                    regime=regime,
                    held=sym in current_holdings,
                    extra={"core": True},
                    size_mode="weight",
                )
                if target is not None:
                    targets.append(target)

        # Renormalize only if rounding pushed the book through the regime scale.
        allocated = sum(t.target_weight for t in targets)
        if allocated > scale + 1e-9 and allocated > 0:
            adj = scale / allocated
            for t in targets:
                t.target_weight *= adj
        return targets

    def _core_floor(self, regime: Optional[RegimeSnapshot], scale: float) -> float:
        cfg = self.config
        if regime is None or regime.state == RegimeState.RISK_ON:
            floor = cfg.core_floor_risk_on
        elif regime.state == RegimeState.CHOPPY:
            floor = cfg.core_floor_choppy
        else:
            floor = 0.0
        return float(min(max(floor, 0.0), scale))

    def _eligible_core(
        self,
        bars: dict[str, pd.DataFrame],
        asof: datetime,
        regime: Optional[RegimeSnapshot],
    ) -> list[str]:
        if regime is not None and regime.state == RegimeState.RISK_OFF:
            return []
        out: list[str] = []
        for sym in self.config.core_symbols:
            key = sym.upper()
            df = bars.get(key)
            if df is None:
                continue
            cache = getattr(self, "features", None)
            if cache is not None:
                if cache.history_len(key, asof) < self.config.core_trend_sma:
                    continue
                row = cache.row(key, asof)
                if row is None:
                    continue
                trend = row.get(f"sma_{self.config.core_trend_sma}")
                last = float(row["close"])
            else:
                sliced = df.loc[df.index <= pd.Timestamp(asof)]
                if len(sliced) < self.config.core_trend_sma:
                    continue
                trend = sma(sliced["close"], self.config.core_trend_sma).iloc[-1]
                last = float(sliced["close"].iloc[-1])
            if pd.notna(trend) and last > float(trend):
                out.append(key)
        return out

    def _make_target(
        self,
        sym: str,
        bars: dict[str, pd.DataFrame],
        asof: datetime,
        weight: float,
        score: float,
        reason: str,
        regime: Optional[RegimeSnapshot],
        held: bool,
        extra: dict,
        size_mode: str,
    ) -> Optional[TargetPosition]:
        cache = getattr(self, "features", None)
        if cache is not None:
            if cache.history_len(sym, asof) < self.atr_lookback + 1:
                return None
            row = cache.row(sym, asof)
            if row is None:
                return None
            atr_val = float(row.get(f"atr_{self.atr_lookback}", row.get("atr")))
            last_close = float(row["close"])
        else:
            df = bars[sym].loc[bars[sym].index <= pd.Timestamp(asof)]
            if len(df) < self.atr_lookback + 1:
                return None
            atr_val = float(atr(df["high"], df["low"], df["close"], self.atr_lookback).iloc[-1])
            last_close = float(df["close"].iloc[-1])
        stop = last_close - self.atr_stop_mult * atr_val if atr_val > 0 else None
        metadata = {
            "module": extra.get("module", reason),
            "regime": None if regime is None else regime.state.value,
            "held": held,
            "size_mode": size_mode,
            **extra,
        }
        return TargetPosition(
            symbol=sym,
            target_weight=float(weight),
            score=float(score),
            atr=atr_val,
            stop_price=stop,
            reason=reason,
            metadata=metadata,
        )

    def _resolve(self, group: list[Signal]) -> Optional[Signal]:
        if not group:
            return None
        if self.config.conflict == "skip" and len({g.direction for g in group}) > 1:
            return None
        # Prefer a long from either sleeve so a momentum flat does not veto a
        # mean-reversion entry on the same name.
        longs = [g for g in group if g.direction > 0]
        pool = longs or group
        chosen = max(pool, key=lambda s: (s.direction, s.score, s.confidence))
        # A long from either sleeve is enough to keep the name eligible. Preserve
        # hold_ok if any module still wants to hold the position.
        if any(g.metadata.get("hold_ok") for g in group):
            chosen.metadata = {**chosen.metadata, "hold_ok": True}
        return chosen


def collect_signals(
    modules: list[SignalModule],
    bars: dict[str, pd.DataFrame],
    asof: datetime,
) -> tuple[list[Signal], Optional[RegimeSnapshot]]:
    regime: Optional[RegimeSnapshot] = None
    for module in modules:
        snap = module.snapshot_regime(bars, asof)
        if snap is not None:
            regime = snap
            break
    signals: list[Signal] = []
    for module in modules:
        signals.extend(module.generate(bars, asof, regime=regime))
    return signals, regime


def build_router(cfg: EngineConfig):
    if is_v4_strategy(cfg.strategy):
        from tradecore.adaptive_rotation import build_adaptive_router

        return build_adaptive_router(cfg)
    if str(cfg.strategy).lower() == "v3":
        from tradecore.rotation import build_dual_momentum_router

        return build_dual_momentum_router(cfg)
    bench = cfg.universe.benchmark if cfg.universe else "SPY"
    return SignalRouter(
        cfg.router,
        atr_lookback=cfg.risk.atr_lookback,
        atr_stop_mult=cfg.risk.atr_stop_mult,
        benchmark=bench,
    )

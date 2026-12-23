"""Central signal router: aggregate, regime-filter, rank, resolve conflicts."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import pandas as pd

from tradecore.config import EngineConfig, RouterConfig
from tradecore.indicators import atr
from tradecore.signals.base import SignalModule
from tradecore.types import RegimeSnapshot, RegimeState, Signal, TargetPosition


class SignalRouter:
    def __init__(
        self,
        config: Optional[RouterConfig] = None,
        atr_lookback: int = 14,
        atr_stop_mult: float = 2.5,
        benchmark: str = "SPY",
    ):
        self.config = config or RouterConfig()
        self.atr_lookback = atr_lookback
        self.atr_stop_mult = atr_stop_mult
        self.benchmark = benchmark.upper()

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
        # Holdable names that lost entry eligibility still receive a rank after
        # the eligible list so incumbents can decay out instead of flipping daily.
        hold_rank = list(ranked)
        for sym, sig in sorted(holdable.items(), key=lambda kv: kv[1].score, reverse=True):
            if sym not in rank_of:
                hold_rank.append((sym, sig.score, sig))
        hold_rank_of = {sym: i for i, (sym, _, _) in enumerate(hold_rank)}

        selected_syms: list[str] = []
        buffer_cut = cfg.max_candidates + cfg.hold_buffer
        for sym in current_holdings:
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
        if not selected or scale <= 0:
            return []

        # Equal-weight among selected names, then apply regime scale. Risk
        # engine later converts these targets into ATR-sized share counts and
        # enforces hard caps.
        raw_weight = scale / len(selected)
        targets: list[TargetPosition] = []
        for sym, score, sig in selected:
            df = bars[sym].loc[bars[sym].index <= pd.Timestamp(asof)]
            if len(df) < self.atr_lookback + 1:
                continue
            atr_val = float(atr(df["high"], df["low"], df["close"], self.atr_lookback).iloc[-1])
            last_close = float(df["close"].iloc[-1])
            stop = last_close - self.atr_stop_mult * atr_val if atr_val > 0 else None
            targets.append(
                TargetPosition(
                    symbol=sym,
                    target_weight=float(raw_weight),
                    score=float(score),
                    atr=atr_val,
                    stop_price=stop,
                    reason="momentum_rank",
                    metadata={
                        "module": sig.module,
                        "regime": None if regime is None else regime.state.value,
                        "held": sym in current_holdings,
                        **sig.metadata,
                    },
                )
            )
        # Park unused risk-on / choppy exposure in the benchmark so the book
        # does not sit in cash just because fewer than N names cleared the hurdle.
        allocated = sum(t.target_weight for t in targets)
        residual = scale - allocated
        held_syms = {t.symbol for t in targets}
        if residual > 0.05 and self.benchmark in bars and self.benchmark not in held_syms:
            df = bars[self.benchmark].loc[bars[self.benchmark].index <= pd.Timestamp(asof)]
            if len(df) >= self.atr_lookback + 1:
                atr_val = float(atr(df["high"], df["low"], df["close"], self.atr_lookback).iloc[-1])
                last_close = float(df["close"].iloc[-1])
                stop = last_close - self.atr_stop_mult * atr_val if atr_val > 0 else None
                targets.append(
                    TargetPosition(
                        symbol=self.benchmark,
                        target_weight=float(residual),
                        score=0.0,
                        atr=atr_val,
                        stop_price=stop,
                        reason="benchmark_residual",
                        metadata={"regime": None if regime is None else regime.state.value},
                    )
                )
        return targets

    def _resolve(self, group: list[Signal]) -> Optional[Signal]:
        if not group:
            return None
        if self.config.conflict == "skip" and len({g.direction for g in group}) > 1:
            return None
        return max(group, key=lambda s: (s.direction, s.score, s.confidence))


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


def build_router(cfg: EngineConfig) -> SignalRouter:
    bench = cfg.universe.benchmark if cfg.universe else "SPY"
    return SignalRouter(
        cfg.router,
        atr_lookback=cfg.risk.atr_lookback,
        atr_stop_mult=cfg.risk.atr_stop_mult,
        benchmark=bench,
    )
